# ShiftLogic v0.9.8 – Public Sandbox

The normal `docker compose up -d --build` still uses the local PostgreSQL database and its existing volume. The sandbox is a **different entrypoint**, `app.sandbox:app`, with its own temporary SQLite database per opaque cookie. It reuses the existing API handlers and real CP-SAT solver, but never starts the local lifespan or selects the local database dependency. No migration to local PostgreSQL is required.

## Local preview (Windows PowerShell)

From the project root, retain your audited frontend lockfile. If starting from the source ZIP without a lockfile, create one and review the audit before building. Use Node 22 for parity with Docker. The production Dockerfile requires the lockfile explicitly.

```powershell
cd frontend
npm pkg set version=0.9.9
npm install --package-lock-only
npm ci
npm audit
npm run build
cd ..
docker compose -p shiftlogic-demo -f compose.sandbox.yaml up -d --build
Invoke-RestMethod http://localhost:5175/api/health
```

Open **http://localhost:5175** (not 127.0.0.1; the origin is intentionally exact). The local full version can still run on port 5174. Stop just the sandbox with `docker compose -p shiftlogic-demo -f compose.sandbox.yaml down`.

Click Demo starten, manually assign a suitable worker or calculate a plan, try a simulated outage, compare strategies in Szenarien, then reset. A separate private/incognito browser profile should start with fresh seed data; normal tabs in one profile intentionally share one cookie. Do not enter real employee data. Cookies are strictly necessary for isolation; include this and the hosting/privacy details in your published privacy notice before linking the demo.

## Guardrails

- Fixed 30 minute session lifetime (not sliding); resets rotate the random cookie and remove its database. Sessions are also cleared on process shutdown and periodically swept (every 30 seconds), once in-flight requests finish. Host restarts destroy active demo state.
- Up to 12 concurrent sessions, 12 creations/resets per minute, 600 API requests, 80 write attempts and 15 solver attempts per session; reset starts new budgets. Up to 24 active API requests globally and six per session. A single global mutation gate protects solver/DB writes. Busy or exhausted sessions return a clear 409/429/503 response. Limits are coarse demo safeguards, not production DDoS protection or a guarantee of free-tier capacity.
- Up to 20 workers, 24 shifts, 5 events, 12 skills and 40 leave requests including archived records. Existing input schema validation and solver time budget (8 seconds, single search worker) remain in effect. JSON request bodies are bounded at 16 KiB; request read deadline is five seconds.
- Same-origin mutations only, HttpOnly + SameSite=Strict cookies; HTTPS uses Secure cookies. API responses are not cached. Static assets and API are served from the same origin, no CORS exceptions; Swagger/OpenAPI disabled in sandbox. CSP restricts external content and framing. No user accounts or real personal data.
- Single-process deployment only: the admission control and session registry are process-local. Do not increase Uvicorn workers or replicas. An isolated database is not an authentication system.

## Render deployment

1. Test locally, commit the source, **including frontend/package-lock.json**, but never `.env`, DB files, backups, node_modules or dist. Review `npm audit` before release.
2. Create a Docker web service from the GitHub repository, select branch `main`, Dockerfile path `./Dockerfile.sandbox`, health check `/api/health`. No PostgreSQL service or persistent disk needed. `render.yaml` is provided as an optional Blueprint.
3. `SANDBOX_ORIGIN` must exactly match the public HTTPS origin (no path). By default the app reads Render's `RENDER_EXTERNAL_URL`; if missing, set `SANDBOX_ORIGIN` manually to the assigned public URL and redeploy. Never set it to the portfolio domain. No secret environment variables are required. Docker binds `PORT` (default 10000). Keep one worker, one instance.
4. Open the live URL, test session creation, optimization, scenarios, isolation in a second browser profile, reset and HTTPS cookie behavior. Confirm the service stays within its resource limits and watch for cold starts. Check real browser builds and resource usage before adding it to the portfolio.

## Test commands

```powershell
docker compose up -d --build
docker compose exec backend python -m pytest -q
docker compose exec frontend npm run build
```

Tests cover no-session access, seed data, separate databases, reset/token rotation, expiry, CSRF origin rejection, payload limits, HTTPS cookies, CSP/static content, capacity and concurrent solver gating. The real CP-SAT sandbox integration test runs when OR-Tools is available. The test suite still forces an isolated test database; it never connects to the local PostgreSQL volume.
