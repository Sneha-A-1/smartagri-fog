"""Security overview: checks of the running system, the access matrix and the audit log.

Every check inspects this installation as it is running (settings, certificate, devices, users, folders); nothing
is assumed. Each says what was found, why it matters and how to fix it.
"""

from __future__ import annotations

import ipaddress
import stat
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from smartagri_api.config import DEFAULT_SECRET, Settings, get_settings
from smartagri_api.db import get_session
from smartagri_api.deps import require
from smartagri_api.models import AuditLog, Device, Permission, Role, User
from smartagri_api.rbac import LOCAL_ADMIN_EMAIL, PERMISSIONS
from smartagri_api.security import LOG_N, P, R, hash_parameters
from smartagri_api.tls import certificate_status

router = APIRouter(tags=["security"])

Status = Literal["ok", "warning", "problem", "info"]
TOKEN_MAX_AGE_DAYS = 180
SILENT_DAYS = 7


class Check(BaseModel):
    id: str
    area: str
    status: Status
    title: str
    detail: str
    fix: str = ""


class Overview(BaseModel):
    checked_at: datetime
    served: dict[str, Any]
    counts: dict[str, int]
    checks: list[Check]


class AccessRole(BaseModel):
    name: str
    description: str
    permissions: list[str]
    users: int


class AccessOut(BaseModel):
    permissions: dict[str, str]
    roles: list[AccessRole]
    local_mode: bool


class AuditRow(BaseModel):
    id: str
    at: datetime
    actor: str | None
    action: str
    entity_type: str
    entity_id: str | None
    details: dict[str, Any]


class AuditOut(BaseModel):
    rows: list[AuditRow]
    total: int
    actions: dict[str, int]


def _loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _aware(t: datetime | None) -> datetime | None:
    return None if t is None else (t if t.tzinfo else t.replace(tzinfo=UTC))


