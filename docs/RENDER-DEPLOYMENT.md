# Render deployment

This entry point explicitly enables public service operation. The existing
`python -m src.web` launcher remains loopback-only, with its existing local
validation and Origin checks. No UI, analytical or export layout changes are required.

## Service configuration

Create a **Python Web Service**, named `csr-intelligence`, from
`https://github.com/TUSHAR-KHARE/csr-intelligence`, branch `main`.
Leave Root Directory empty. Select **Free**, with no disk, database or paid add-ons.

Build command:

```sh
pip install -r requirements.txt
```

Start command (run from the repository root so `gunicorn.conf.py` is loaded):

```sh
gunicorn render_wsgi:app --bind 0.0.0.0:$PORT --workers 1 --worker-class gthread --threads 2 --timeout 120
```

Set these environment variables in Render:

| Variable | Value |
|---|---|
| `PYTHON_VERSION` | `3.12.10` |
| `CSR_PUBLIC_MODE` | `1` |
| `FLASK_DEBUG` | `0` |

Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME`; do not override them.
The latter must be the exact service hostname, without a URL scheme, slash or port.
The entry point fails closed if public mode is not explicitly enabled or the
hostname is invalid. Custom domains require a separate reviewed configuration.
Set the HTTP health-check path to `/`. Disable automatic deployment initially
and deploy the reviewed commit manually. Do not set `GUNICORN_CMD_ARGS` or enable
preload, reload, extra workers, access logs or forwarding-header overrides.

## Security and process model

Only the exact Render hostname is trusted. POST Origin must match its fixed
`https://` origin. Render terminates TLS; the application does not need forwarded
scheme, host or client-IP headers. Gunicorn configuration trusts no forwarding
headers, and no ProxyFix middleware is installed. Caller-controlled headers cannot
enable public mode, change the accepted origin or turn a remote request into a
local request.

Signed tab tokens, CSRF checks, owner-bound cache handles, no-store headers and
the existing generic user-facing errors remain intact. The signing key is
generated with the existing cryptographically secure random source in the worker;
no shared/persistent secret is required or checked into Git. Never place account
credentials, API tokens or real reports in the repository, build arguments or logs.
Debug is forced off by the factory regardless of `FLASK_DEBUG`.

Exactly one Gunicorn worker is required because signing keys, analysis cache and
resource gates are process-local. Two gthread HTTP threads share the existing
locked cache, one-parser semaphore, request/intake bounds and shared PDF/PNG
rendering gate. This preserves isolation and bounds; it does not promise parallel
upload admission or Render memory qualification. The parser subprocess remains
isolated with its unchanged 30-second deadline. Gunicorn's 120-second liveness
timeout does not extend that parser deadline or create a dashboard session expiry.

Temporary spools, font caches and generated runtime metadata use the existing
ignored ephemeral directories. Reports are returned in memory, not permanently
stored. Restart/spin-down loses server cache and the signing key; the existing
live-tab recovery must rebuild its own data and cannot access another tab's report.
Free-service sleep/restarts and resource constraints are deployment limitations.

## Initial verification

After connecting Render to the owner GitHub account (authorize this repository
only), confirm **Free** before creating the service. Check successful dependency
installation, Gunicorn startup with one gthread worker, listening port, deploy
commit and HTTP health check. Open the Render-provided HTTPS URL and verify the
welcome page, logo, favicon and static assets. Inspect logs for immediate startup
or memory failures; do not log uploads, tokens or report contents. Detailed live
functional qualification belongs to Phase 4C. Windows WSGI tests do not establish
successful Gunicorn startup or Render memory suitability.

References: [Render Flask guide](https://render.com/docs/deploy-flask),
[Python version](https://render.com/docs/python-version),
[built-in environment](https://render.com/docs/environment-variables),
[health checks](https://render.com/docs/health-checks),
[Gunicorn settings](https://gunicorn.org/reference/settings/).
