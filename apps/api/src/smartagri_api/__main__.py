"""Start the API: ``uv run smartagri-api`` (add ``--reload`` while developing)."""

from __future__ import annotations

import argparse
import contextlib
import os
from pathlib import Path

import uvicorn

from smartagri_api.config import get_settings


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(prog="smartagri-api")
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--reload", action="store_true", help="Restart automatically when code changes")
    parser.add_argument("--make-cert", action="store_true", help="Create a self-signed certificate for HTTPS and exit")
    parser.add_argument("--https", action="store_true", help="Serve HTTPS with the certificate made by --make-cert")
    args = parser.parse_args()
    if args.make_cert:
        from smartagri_api.tls import make_self_signed

        info = make_self_signed(settings.tls_dir)
        print(f"Certificate: {info['certfile']}\nPrivate key: {info['keyfile']}")
        print(f"Valid for: {', '.join(info['names'])}\nUntil: {info['not_after']}\nSHA-256: {info['sha256']}")
        print("Start with:  uv run smartagri-api --https --host 0.0.0.0   (to accept devices on your network)")
        return
    certfile, keyfile = settings.ssl_certfile, settings.ssl_keyfile
    if args.https and not (certfile and keyfile):
        certfile, keyfile = settings.tls_dir / "smartagri-cert.pem", settings.tls_dir / "smartagri-key.pem"
    if (certfile or keyfile) and not (certfile and keyfile and Path(certfile).is_file() and Path(keyfile).is_file()):
        raise SystemExit("HTTPS needs a certificate and key: run  uv run smartagri-api --make-cert  first")
    # tell the app how it is actually being served (shown on the Security page)
    os.environ["SMARTAGRI_HOST"] = args.host
    os.environ["SMARTAGRI_PORT"] = str(args.port)
    if certfile and keyfile:
        os.environ["SMARTAGRI_SSL_CERTFILE"], os.environ["SMARTAGRI_SSL_KEYFILE"] = str(certfile), str(keyfile)
    get_settings.cache_clear()
    scheme = "https" if certfile else "http"
    print(
        f"SmartAgri-Fog on {scheme}://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}"
    )
    with contextlib.suppress(KeyboardInterrupt):
        uvicorn.run(
            "smartagri_api.main:create_app",
            factory=True,
            host=args.host,
            port=args.port,
            reload=args.reload,
            ssl_certfile=str(certfile) if certfile else None,
            ssl_keyfile=str(keyfile) if keyfile else None,
            timeout_graceful_shutdown=10,  # never hang on Ctrl+C, even with a stuck connection
        )
    print("SmartAgri-Fog stopped.")


if __name__ == "__main__":
    main()
