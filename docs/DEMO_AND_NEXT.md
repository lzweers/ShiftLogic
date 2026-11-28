# ShiftLogic v0.3 — Demo walkthrough

## Demonstrate validated manual staffing

1. Start Docker Compose and open **Einsatzplanung**.
2. Run **Plan berechnen** (if no saved plan exists). This calls OR-Tools CP-SAT.
3. Select a staffed shift. Each card shows the assigned workers' initials and abbreviated names.
4. The matching panel lists **Bereits eingeplant**, **Gutes Match**, **Nicht einsetzbar** in that order.
5. Click **Entfernen** for one assigned person. The slot becomes open and a new **MANUAL** plan version is stored, retaining the previous snapshot.
6. Click **Zuweisen** on a suitable alternative. The backend checks qualifications, absences, work-hour cap, overlap, 11-hour demo rest rule, and slot capacity **before** saving.
7. Inspect updated coverage, worker name on the card, and plan changes in **Auswertungen**.
8. Try **Ausfall simulieren**. Once absences are changed, manual editing is disabled until **Neu optimieren** has recalculated a consistent plan.
9. Export the updated plan as CSV if desired.

## Portfolio evidence

- `backend/app/solver.py`: CP-SAT solver and independent hard-constraint validator.
- `backend/app/main.py`: validated manual assignment/remove APIs and immutable plan versioning.
- `backend/tests/test_zz_manual_assignments.py`: SQLite-only API tests for updates, reversions, stale versions, conflicts, and persistence.
- `frontend/src/App.tsx`: matching interactions and readable error states.
- `docs/MANUAL_ASSIGNMENTS_V03.md`: documented API contract and limitations.

## Next milestone

v0.4: create/edit fictional employees, skills, events, and shifts. Preserve the current safety guarantees. See `docs/NEXT_MILESTONE.md`.

This remains a **local demo** without authentication or guarantees of labor-law compliance. Do not deploy it publicly with real employee data.
