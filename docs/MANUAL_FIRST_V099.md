# ShiftLogic v0.9.9 – Manual-first planning

The local and sandbox APIs now permit a first manual assignment without invoking CP-SAT. The client sends `expected_plan_id: null` explicitly when there is no current plan. A successful validated assignment creates the first `MANUAL` plan snapshot in a single transaction; a rejected assignment leaves the workspace without a plan. An existing plan still requires its exact ID. A stale empty-view request cannot overwrite a plan created by another request. Qualification exceptions still require explicit confirmation, and all other hard rules remain enforced. Subsequent edits append plan versions. No migration or data reset is required.

The planning screen and demo welcome screen explain both entry paths. Existing stale-plan safeguards remain: after changing master data or absences, re-optimize before editing the saved plan. For assignments that must survive optimization, use the existing assignment-lock feature.

## Acceptance

- In a fresh sandbox, select a shift and assign one suitable worker before optimization. Verify that one position is filled and the plan is manual.
- Add another eligible worker and remove one. Run optimization, then edit the result again.
- Open a separate browser profile and verify that it has no plan. Reset the first session and check that manual-first still works.
- Run the backend tests and local/production frontend builds. The real-solver sandbox test exercises manual → optimized → manual transitions when OR-Tools is installed.

Use the existing Render configuration from `PUBLIC_SANDBOX_V098.md`. Commit the audited `frontend/package-lock.json` after updating the frontend package version to 0.9.9; the production Dockerfile requires it. Do not commit backups or private data.