def checks(session: Session, s: Settings) -> tuple[list[Check], dict[str, Any], dict[str, int]]:
    out: list[Check] = []
    now = datetime.now(UTC)
    local_only = _loopback(s.host)
    tls = bool(s.ssl_certfile and s.ssl_keyfile)
    served = {"host": s.host, "port": s.port, "https": tls, "local_only": local_only, "local_mode": s.local_mode}

    # --- access ---------------------------------------------------------------------------------------
    if s.local_mode and not local_only:
        out.append(
            Check(
                id="local_mode_exposed",
                area="Access",
                status="problem",
                title="Local mode is on while the app accepts connections from the network",
                detail=f"The app listens on {s.host}, and local mode lets anyone who can reach it act as the "
                "administrator without logging in.",
                fix="Either listen only on this computer (the default, 127.0.0.1), or turn local mode off "
                "(SMARTAGRI_LOCAL_MODE=false in the .env file) and create user accounts.",
            )
        )
    elif s.local_mode:
        out.append(
            Check(
                id="local_mode",
                area="Access",
                status="ok",
                title="Local mode: single user on this computer",
                detail="No login is asked, which is safe because the app only accepts connections from this computer.",
            )
        )
    else:
        out.append(
            Check(
                id="accounts",
                area="Access",
                status="ok",
                title="Accounts and login required",
                detail="Every request needs a signed login token; permissions come from the user's roles.",
            )
        )
    if not s.local_mode and s.secret_key == DEFAULT_SECRET:
        out.append(
            Check(
                id="secret_key",
                area="Access",
                status="problem",
                title="The token-signing secret is the published default",
                detail="Anyone who knows it (it is in the source code) can forge login tokens for any user.",
                fix="Set SMARTAGRI_SECRET_KEY in the .env file to a long random value, for example the output of "
                'python -c "import secrets; print(secrets.token_urlsafe(48))", then restart.',
            )
        )
    elif s.secret_key == DEFAULT_SECRET:
        out.append(
            Check(
                id="secret_key",
                area="Access",
                status="info",
                title="The token-signing secret is the default",
                detail="Not used in local mode; set your own before turning local mode off.",
                fix="Set SMARTAGRI_SECRET_KEY in the .env file.",
            )
        )
    elif len(s.secret_key) < 32:
        out.append(
            Check(
                id="secret_key",
                area="Access",
                status="warning",
                title="The token-signing secret is short",
                detail=f"{len(s.secret_key)} characters; a short secret can be guessed by trying many values.",
                fix="Use at least 32 random characters in SMARTAGRI_SECRET_KEY, then restart (everyone logs in again).",
            )
        )
    else:
        out.append(
            Check(
                id="secret_key",
                area="Access",
                status="ok",
                title="Own token-signing secret set",
                detail=f"{len(s.secret_key)} characters.",
            )
        )

    users = [u for u in session.scalars(select(User)) if u.email != LOCAL_ADMIN_EMAIL]
    admins = [u for u in users if u.is_active and any(r.name == "admin" for r in u.roles)]
    weak = [u for u in users if u.password_hash and (hash_parameters(u.password_hash) or (0, 0, 0)) < (LOG_N, R, P)]
    if not s.local_mode:
        out.append(
            Check(
                id="admins",
                area="Access",
                status="ok" if 1 <= len(admins) <= 3 else "warning",
                title=f"{len(admins)} active administrator account(s)",
                detail="Administrators can manage users and system settings. Keep one or two, and give others the "
                "role they need (researcher, farmer, expert).",
                fix="" if 1 <= len(admins) <= 3 else "Adjust roles on the Users page.",
            )
        )
    out.append(
        Check(
            id="password_hashing",
            area="Access",
            status="warning" if weak else "ok",
            title="Passwords are stored as scrypt hashes",
            detail=f"New passwords use N = 2^{LOG_N}, r = {R}, p = {P} (the OWASP Password Storage Cheat Sheet "
            "setting for scrypt). "
            + (
                f"{len(weak)} account(s) still have an older, weaker hash; it is replaced at their next login."
                if weak
                else "No account has an older hash."
            ),
            fix="Ask those users to log in once." if weak else "",
        )
    )

    # --- transport ------------------------------------------------------------------------------------
    if tls:
        st = certificate_status(Path(s.ssl_certfile))  # type: ignore[arg-type]
        if "error" in st:
            out.append(
                Check(
                    id="tls",
                    area="Encryption",
                    status="problem",
                    title="HTTPS certificate unreadable",
                    detail=st["error"],
                    fix="Run  uv run smartagri-api --make-cert  again.",
                )
            )
        else:
            days = st["days_left"]
            out.append(
                Check(
                    id="tls",
                    area="Encryption",
                    status="ok" if days > 30 else ("warning" if days >= 0 else "problem"),
                    title="HTTPS is on: connections are encrypted",
                    detail=f"Certificate for {', '.join(st['names']) or st['subject']}, "
                    f"{'self-signed, ' if st['self_signed'] else ''}valid for {days} more days. "
                    f"SHA-256 fingerprint {st['sha256']}.",
                    fix="" if days > 30 else "Renew it: uv run smartagri-api --make-cert",
                )
            )
    else:
        out.append(
            Check(
                id="tls",
                area="Encryption",
                status="info" if local_only else "problem",
                title="HTTPS is off",
                detail="Traffic stays inside this computer, so there is nothing to intercept."
                if local_only
                else f"The app listens on {s.host} without encryption: passwords, login tokens and device tokens "
                "cross the network in clear text.",
                fix="Before connecting devices over the network: uv run smartagri-api --make-cert, then start with "
                "uv run smartagri-api --https --host 0.0.0.0",
            )
        )
    out.append(
        Check(
            id="at_rest",
            area="Encryption",
            status="info",
            title="Stored data is not encrypted by the app",
            detail="The database, uploaded files and results are ordinary files in the data folder "
            f"({s.data_dir.resolve()}). The app does not encrypt them.",
            fix="Use the operating system's disk encryption (BitLocker on Windows, FileVault on macOS, LUKS on "
            "Linux), especially on a laptop.",
        )
    )
    if sys.platform != "win32" and s.data_dir.exists():
        mode = s.data_dir.stat().st_mode
        if mode & (stat.S_IROTH | stat.S_IWOTH):
            out.append(
                Check(
                    id="folder_permissions",
                    area="Encryption",
                    status="warning",
                    title="Other users of this computer can read the data folder",
                    detail=f"Permissions {stat.filemode(mode)} on {s.data_dir.resolve()}.",
                    fix=f"chmod 700 {s.data_dir.resolve()}",
                )
            )

    # --- devices --------------------------------------------------------------------------------------
    real = list(session.scalars(select(Device).where(Device.simulated.is_(False))))
    active = [d for d in real if not d.disabled]
    old = [d for d in active if (_aware(d.token_created_at) or now) < now - timedelta(days=TOKEN_MAX_AGE_DAYS)]
    unknown_age = [d for d in active if d.token_created_at is None]
    plain = [d for d in active if not d.signed_only]
    silent = [d for d in active if d.last_seen and _aware(d.last_seen) < now - timedelta(days=SILENT_DAYS)]
    never = [d for d in active if d.token_last_used is None and d.last_seen is None]
    if not real:
        out.append(
            Check(
                id="devices",
                area="Devices",
                status="info",
                title="No real devices registered",
                detail="Simulated devices do not send readings, so they need no identity.",
            )
        )
    else:
        out.append(
            Check(
                id="device_tokens",
                area="Devices",
                status="warning" if old or unknown_age else "ok",
                title=f"{len(active)} real device(s) with their own token",
                detail="Each real device has a random token; the server keeps only its SHA-256 hash. "
                + (f"{len(old)} token(s) are older than {TOKEN_MAX_AGE_DAYS} days. " if old else "")
                + (
                    f"{len(unknown_age)} token(s) were created before token dates were recorded. "
                    if unknown_age
                    else ""
                ),
                fix="Rotate old tokens on the Devices tab and update the devices." if old or unknown_age else "",
            )
        )
        out.append(
            Check(
                id="device_signing",
                area="Devices",
                status="warning" if plain else "ok",
                title=f"{len(active) - len(plain)} of {len(active)} device(s) must sign their readings",
                detail="A signed reading (HMAC-SHA256) never sends the token, cannot be altered on the way and cannot "
                "be replayed. Plain readings send the token in a header with every request.",
                fix="Switch devices to signed readings (see the example script), then tick 'Signed only'."
                if plain
                else "",
            )
        )
        if silent or never:
            names = ", ".join(d.name for d in (silent + never)[:5])
            out.append(
                Check(
                    id="device_activity",
                    area="Devices",
                    status="warning",
                    title=f"{len(silent) + len(never)} device(s) silent or never connected",
                    detail=f"No reading for {SILENT_DAYS} days or never: {names}"
                    + ("…" if len(silent) + len(never) > 5 else "")
                    + ". "
                    "A device that stopped may be broken, unplugged or stolen.",
                    fix="Check the devices; disable any you no longer use.",
                )
            )
    disabled = [d for d in real if d.disabled]

    # --- refused attempts ---------------------------------------------------------------------------
    week = now - timedelta(days=7)
    failed = Counter(
        a
        for (a,) in session.execute(
            select(AuditLog.action).where(
                AuditLog.at >= week, AuditLog.action.in_(["device.auth_failed", "auth.login_failed"])
            )
        ).all()
    )
    n_dev, n_login = failed.get("device.auth_failed", 0), failed.get("auth.login_failed", 0)
    out.append(
        Check(
            id="refused",
            area="Audit",
            status="warning" if n_dev + n_login >= 20 else ("info" if n_dev + n_login else "ok"),
            title=f"{n_dev} refused device request(s) and {n_login} failed login(s) in the last 7 days",
            detail="A few usually mean a mistyped password or a device with an old token or a wrong clock; many in "
            "a short time can mean someone is guessing. Details are in the audit log (no tokens or passwords "
            "are recorded).",
            fix="Look at 'device' and 'auth' entries under Access and audit." if n_dev + n_login else "",
        )
    )

    # --- audit ----------------------------------------------------------------------------------------
    since = now - timedelta(days=30)
    n30 = session.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.at >= since)) or 0
    last = session.scalar(select(func.max(AuditLog.at)))
    out.append(
        Check(
            id="audit",
            area="Audit",
            status="ok",
            title="Changes are recorded in the audit log",
            detail=f"{n30} entries in the last 30 days"
            + (f"; latest {_aware(last).strftime('%Y-%m-%d %H:%M')} UTC." if last else ".")
            + " Logins, uploads, deletions, device and token changes, model saves and jobs are recorded.",
        )
    )
    counts = {
        "problems": sum(c.status == "problem" for c in out),
        "warnings": sum(c.status == "warning" for c in out),
        "real_devices": len(real),
        "disabled_devices": len(disabled),
        "users": len(users),
    }
    return out, served, counts


