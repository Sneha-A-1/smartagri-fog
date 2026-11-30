"""Send readings to SmartAgri-Fog as a signed request (standard library only; runs on a Raspberry Pi).

The device keeps its token secret and never sends it. It signs each request with HMAC-SHA256, using the SHA-256
of its token as the key, over "timestamp\\nnonce\\n" followed by the exact body bytes. The server refuses a request
whose signature does not match, whose time is more than 5 minutes from the server's clock, or whose nonce it has
already seen (a replay).

Usage (PowerShell or a Linux shell):

    python device_send_signed.py --url http://127.0.0.1:8000 --device-id <id> --token <token> soil_moisture=23.4

With HTTPS and the self-signed certificate from `uv run smartagri-api --make-cert`:

    python device_send_signed.py --url https://192.168.1.20:8000 --cafile smartagri-cert.pem ...
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.request


def sign(token: str, timestamp: str, nonce: str, body: bytes) -> str:
    key = hashlib.sha256(token.encode()).digest()
    return hmac.new(key, f"{timestamp}\n{nonce}\n".encode() + body, hashlib.sha256).hexdigest()


def send(url: str, device_id: str, token: str, readings: dict[str, float], cafile: str | None = None) -> dict:
    body = json.dumps(
        {"device_id": device_id, "readings": [{"metric": m, "value": v} for m, v in readings.items()]},
        separators=(",", ":"),
    ).encode()
    timestamp, nonce = str(int(time.time())), secrets.token_hex(16)
    req = urllib.request.Request(
        url.rstrip("/") + "/api/ingest/signed",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Device-Id": device_id,
            "X-Timestamp": timestamp,
            "X-Nonce": nonce,
            "X-Signature": sign(token, timestamp, nonce, body),
        },
    )
    ctx = ssl.create_default_context(cafile=cafile) if cafile else None
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:  # noqa: S310 - URL given by the user
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", required=True)
    ap.add_argument("--device-id", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--cafile", help="Certificate to trust for HTTPS (the self-signed one)")
    ap.add_argument("readings", nargs="+", help="metric=value, for example soil_moisture=23.4")
    a = ap.parse_args()
    values = {k: float(v) for k, v in (r.split("=", 1) for r in a.readings)}
    try:
        print(send(a.url, a.device_id, a.token, values, a.cafile))
    except urllib.error.HTTPError as exc:
        print(f"Refused ({exc.code}): {exc.read().decode(errors='replace')}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
