# ShiftLogic Engineering Notes — v0.3

## 1. Planning problem

**Input**: employees `E`, shifts `S`; each employee has skills, unavailable dates and a maximum number of minutes for the entire demo period. Each shift has start/end local timestamps, required skill and number of staffing slots.

**Decision**: binary `x[e,s]` is 1 if employee `e` works shift `s`.

For each shift `s`, integer `u[s] >= 0` is the number of **unfilled positions**. We enforce:

```
for each shift s:
  sum(x[e,s] for eligible employees e) + u[s] == s.required
```

## 2. Hard constraints

Eligibility requires:

- Worker holds the requested skill.
- Worker is not absent on the shift date.
- Individual shift duration does not exceed the worker's total hour cap.

For each worker:

- The sum of assigned minutes cannot exceed their cap.
- Pairs of shifts are mutually exclusive if they overlap or leave **less than 11 hours** between the end of the earlier shift and the start of the later shift.

The demo currently uses local naive times, a single event and three consecutive days. It does not claim to be complete German labor-law compliance or a payroll system.

## 3. Soft objectives and priority

The CP-SAT objective for this **small fixed-size demonstration** is:

```
minimize
  1_000_000 * sum(unfilled positions)
  + 1_500   * sum(previous assignments not retained, if still eligible)
  + 1       * sum(abs(assigned_minutes[e] - equal_share_target))
```

Priority by intent:

1. Fill as many roles as possible while honoring hard rules.
2. Avoid unnecessary changes compared to the previous stored plan.
3. Reduce differences from the ideal equal-hours target.

The fixed weights are adequate for the **small seeded scenario**, but not guaranteed to preserve strict lexicographic priority for arbitrarily large inputs. The next stage should use multiple solver passes and explicit priorities.

## 4. Uncovered roles and explanation

The model does **not** fake 100% coverage. If no legal assignment is possible, the `u[s]` variable remains positive and the UI shows an open position.

Explanations are **prechecks**, not a complete solver unsatisfiability certificate:

- No person with matching qualification -> no qualified staff.
- No eligible worker for the shift -> unavailable under hard rules.
- Fewer locally eligible workers than needed -> staff-count shortfall.
- Otherwise -> global capacity/rest/overlap issues; exact root cause needs further diagnostics.

## 5. Replanning

Every optimization and manual assignment change creates a new `Plan` with `previous_plan_id`, preserving assignment history. Manual edits also require `expected_plan_id`, validate the entire resulting plan, and refuse edits after absences changed. Changes count removed and added `(shift_id, worker_id)` pairs. The application is currently single-user/local only. Concurrency and versioning will matter in production.

## 6. Database safety

- Startup calls SQLAlchemy `create_all` only, never `drop_all`.
- Seeding is idempotent and never deletes records.
- `backend/tests/conftest.py` **overrides `DATABASE_URL` before importing the application**, pointing at SQLite in an isolated temporary directory and failing if it isn't SQLite.
- No test calls `drop_all`, `DELETE`, `TRUNCATE`, or `docker compose down -v`.
- PostgreSQL is in a named Docker volume and is inaccessible from the host network by default.

## 7. Known limitations

- No database migrations yet. `create_all` only creates missing tables; schema changes will need Alembic.
- Worker master data edits limited to absences; manual staff assignment edits are available, but there is no event/shift CRUD.
- Static local-demo time zones (naive datetimes) need proper IANA time-zone support before deployment.
- No login, tenant separation, audit security controls, role-based permissions, or data privacy controls.
- On timeout, OR-Tools can return `FEASIBLE`, meaning a valid solution was found but optimality was not proven. The UI must not claim global optimality in that case.
- Test coverage covers safety predicates, seed/API and optimization invariants; realistic stress/performance benchmarks and fairness evaluation remain pending.
