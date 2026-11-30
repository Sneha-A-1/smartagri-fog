"""Phase 7e: device identity and signed readings, security overview, HTTPS certificate, password hashing."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import secrets
import ssl
import time
from datetime import UTC, datetime
from pathlib import Path

from conftest import make_settings
from fastapi.testclient import TestClient
from smartagri_api.db import session_scope
from smartagri_api.main import create_app
from smartagri_api.models import AuditLog, Role, User
from smartagri_api.security import hash_parameters, hash_password, needs_rehash, verify_password
from smartagri_api.tls import certificate_status, make_self_signed

EXAMPLE = Path(__file__).resolve().parents[3] / "docs" / "examples" / "device_send_signed.py"
_spec = importlib.util.spec_from_file_location("device_send_signed", EXAMPLE)
device_example = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(device_example)  # type: ignore[union-attr]

SQUARE = [[77.15, 28.63], [77.152, 28.63], [77.152, 28.632], [77.15, 28.632]]


def _device(client: TestClient) -> dict:
    farm = client.post(
        "/api/farms", json={"name": "F", "latitude": 28.631, "longitude": 77.151, "elevation_m": 220}
    ).json()
    return client.post(
        f"/api/farms/{farm['id']}/devices",
        json={
            "name": "Gateway",
            "kind": "weather_station",
            "latitude": 28.631,
            "longitude": 77.151,
            "simulated": False,
        },
    ).json()


def _signed(
    device_id: str,
    token: str,
    value: float = 21.5,
    ts: int | None = None,
    nonce: str | None = None,
    body_device: str | None = None,
) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(
        {"device_id": body_device or device_id, "readings": [{"metric": "air_temperature_c", "value": value}]}
    ).encode()
    t, n = str(ts or int(time.time())), nonce or secrets.token_hex(16)
    return body, {
        "Content-Type": "application/json",
        "X-Device-Id": device_id,
        "X-Timestamp": t,
        "X-Nonce": n,
        "X-Signature": device_example.sign(token, t, n, body),
    }


def test_signed_readings_replay_and_tampering(client: TestClient) -> None:
    d = _device(client)
    token, did = d["token"], d["id"]
    assert d["token_created_at"] and d["token_last_used"] is None and not d["signed_only"]
    body, h = _signed(did, token)
    ok = client.post("/api/ingest/signed", content=body, headers=h)
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"stored": 1, "duplicates": 0}
    assert client.post("/api/ingest/signed", content=body, headers=h).status_code == 409  # replay
    tampered = body.replace(b"21.5", b"99.9")
    assert client.post("/api/ingest/signed", content=tampered, headers={**h, "X-Nonce": "a" * 32}).status_code == 401
    b2, h2 = _signed(did, token, ts=int(time.time()) - 3600)  # an hour old
    r = client.post("/api/ingest/signed", content=b2, headers=h2)
    assert r.status_code == 401 and "clock" in r.text
    b3, h3 = _signed(did, "not-the-token")
    assert client.post("/api/ingest/signed", content=b3, headers=h3).status_code == 401
    b4, h4 = _signed(did, token, body_device="someone-else")
    assert client.post("/api/ingest/signed", content=b4, headers=h4).status_code == 422
    listed = next(x for x in client.get("/api/devices").json() if x["id"] == did)
    assert listed["token_last_used"] is not None
    refused = client.get("/api/security/audit?action=device.auth_failed").json()["rows"]
    assert sorted(r["details"]["reason"] for r in refused) == [
        "replay",
        "stale time",
        "wrong signature",
        "wrong signature",
    ]
    assert all(token not in str(r) for r in refused)  # the token is never logged
    checks = {c["id"]: c for c in client.get("/api/security/overview").json()["checks"]}
    assert checks["refused"]["title"].startswith("4 refused device request(s)")

    # signed only: plain token requests are refused, signed ones still work
    assert client.patch(f"/api/devices/{did}", json={"signed_only": True}).json()["signed_only"] is True
    plain = {"device_id": did, "readings": [{"metric": "air_temperature_c", "value": 20.0}]}
    r = client.post("/api/ingest", json=plain, headers={"X-Device-Token": token})
    assert r.status_code == 401 and "sign" in r.text
    b5, h5 = _signed(did, token, value=22.0)
    assert client.post("/api/ingest/signed", content=b5, headers=h5).status_code == 200

    # disabled: everything refused
    client.patch(f"/api/devices/{did}", json={"disabled": True})
    b6, h6 = _signed(did, token, value=23.0)
    assert client.post("/api/ingest/signed", content=b6, headers=h6).status_code == 403
    client.patch(f"/api/devices/{did}", json={"disabled": False})

    # rotating the token invalidates the old one
    new = client.post(f"/api/devices/{did}/token").json()["token"]
    b7, h7 = _signed(did, token, value=24.0)
    assert client.post("/api/ingest/signed", content=b7, headers=h7).status_code == 401
    b8, h8 = _signed(did, new, value=24.0)
    assert client.post("/api/ingest/signed", content=b8, headers=h8).status_code == 200


def test_example_script_signs_like_the_server() -> None:
    from smartagri_api.device_service import hash_token
    from smartagri_api.routers.devices import signature

    token = "abc123"
    assert device_example.sign(token, "1700000000", "n" * 16, b"{}") == signature(
        hash_token(token), "1700000000", "n" * 16, b"{}"
    )


def test_overview_default_local(client: TestClient) -> None:
    o = client.get("/api/security/overview").json()
    ids = {c["id"]: c for c in o["checks"]}
    assert o["served"]["local_only"] and o["counts"]["problems"] == 0
    assert ids["local_mode"]["status"] == "ok" and ids["tls"]["status"] == "info" and ids["at_rest"]["status"] == "info"
    _device(client)
    o2 = client.get("/api/security/overview").json()
    ids2 = {c["id"]: c for c in o2["checks"]}
    assert ids2["device_signing"]["status"] == "warning" and o2["counts"]["real_devices"] == 1


def test_overview_flags_exposed_local_mode_and_default_secret(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path, host="0.0.0.0"))) as c:
        ids = {x["id"]: x for x in c.get("/api/security/overview").json()["checks"]}
        assert ids["local_mode_exposed"]["status"] == "problem" and ids["tls"]["status"] == "problem"
    import pytest

    with (
        pytest.raises(RuntimeError, match="SECRET_KEY"),
        TestClient(create_app(make_settings(tmp_path / "a", local_mode=False))),
    ):
        pass  # the app refuses to start with the published default secret
    with TestClient(create_app(make_settings(tmp_path / "b", local_mode=False, secret_key="short-secret"))) as c:
        with session_scope() as s:
            s.add(
                User(
                    email="a@x.org",
                    display_name="A",
                    password_hash=hash_password("pw-123456"),
                    roles=[s.query(Role).filter_by(name="admin").one()],
                )
            )
            s.commit()
        tok = c.post("/api/auth/login", data={"username": "a@x.org", "password": "pw-123456"}).json()["access_token"]
        o = c.get("/api/security/overview", headers={"Authorization": f"Bearer {tok}"}).json()
        ids = {x["id"]: x for x in o["checks"]}
        assert ids["secret_key"]["status"] == "warning" and ids["admins"]["status"] == "ok"


def test_https_certificate(tmp_path: Path) -> None:
    info = make_self_signed(tmp_path / "tls")
    assert {"localhost", "127.0.0.1"} <= set(info["names"]) and info["days_left"] >= 364 and info["self_signed"]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(info["certfile"], info["keyfile"])  # a usable certificate and matching key
    assert certificate_status(tmp_path / "missing.pem")["error"]
    s = make_settings(tmp_path, ssl_certfile=Path(info["certfile"]), ssl_keyfile=Path(info["keyfile"]))
    with TestClient(create_app(s)) as c:
        ids = {x["id"]: x for x in c.get("/api/security/overview").json()["checks"]}
        assert ids["tls"]["status"] == "ok" and info["sha256"] in ids["tls"]["detail"]


def test_password_hash_format_and_upgrade(tmp_path: Path) -> None:
    h = hash_password("correct horse")
    assert h.startswith("scrypt$ln=17,r=8,p=1$") and verify_password("correct horse", h)
    assert not verify_password("wrong", h) and not needs_rehash(h)
    salt = b"0123456789abcdef"
    legacy = (
        "scrypt$"
        + base64.b64encode(salt).decode()
        + "$"
        + base64.b64encode(hashlib.scrypt(b"old-password", salt=salt, n=2**14, r=8, p=1, dklen=32)).decode()
    )
    assert verify_password("old-password", legacy) and needs_rehash(legacy) and hash_parameters(legacy) == (14, 8, 1)
    assert not verify_password("x", "garbage") and not verify_password("x", None)

    with TestClient(create_app(make_settings(tmp_path, local_mode=False, secret_key="k" * 48))) as c:
        with session_scope() as s:
            s.add(
                User(
                    email="old@x.org",
                    display_name="Old",
                    password_hash=legacy,
                    roles=[s.query(Role).filter_by(name="farmer").one()],
                )
            )
            s.commit()
        assert c.post("/api/auth/login", data={"username": "old@x.org", "password": "old-password"}).status_code == 200
        with session_scope() as s:
            u = s.query(User).filter_by(email="old@x.org").one()
            assert hash_parameters(u.password_hash) == (17, 8, 1)
            assert s.query(AuditLog).filter_by(action="auth.password_rehashed").count() == 1
        assert c.post("/api/auth/login", data={"username": "old@x.org", "password": "old-password"}).status_code == 200


def test_access_matrix_and_audit(client: TestClient) -> None:
    a = client.get("/api/security/access").json()
    roles = {r["name"]: r for r in a["roles"]}
    assert set(roles) >= {"admin", "researcher", "farmer", "expert"}
    assert "user:manage" in roles["admin"]["permissions"] and "user:manage" not in roles["farmer"]["permissions"]
    d = _device(client)
    client.post(f"/api/devices/{d['id']}/token")
    log = client.get("/api/security/audit?action=device.").json()
    assert log["total"] >= 2 and all(r["action"].startswith("device.") for r in log["rows"])
    assert log["actions"].get("device.token_reset") == 1
    assert isinstance(datetime.fromisoformat(log["rows"][0]["at"]).astimezone(UTC), datetime)
