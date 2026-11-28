# ShiftLogic v0.5 – Simulations, hard deletion, plan history

## Why this update exists

Prior to v0.5, clicking **Ausfall simulieren** used the same endpoint as manual leave. No provenance existed, so a simulated absence could not be distinguished from a genuine absence. The v0.5 API stores **new** simulated absences separately in `simulated_absences` while continuing to use `workers.unavailable_dates` for scheduling and solver rules.

## Simulation lifecycle

- `POST /api/simulations/absences` — `{ "worker_id": 1, "date": "2026-11-25" }`; refuses dates that are already marked unavailable (409). The marker and worker absence are saved in a single transaction.
- `DELETE /api/simulations/absences/{worker_id}?day=2026-11-25` — reverts one marked simulation.
- `DELETE /api/simulations/absences` — reverts all **marked simulated** absences only. It does not erase manually entered leave.
- `PATCH /api/workers/{worker_id}/absence` — manual edit. A manual edit to an existing simulated date converts that date to a manual absence (or clears it) by removing its simulation marker.
- `GET /api/workspace` — adds `simulated_absences`, with employee/date details for display.

### Pre-existing absences from older versions

**Important:** Simulations performed before v0.5 cannot be retrospectively identified. Their dates remain regular absences. Remove those dates individually in **Verfügbarkeit**; alternatively, the deliberately separate **Alle Abwesenheiten zurücksetzen** operation deletes **all** dates (including genuine leave and simulations). That operation requires the exact confirmation phrase `ALLE_ABWESENHEITEN_ZURUECKSETZEN` and is exposed as `POST /api/absences/clear-all`.

Every actual change marks the previously saved plan as stale. Re-run optimization to obtain a valid current plan. Resetting leave **does not** silently revert past plan versions or auto-assign staff.

## Worker hard delete

**Verwaltung → Mitarbeitende → trash icon.** A two-step workflow loads a server-computed preview and requires entering the exact employee name.

- `GET /api/manage/workers/{worker_id}/deletion-preview` provides linked assignment rows, distinct linked shifts and plan versions (including archived employee records).
- `DELETE /api/manage/workers/{worker_id}` requires JSON `confirmation_name`, `expected_assignments`, `expected_plan_versions`. If linkage counts have changed since the preview, the API returns 409; if the name differs, 422.
- The action **hard-deletes** the worker, their simulated absence markers, archival marker and **all assignment records in every plan version** in one transaction. **Shift and event records remain** with unchanged staffing requirements. The plan is marked stale.
- **Past plan versions are not immutable following this deletion.** Their shells remain but their staff assignment rows are retroactively redacted. Historical assignment counts change. This tradeoff is deliberate for the demo's complete personal-data deletion feature, and is explicitly shown in the UI. Archival is preferable when audit history needs to be preserved.

This is a **local, unauthenticated demonstration**. Do not deploy this management API to the public internet. Production use would additionally require authentication, RBAC, audit policy, safe transaction isolation and documented retention/erasure rules.

## Plan history

`GET /api/workspace` adds `plan_history`, containing the 10 latest saved plan versions (ID, timestamp, origin/status and the number of **currently retained** assignment rows). The **Auswertungen** page displays these versions; the values reflect any hard-delete redaction.

## Data migration and safe testing

- v0.5 adds **one table**, `simulated_absences`. `Base.metadata.create_all()` creates missing tables only. No destructive schema operation is used.
- v0.4 worker, shift, event, assignment and plan rows are retained on upgrade.
- Startup seeding checks for both existing worker **and existing event** rows, so deliberately deleting every employee won't recreate the demo team on restart.
- Backend tests run against **in-memory SQLite** or forced, temporary SQLite, not PostgreSQL. They test simulation/reset safeguards, deletion previews, foreign-key cleanup, old-schema upgrades and the no-reseed case.
- Always back up real local data before using the irreversible delete button. **Never use `docker compose down -v`** unless deliberately destroying the database volume.

## Example UI check

1. Calculate a schedule, click a staffed shift and **Ausfall simulieren** twice.
2. Verify the yellow simulation count and open **Verfügbarkeit**.
3. Reset one item from the simulated absence list, then reset the remaining simulations. Regular manual leave (if any) must remain.
4. Reoptimize to generate a valid updated plan.
5. Open **Verwaltung → Mitarbeitende** and click the trash icon for a *fictional test person*. Check the preview, type their exact name to confirm and delete only if intentional.
6. Verify that the person disappears from the employee list, their assignments are gone and the shifts still exist. Reoptimize.
7. Visit **Auswertungen** to inspect the latest plan versions.
