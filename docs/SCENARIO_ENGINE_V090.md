# ShiftLogic 0.9.0 – Scenario & Decision Engine

## Workflow
1. Compute a regular plan. In **Szenarien**, optionally fix existing qualified assignments. Fixed assignments are hard constraints; remove a fix before changing the assignment. Invalid locks are reported, not silently removed (even after a shift or person is archived).
2. Create named scenarios with either strategy and up to 30 hypothetical person/day absences (including dates touched by overnight shifts). A preview is a separate stored result; no live plan or absence changes. Up to 30 saved variants.
3. Compare original coverage, coverage without re-planning under the hypothetical absence, and optimized coverage. Inspect added/removed assignments, remaining gaps, and workload totals. Compare variants with the same base and assumptions for a fair strategy comparison.
4. Apply only after confirmation. This creates a new plan version (`SCENARIO`); hypothetical absences are NOT entered in the leave ledger or master data. Record real absences separately. Applying invalidates other previews from the old base. Scenario KPIs are snapshots, while detail names are resolved from current master data.

## Implementation
- `assignment_locks`, `planning_scenarios`, `plan_optimization`: three additive tables created by the existing `create_all` startup. No existing columns modified, no reset needed.
- Lock requests check expected plan ID and eligibility. Unassigning a locked pair returns HTTP 409. Invalid lock combinations are refused by the solver. Explicit skill overrides cannot be locked (optimizer requires qualification).
- `GET/POST /api/scenarios`, `POST /api/scenarios/{id}/apply`, `DELETE /api/scenarios/{id}`, `PUT /api/planning/locks/{shift_id}/{worker_id}`.
- Canonical workspace fingerprint includes latest plan, effective absences, locks, master-data revision and active scheduling data. Stale scenario apply returns 409. Apply independently validates the assignments against live rules and locks. Mutations use the existing write gate.
- Solver statistics: elapsed wall-clock ms (model build and solve), candidate variable count, number of locks, proven objective stages, objective values. Candidate count is not a count of people; fairness deviation is in minutes. Stats describe the original calculation, not a new proof after a master-data edit. Older plans have no statistics.
- Permanent worker deletion purges all scenario previews (which can include that person's IDs/workload) and their locks. The UI shows the number of affected scenarios and requires a matching preview count.

## Verification
`docker compose exec backend python -m pytest -q` (isolated SQLite for tests; OR-Tools tests available in Docker). `docker compose exec frontend npm run build`. The API tests mock the solver explicitly; separate solver tests exercise CP-SAT locks.

## Limitations
Local demo only. No authentication or isolated public sessions yet. No scoped optimization by chosen event/week, real timezone/DST support, immutable historical master-data names, or full UI redesign yet. Scenario variants simulate temporary absences only, not arbitrary demand or staff edits. No legal-compliance guarantee. Do not publish this version as a shared public demo.
