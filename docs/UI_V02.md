# ShiftLogic UI v0.2 – Dark Planning Workspace

## What changed

- Default route now displays the staffing board, not a generic welcome dashboard.
- Left pane: open shifts (or needed positions before the first solve), grouped by date.
- Center: day-grouped shift cards with real assigned/required counts and colored staffing state.
- Right: candidates for the clicked shift, grouped into *eligible*, *already assigned* and *excluded*, with reasons for hard-rule exclusions.
- Coverage bars are derived from the saved plan, not sample percentages.
- A separate employee view, skill matrix, absence editor, analytics and constraint overview are accessible from the navigation.
- Toolbar: week/month navigation, role filter, hide filled shifts, card/list view, optimizer action.
- Plan recalculation, absence simulation and CSV export remain operational.

## Actual API integration

`GET /api/workspace`: workers, shifts, latest plan and rule flags.

`GET /api/shifts/{id}/candidates`: **read-only** preview. For each worker, the endpoint checks:

1. Required role / skill.
2. Absence on the shift's **start date** (same scope as the current solver).
3. Conflict with already assigned shifts: overlap or less than 11 h rest.
4. Remaining hour quota in the latest plan.

Candidates are sorted by eligibility state and assigned hours. This is **not** a probability, ML model or optimization score. A candidate can be individually eligible but unavailable for a globally optimal plan; the solver decides actual assignments.

The right pane intentionally does **not** show an unimplemented "Assign" button. Manual edits with server-side validation belong to a later milestone.

## Limitations and next development

- The project has no authentication or legal compliance certification.
- Times are naive local demo timestamps. Proper time zones and DST are not yet implemented.
- The absence model covers full days (based on shift start), not partial-day restrictions.
- The candidate explanations are rule checks against the current persisted plan, not a formal unsatisfiable-core diagnosis.
- Existing plan history persists in PostgreSQL; no destructive SQL migrations are run by this update.
- Real workers/clients/venues must not be entered into this local portfolio demo.

## Local verification

- `docker compose run --rm backend python -m pytest -q` (SQLite-isolated)
- `docker compose run --rm frontend npm run build`
- Open `http://localhost:5174` and test plan, selected shift, matching, absence and replan.
