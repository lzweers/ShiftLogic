# ShiftLogic v0.9.5 — Plum Operations UI

The selected fourth design reference is implemented as an independent product identity: slate navigation, plum accent, light lavender-grey surfaces, serif header, muted avatars and status-specific colors. The existing React views and controls remain functional; no new npm packages, fonts, or external assets are required.

- Planning: revised three-column proportions, illustrated empty state, better shift-card hierarchy, status ribbon and matching panels.
- Coverage: live-data donut and existing per-day bars, with scope explicitly labelled (all dates in the selected event filter, not the visible week). No artificial KPI values are used by the application.
- Secondary views: consistent colors for dashboard, conflicts, scenarios, vacation, management, team, qualifications, availability, reports, forms and dialogs.
- Responsive: narrow desktop toolbar, stacked panels on smaller screens, scrollable charts, mobile navigation, visible keyboard focus and existing reduced-motion support.
- Green/amber/red remain semantic coverage and warning colors; plum is the product accent and chart series color. Vacation status colors are consistent across calendar and list.

## Upgrade

Run the versioned PowerShell updater from the project root. It preserves the locally installed npm dependency versions and lockfile. Set the frontend version with `npm pkg set version=0.9.5` from `frontend`, refresh the lockfile with `npm install --package-lock-only`, then `npm ci` and `npm run build`. Rebuild Docker and run backend tests and frontend build. API health should report 0.9.5.

No database migration or solver, API contract, assignment, scenario, or scheduling-rule changes. The backend version metadata alone changes. The sandbox remains a separate future release; do not expose this unauthenticated local application publicly.

## Verification

61 isolated SQLite backend tests passed; OR-Tools test module skipped in the authoring environment. TSX syntactic transpilation and CSS parsing checked. Chromium layout checked with static JSX-derived markup using fictional fixture data and placeholder icons, not a live React runtime or end-to-end test. Full dependency build, CP-SAT and PostgreSQL integration remain local acceptance checks.