@router.get("/security/overview", response_model=Overview)
def overview(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    _: User = Depends(require("audit:read")),
) -> dict[str, Any]:
    out, served, counts = checks(session, settings)
    order = {"problem": 0, "warning": 1, "info": 2, "ok": 3}
    return {
        "checked_at": datetime.now(UTC),
        "served": served,
        "counts": counts,
        "checks": sorted(out, key=lambda c: order[c.status]),
    }


@router.get("/security/access", response_model=AccessOut)
def access(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    _: User = Depends(require("audit:read")),
) -> dict[str, Any]:
    perms = {p.code: p.description for p in session.scalars(select(Permission))} or PERMISSIONS
    roles = []
    users = list(session.scalars(select(User).where(User.is_active.is_(True))))
    for r in session.scalars(select(Role).order_by(Role.name)):
        roles.append(
            {
                "name": r.name,
                "description": r.description,
                "permissions": sorted(p.code for p in r.permissions),
                "users": sum(1 for u in users if any(x.id == r.id for x in u.roles) and u.email != LOCAL_ADMIN_EMAIL),
            }
        )
    return {"permissions": dict(sorted(perms.items())), "roles": roles, "local_mode": settings.local_mode}


@router.get("/security/audit", response_model=AuditOut)
def audit_rows(
    action: str = Query("", description="Show actions starting with this, for example 'device.'"),
    entity_type: str = Query(""),
    actor_id: str = Query(""),
    days: int = Query(30, ge=1, le=3650),
    limit: int = Query(200, ge=1, le=2000),
    session: Session = Depends(get_session),
    _: User = Depends(require("audit:read")),
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days)
    q = select(AuditLog).where(AuditLog.at >= since)
    if action:
        q = q.where(AuditLog.action.startswith(action))
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if actor_id:
        q = q.where(AuditLog.actor_id == actor_id)
    total = session.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(session.scalars(q.order_by(AuditLog.at.desc()).limit(limit)))
    names = {u.id: u.display_name for u in session.scalars(select(User))}
    actions = Counter(a for (a,) in session.execute(select(AuditLog.action).where(AuditLog.at >= since)).all())
    return {
        "rows": [
            {
                "id": r.id,
                "at": r.at,
                "actor": names.get(r.actor_id or "", r.actor_id),
                "action": r.action,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "details": r.details or {},
            }
            for r in rows
        ],
        "total": total,
        "actions": dict(actions.most_common()),
    }
