# ShiftLogic v0.3 — Manual staffing with server-side constraints

This release makes the right-hand matching panel **actionable** while preserving the full optimizer and the existing demo data.

## How it works

1. Calculate an initial plan using **Plan berechnen** if no plan exists.
2. Click a shift. The matching panel lists **Bereits eingeplant**, **Gutes Match**, and **Nicht einsetzbar** in that order.
3. Click **Entfernen** on an assigned worker. The old plan is preserved and a new `MANUAL` plan version is saved.
4. When the shift has an open slot, click **Zuweisen** on an eligible worker. The backend validates *all* hard constraints before saving. The UI reloads the new plan and candidate list.
5. Use **Auswertungen** to inspect the difference to the immediately previous plan.

If a shift is already full, the **Zuweisen** action is disabled and reads **Voll**. To replace someone, first remove an existing assignment. Candidate eligibility is a deterministic precheck, **not a solver-provided confidence score**.

## API endpoints

- `POST /api/shifts/{shift_id}/assignments` with JSON `{ "worker_id": 7, "expected_plan_id": 3 }`
- `DELETE /api/shifts/{shift_id}/assignments/{worker_id}?expected_plan_id=3`

The plan ID is mandatory: a stale browser tab will receive **409 Conflict** instead of overwriting a newer plan. A request is also rejected if absences have changed since the last saved plan; first run a new optimization.

Both endpoints return the new plan snapshot. They use the same `validate_assignments()` hard-rule checks as the solver:
- Required qualification
- Absence on the assigned date
- Overlapping assignments and the 11-hour demo rest rule
- Worker hour cap across all assignments
- Maximum staffing per shift and duplicate prevention

Unknown workers/shifts return **404**, invalid body data **422**, and invalid/stale assignments **409** with a readable error message.

## Persistence and limitations

Manual edits are **append-only snapshots** in the existing `plans` and `assignments` tables, with `previous_plan_id` pointing to the former plan. There are **no migrations and no database resets**. The previous plan is never mutated by a manual edit.

This is a local single-operator demo, not a multi-user production scheduler. It does **not** include authentication, a general undo button, audit users/roles, guaranteed concurrent editing across multiple clients, labor-law compliance, or locking manual choices against a subsequent full optimization. A full reoptimization **may change manual assignments**. Time-zone handling is still simplified.

## Testing

Backend:

```powershell
docker compose run --rm backend python -m pytest -q
```

The tests force isolated SQLite before application import and create separate in-memory SQLite databases for manual-edit scenarios. No PostgreSQL test operations, `drop_all`, or `docker compose down -v` are used.

Frontend:

```powershell
docker compose run --rm frontend npm run build
```

The frontend checks require the dependencies installed in your Docker image. Backend checks executed outside Docker may skip OR-Tools tests when `ortools` is not installed.
