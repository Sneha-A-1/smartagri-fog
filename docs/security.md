# Security and privacy (Phase 7e, part 1)

Part 2, security-aware scheduling, is described in [security-scheduling.md](security-scheduling.md).

Status: **implemented**. Every check on the Security page inspects this installation as it runs: its settings,
certificate, devices, users and folders. Nothing is assumed or simulated.

The page is under **Platform → Security & privacy** and has four tabs.

## Overview: checks of this installation

Each check says what was found, why it matters and what to do, marked *problem*, *warning*, *note* or *OK*.

| Area | What is checked |
|---|---|
| Access | Local mode while the app accepts network connections (a problem: anyone who can reach it is an administrator); the token-signing secret (the published default, or under 32 characters); the number of administrators; the password hashing parameters, and whether any account still has an older hash |
| Encryption | HTTPS on or off, given where the app listens; the certificate's names, fingerprint and days left; stored files, which the app does not encrypt; data-folder permissions on Linux and macOS |
| Devices | Real devices with their own token; token age (over 180 days, or created before dates were recorded); devices not required to sign; devices silent for 7 days or never connected |
| Audit | Entries in the last 30 days; refused device requests and failed logins in the last 7 days |

The app already refused to start with local mode off and the default secret; that guard is unchanged and tested.

## Device identity and signed readings

Each real device has its own random token. The server keeps only the token's SHA-256 hash.

New in this phase:

- **Token dates**: when each token was created and last used. Rotating a token clears its last-used date and its
  seen nonces.
- **Disable a device**: every request from it is refused (403) until it is enabled again.
- **Signed readings**: `POST /api/ingest/signed`. Instead of sending its token, the device sends these headers:
  - `X-Device-Id`;
  - `X-Timestamp` (Unix seconds);
  - `X-Nonce` (16 to 64 random characters);
  - `X-Signature` = hex HMAC-SHA256, where the key is SHA-256(token) and the message is
    `timestamp \n nonce \n body`.

  The server refuses a request when:
  - the signature does not match (401);
  - its time is more than 5 minutes from the server's clock (401);
  - its nonce was already seen (409; nonces are kept for twice the window);
  - its body names another device (422).

  So the token never travels, and a captured request can be neither altered nor replayed. The readings themselves
  are still readable on the way unless HTTPS is on.
- **Signed only**: tick it per device to refuse plain-token requests (`/api/ingest`).
- **Refused requests are recorded**: each refused request goes into the audit log with its reason (wrong token,
  wrong signature, stale time, replay, unsigned, disabled). Failed logins are recorded with the email address
  tried. Tokens, signatures and passwords are never recorded.

The key choice: the server stores SHA-256(token) and uses the same value as the signing key. A copy of the
database is therefore as sensitive as the tokens themselves, which is one more reason for disk encryption.

`docs/examples/device_send_signed.py` is a device-side script using only Python's standard library, so it runs on
a Raspberry Pi:

```powershell
python docs\examples\device_send_signed.py --url http://127.0.0.1:8000 --device-id DEVICE_ID --token TOKEN air_temperature_c=21.5
```

A test checks that the script and the server compute the same signature.

## Encryption

**In transit.** On your own laptop, traffic never leaves the computer and HTTPS adds nothing. Turn it on before
devices or other people connect over a network:

```powershell
uv run smartagri-api --make-cert
uv run smartagri-api --https --host 0.0.0.0
```

`--make-cert` creates a self-signed certificate:
- an ECDSA P-256 key, stored readable by the owner only;
- valid for one year;
- issued for `localhost`, `127.0.0.1`, this computer's name and its network addresses;
- saved in `data\local\tls\`, with its SHA-256 fingerprint printed.

Browsers warn once because no authority signed it; check the fingerprint, then continue. Devices should trust
exactly that file (the script's `--cafile`). Your own certificate can be used instead with `SMARTAGRI_SSL_CERTFILE`
and `SMARTAGRI_SSL_KEYFILE` in the `.env` file.

Checked end to end:
- a client trusting the certificate connects;
- one that does not is refused;
- the example script sends a signed reading over HTTPS.

**At rest.** Passwords are stored only as scrypt hashes, and device tokens only as SHA-256 hashes. The database,
datasets, photos, satellite scenes and results are ordinary files in the data folder, and **the app does not
encrypt them**. Use the operating system's disk encryption: BitLocker on Windows, FileVault on macOS, LUKS on
Linux.

## Passwords

New passwords are hashed with scrypt at N = 2^17, r = 8, p = 1. That is the OWASP Password Storage Cheat Sheet's
setting for scrypt when Argon2id is not available, and uses 128 MiB and about 0.4 s per hash on the development
machine.

The parameters are stored in each hash (`scrypt$ln=17,r=8,p=1$salt$digest`), so they can be raised later. Before
this phase, hashes used N = 2^14, eight times weaker. They still verify, and are replaced at the user's next
successful login (recorded as `auth.password_rehashed`).

## Access and audit

- **Who can do what**: the role × permission matrix, read from the database, with the number of users per role.
  Roles are assigned on the Users page.
- **Audit log**: filter by kind of action (auth, device, dataset, farm, ...) and period. Logins, failed logins,
  uploads, deletions, device and token changes, refused device requests, model saves and jobs are recorded.

## Tests

`apps/api/tests/test_security_api.py` covers:

- signed readings: valid, replayed, altered, stale, wrong token and mismatched device;
- signed-only and disabled devices;
- token rotation, and that refused requests are logged without the token;
- the example script against the server;
- the overview for local and exposed setups and for a short secret, and the startup guard for the default secret;
- certificate generation, and loading the certificate with Python's TLS;
- the hash format, verifying older hashes and upgrading them at login;
- the access matrix and the audit filter.

## Limits

- Stored files are not encrypted by the app (see above).
- Projects are not access-controlled: any user with `project:read` sees every project. Per-project membership is
  not implemented.
- The certificate is self-signed. For a public address, use one from a certificate authority.
- Signed readings protect integrity, freshness and the token, not confidentiality. Use HTTPS for that.
- There is no rate limiting. Repeated failures show up in the overview and the audit log, but are not blocked.
- Security-aware scheduling (placing sensitive tasks only on trusted nodes) is the next part of this phase.
