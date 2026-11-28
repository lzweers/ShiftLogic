# ShiftLogic v0.8.0 — Core Stability, step 1

## Changes
- Shared occupied-date calculation across solver eligibility, matching, conflict and leave analysis. End timestamps are exclusive; a shift ending exactly at midnight does not occupy the next day.
- Shared assessment of saved assignments in workspace and conflict analysis. `assigned_count` now counts effective covered positions, capped by each shift's demand. `saved_assignment_count` counts active saved pairs; `assignments` still contains the saved active pairs. Inactive references are reported separately. `shift_coverage` exposes per-shift counts. Existing plans are never rewritten by this assessment.
- Surplus staffing is a critical shift-level issue, with explicit surplus counts. No specific person is blamed for a surplus. For hypothetical replacement previews only, otherwise valid surplus assignments are removed in deterministic worker-ID order. Direct application is disabled if any invalid, surplus or inactive assignments exist, or the plan is outdated.
- Dashboard, schedule and charts use effective coverage; conflict details expose surplus counts. Vacation overview includes overnight shifts and all affected days, including month/year boundaries.
- API and frontend version updated to 0.8.0.

## Limits
Coverage is a conservative read-only estimate, not a new optimized plan: all assignments involved in a rest/capacity conflict are excluded. The existing whole-horizon hours cap and solver objective have NOT changed. Weekly hours, concurrency hardening, immutable history, frontend lockfile and public sandbox remain future work. No database migration, authentication or production compliance claims.

## Local verification (from project root)
```powershell
docker compose up -d --build
docker compose exec backend python -m pytest -q
docker compose exec frontend npm run build
Invoke-RestMethod http://localhost:8001/api/health
```
Open http://localhost:5174. Check plan generation, conflict analysis, leave, dashboard and matching. Tests use isolated SQLite, not the PostgreSQL volume. Do not use `docker compose down -v` to upgrade.
