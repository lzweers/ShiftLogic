"""ShiftLogic v1.0.0 API – local demo only, no authentication."""
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Literal
from threading import Lock
from .models import utcnow_naive
import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel as SchemaModel, Field, field_validator, model_validator
from sqlalchemy import select, delete, func, distinct, text
from sqlalchemy.orm import Session

from .database import Base, SessionLocal, engine
from .models import Worker, Shift, Event, Skill, Plan, Assignment, ArchivedEntity, SimulatedAbsence, LeaveRequest, QualificationOverride, AssignmentLock, PlanningScenario, PlanOptimization
from .seed import seed_demo
from .management import (active_data, archived_ids, all_management_data, is_outdated,
                         mark_changed, ensure_record, require_active, require_skill,
                         modify_archive, ensure_skill_catalog)
from .solver import optimize, shortage_explanation, incompatible, validate_assignments, eligible, occupied_dates, exceeded_weeks, week_minutes, weekly_load
from .leave import planning_workers, approved_days_by_worker, active_leave_overlap, overview as leave_overview, row_data
from .conflicts import analyze as analyze_conflicts, assignment_health

from . import scenarios as sc

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # create_all only creates missing tables – never drops or truncates tables.
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_demo(db)
        ensure_skill_catalog(db)
    yield


app = FastAPI(title="ShiftLogic API", version="1.0.0", lifespan=lifespan,
              description="Constraint-based planning demo. Local development only.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5174", "http://127.0.0.1:5174"],
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type"])


_write_lock = Lock()


def get_db(request: Request):
    # All API mutations share one gate. PostgreSQL additionally serializes
    # transactions across processes. The lock is acquired before reading data.
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if not _write_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Eine andere Planungsänderung läuft. Bitte erneut versuchen.")
        try:
            with SessionLocal() as db:
                if db.get_bind().dialect.name == "postgresql":
                    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(73942081)")):
                        raise HTTPException(status_code=409, detail="Eine andere Planungsänderung läuft. Bitte erneut versuchen.")
                yield db
        finally:
            _write_lock.release()
    else:
        with SessionLocal() as db:
            yield db


class AbsenceInput(SchemaModel):
    date: date
    unavailable: bool


class ManualAssignmentInput(SchemaModel):
    worker_id: int = Field(gt=0)
    expected_plan_id: int | None = Field(gt=0, description="Null only for the first manual assignment; otherwise the current plan ID.")
    override_qualification: bool = False
    confirmation: str = ""



def workers_data(workers):
    return [{"id": w.id, "name": w.name, "skills": w.skills,
             "max_hours": w.max_minutes / 60,
             "unavailable_dates": w.unavailable_dates}
            for w in workers]


def shifts_data(shifts):
    return [{"id": s.id, "event_id": s.event_id, "event": s.event.name, "venue": s.event.venue,
             "label": s.label, "skill": s.skill, "start": s.starts_at.isoformat(),
             "end": s.ends_at.isoformat(), "required": s.required} for s in shifts]


def plan_data(db: Session, plan: Plan | None, workers, shifts):
    if plan is None:
        return None
    valid_shifts = {s.id for s in shifts}
    valid_workers = {w.id for w in workers}
    pairs = {(a.shift_id, a.worker_id) for a in plan.assignments
             if a.shift_id in valid_shifts and a.worker_id in valid_workers}
    previous_pairs = set()
    if plan.previous_plan_id is not None:
        previous = db.get(Plan, plan.previous_plan_id)
        if previous:
            previous_pairs = {(a.shift_id, a.worker_id) for a in previous.assignments
                              if a.shift_id in valid_shifts and a.worker_id in valid_workers}
    overrides = {(r.shift_id, r.worker_id) for r in db.scalars(select(QualificationOverride).where(
        QualificationOverride.plan_id == plan.id)).all() if (r.shift_id, r.worker_id) in pairs}
    problems, _, actual, effective, surplus, orphaned = assignment_health(workers, shifts, plan, overrides=overrides)
    counts = {s.id: min(s.required, len(effective[s.id])) for s in shifts}
    filled = sum(counts.values())
    shortfalls = []
    for s in shifts:
        missing = max(s.required - counts[s.id], 0)
        if missing:
            shortfalls.append({"shift_id": s.id, "missing": missing,
                               "reason": ("Im manuell angepassten Plan offen; Matching prüfen oder erneut optimieren."
                                          if plan.solver_status == "MANUAL"
                                          else shortage_explanation(s, workers))})
    total = sum(s.required for s in shifts)
    stats = db.get(PlanOptimization, plan.id)
    return {
        "optimization": stats.data if stats else None,
        "id": plan.id, "created_at": plan.created_at.isoformat() + "Z",
        "status": plan.solver_status, "required_count": total,
        "assigned_count": filled, "coverage_percent": round(filled * 100 / total, 1) if total else 0,
        "saved_assignment_count": len(pairs), "invalid_assignment_count": len(problems),
        "overstaffed_positions": sum(surplus.values()), "orphaned_assignment_count": orphaned,
        "shift_coverage": [{"shift_id": s.id, "assigned_count": len(actual[s.id]),
                            "valid_count": counts[s.id], "overstaffed_count": surplus[s.id],
                            "invalid_count": sum((s.id, wid) in problems for wid in actual[s.id])} for s in shifts],
        "assignments": [{"shift_id": sid, "worker_id": wid} for sid, wid in sorted(pairs)],
        "qualification_overrides": [{"shift_id": sid, "worker_id": wid} for sid, wid in sorted(overrides)],
        "shortfalls": shortfalls,
        "removed_from_previous": len(previous_pairs - pairs) if plan.previous_plan_id else 0,
        "added_since_previous": len(pairs - previous_pairs) if plan.previous_plan_id or plan.solver_status == "MANUAL" else 0,
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "1.0.0"}


def simulated_absences_data(db: Session) -> list[dict]:
    """Only absences introduced through the simulator, not genuine leave."""
    items = db.scalars(select(SimulatedAbsence).order_by(SimulatedAbsence.day, SimulatedAbsence.worker_id)).all()
    names = {w.id: w.name for w in db.scalars(select(Worker)).all()}
    return [{"worker_id": row.worker_id, "name": names.get(row.worker_id, "Unbekannt"),
             "date": row.day} for row in items]


@app.get("/api/workspace")
def workspace(db: Session = Depends(get_db)):
    workers, events, shifts = active_data(db)
    projected_workers = planning_workers(db, workers)
    latest = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1)).first()
    history = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(10)).all()
    return {
        "plan_history": [{"id": p.id, "created_at": p.created_at.isoformat() + "Z",
                          "status": p.solver_status, "assignments": len(p.assignments),
                          "previous_plan_id": p.previous_plan_id} for p in history],
        "workers": workers_data(projected_workers), "shifts": shifts_data(shifts),
        "events": [{"id": e.id, "name": e.name, "venue": e.venue} for e in events],
        "manage": all_management_data(db),
        "simulated_absences": simulated_absences_data(db),
        "approved_leave_dates": [{"worker_id": wid, "date": d}
                                for wid, days in approved_days_by_worker(db, workers).items()
                                for d in sorted(days)],
        "plan": plan_data(db, latest, projected_workers, shifts),
        "assignment_locks": sc.pair_rows(sc.locks(db)),
        "plan_outdated": is_outdated(db, latest),
        "rules": {"min_rest_hours": 11, "max_one_overlapping_shift": True,
                  "skills_required": True, "absences_hard": True,
                  "max_hours_hard": True, "hours_period": "iso_week"},
    }


@app.get("/api/conflicts/analysis")
def conflict_analysis(db: Session = Depends(get_db)):
    """Read-only analysis of the active workforce and the newest saved plan.

    Makes no changes to the DB and does not call OR-Tools.
    """
    raw_workers, _, shifts = active_data(db)
    workers = planning_workers(db, raw_workers)
    latest = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1)).first()
    overrides = {(r.shift_id, r.worker_id) for r in db.scalars(
        select(QualificationOverride).where(QualificationOverride.plan_id == latest.id)
    ).all()} if latest else set()
    pending = db.scalars(select(LeaveRequest).where(LeaveRequest.status == "pending")).all()
    return analyze_conflicts(
        workers, shifts, latest,
        overrides=overrides,
        approved_absences=approved_days_by_worker(db, raw_workers),
        pending_leave=pending,
        outdated=is_outdated(db, latest),
    )


@app.patch("/api/workers/{worker_id}/absence")
def update_absence(worker_id: int, payload: AbsenceInput, db: Session = Depends(get_db)):
    """Manual absences take precedence over simulations on the same date."""
    worker = ensure_record(db, Worker, worker_id, "Person")
    iso = payload.date.isoformat()
    dates = set(worker.unavailable_dates or [])
    before = set(dates)
    if payload.unavailable:
        dates.add(iso)
    else:
        dates.discard(iso)
    marker = db.scalar(select(SimulatedAbsence).where(
        SimulatedAbsence.worker_id == worker_id, SimulatedAbsence.day == iso))
    if marker is not None:
        db.delete(marker)  # User explicitly set a permanent/manual availability.
    if dates != before or marker is not None:
        worker.unavailable_dates = sorted(dates)
        worker.updated_at = utcnow_naive()
        mark_changed(db)
        db.commit()
    return {"worker_id": worker_id, "unavailable_dates": worker.unavailable_dates}


class SimulateAbsenceInput(SchemaModel):
    worker_id: int = Field(gt=0)
    date: date


class ClearAllAbsencesInput(SchemaModel):
    confirmation: str


@app.post("/api/simulations/absences", status_code=201)
def add_simulated_absence(payload: SimulateAbsenceInput, db: Session = Depends(get_db)):
    """Log provenance; never tag a pre-existing manual absence as simulated."""
    worker = ensure_record(db, Worker, payload.worker_id, "Person")
    require_active(db, "worker", worker.id)
    day = payload.date.isoformat()
    if day in planning_workers(db, [worker])[0].unavailable_dates:
        raise HTTPException(status_code=409, detail="Person ist an diesem Tag bereits abwesend. Abwesenheit bitte unter Verfügbarkeit oder Urlaub bearbeiten.")
    worker.unavailable_dates = sorted(set(worker.unavailable_dates or []) | {day})
    worker.updated_at = utcnow_naive()
    db.add(SimulatedAbsence(worker_id=worker.id, day=day))
    mark_changed(db)
    db.commit()
    return {"worker_id": worker.id, "date": day, "simulated": True}


def _restore_simulated(db: Session, entries: list[SimulatedAbsence]) -> int:
    if not entries:
        return 0
    by_worker: dict[int, set[str]] = {}
    for entry in entries:
        by_worker.setdefault(entry.worker_id, set()).add(entry.day)
        db.delete(entry)
    for wid, days in by_worker.items():
        worker = db.get(Worker, wid)
        if worker is not None:
            worker.unavailable_dates = sorted(set(worker.unavailable_dates or []) - days)
            worker.updated_at = utcnow_naive()
    mark_changed(db)
    db.commit()
    return len(entries)


@app.delete("/api/simulations/absences/{worker_id}")
def restore_simulated_absence(worker_id: int, day: date, db: Session = Depends(get_db)):
    entry = db.scalar(select(SimulatedAbsence).where(
        SimulatedAbsence.worker_id == worker_id, SimulatedAbsence.day == day.isoformat()))
    if entry is None:
        raise HTTPException(status_code=404, detail="Kein simulierter Ausfall für diese Person und diesen Tag gefunden.")
    return {"restored": _restore_simulated(db, [entry])}


@app.delete("/api/simulations/absences")
def reset_simulated_absences(db: Session = Depends(get_db)):
    items = db.scalars(select(SimulatedAbsence)).all()
    return {"restored": _restore_simulated(db, items)}


@app.post("/api/absences/clear-all")
def clear_all_absences(payload: ClearAllAbsencesInput, db: Session = Depends(get_db)):
    """Explicit opt-in to clear legacy unmarked absences as well as simulations."""
    if payload.confirmation != "ALLE_ABWESENHEITEN_ZURUECKSETZEN":
        raise HTTPException(status_code=422, detail="Bestätigung fehlt. Alle manuell eingetragenen Abwesenheiten wären ebenfalls betroffen.")
    affected = 0
    for worker in db.scalars(select(Worker)).all():
        if worker.unavailable_dates:
            affected += len(worker.unavailable_dates)
            worker.unavailable_dates = []
            worker.updated_at = utcnow_naive()
    markers = db.scalars(select(SimulatedAbsence)).all()
    for marker in markers:
        db.delete(marker)
    if affected or markers:
        mark_changed(db)
        db.commit()
    return {"removed_dates": affected, "simulations_removed": len(markers)}


@app.get("/api/shifts/{shift_id}/candidates")
def shift_candidates(shift_id: int, include_unqualified: bool = False, db: Session = Depends(get_db)):
    """Explain candidate eligibility against the latest recorded plan.

    This is a feasibility preview, not a CP-SAT ranking.
    It never writes to the database.
    """
    shift = db.get(Shift, shift_id)
    if shift is None:
        raise HTTPException(status_code=404, detail="Schicht nicht gefunden")
    raw_workers, _, shifts = active_data(db)
    workers = planning_workers(db, raw_workers)
    if shift.id not in {s.id for s in shifts}:
        raise HTTPException(status_code=404, detail="Schicht ist archiviert")
    latest = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1)).first()
    by_shift = {s.id: s for s in shifts}
    assignments_by_worker: dict[int, list[Shift]] = {w.id: [] for w in workers}
    assigned_this_shift: set[int] = set()
    if latest is not None:
        for assignment in latest.assignments:
            original = by_shift.get(assignment.shift_id)
            if original is not None and assignment.worker_id in assignments_by_worker:
                assignments_by_worker[assignment.worker_id].append(original)
            if assignment.shift_id == shift.id:
                assigned_this_shift.add(assignment.worker_id)
    result = []
    hidden_unqualified = 0
    for worker in workers:
        already = worker.id in assigned_this_shift
        if shift.skill not in worker.skills and not include_unqualified and not already:
            hidden_unqualified += 1
            continue
        other_shifts = [s for s in assignments_by_worker[worker.id] if s.id != shift.id]
        touched = week_minutes(shift)
        prior = weekly_load(other_shifts)
        prior_minutes = max(prior.get(week, 0) for week in touched)
        reasons = []
        if shift.skill not in worker.skills:
            reasons.append("Qualifikation fehlt")
        # A vacation on the overnight shift's second day also blocks assignment.
        if occupied_dates(shift) & set(worker.unavailable_dates or []):
            reasons.append("Als abwesend eingetragen")
        if any(incompatible(shift, s) for s in other_shifts):
            reasons.append("Überschneidung oder Ruhezeit unter 11 Stunden")
        if exceeded_weeks(worker, [*other_shifts, shift]):
            reasons.append("Wochenstundenlimit würde überschritten")
        state = "assigned" if already else ("eligible" if not reasons else "excluded")
        result.append({
            "worker_id": worker.id, "name": worker.name, "skills": worker.skills,
            "state": state, "reasons": reasons, "already_assigned": already,
            "qualification_match": shift.skill in worker.skills,
            "assigned_hours_other": round(prior_minutes / 60, 1),
            "weekly_hours": [{"week_start": week, "other_hours": round(prior.get(week, 0) / 60, 2),
                              "shift_hours": round(minutes / 60, 2)} for week, minutes in sorted(touched.items())],
            "max_hours": worker.max_minutes / 60,
        })
    priority = {"assigned": 0, "eligible": 1, "excluded": 2}
    result.sort(key=lambda row: (priority[row["state"]], row["assigned_hours_other"], row["name"]))
    return {"shift_id": shift.id, "plan_id": latest.id if latest else None,
            "candidates": result, "required_skill": shift.skill,
            "hidden_unqualified_count": hidden_unqualified, "include_unqualified": include_unqualified}


@app.post("/api/plans/optimize")
def calculate_plan(strategy: Literal["stability", "fairness"] = "stability", db: Session = Depends(get_db)):
    raw_workers, _, shifts = active_data(db)
    workers = planning_workers(db, raw_workers)
    latest = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1)).first()
    visible_ids = {(s.id, w.id) for s in shifts for w in workers}
    previous = {(a.shift_id, a.worker_id) for a in latest.assignments if (a.shift_id, a.worker_id) in visible_ids} if latest else set()
    try:
        result = optimize(workers, shifts, previous, strategy=strategy, locked_pairs=sc.locks(db))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        log.exception("Optimization failed")
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    plan = Plan(solver_status=result["status"], previous_plan_id=latest.id if latest else None,
                created_at=utcnow_naive())
    db.add(plan)
    db.flush()
    for sid, wid in result["pairs"]:
        db.add(Assignment(plan_id=plan.id, shift_id=sid, worker_id=wid))
    db.add(PlanOptimization(plan_id=plan.id, data=sc.optimization_data(result)))
    db.commit()
    db.refresh(plan)
    return plan_data(db, plan, workers, shifts)


def _latest_plan_for_edit(db: Session, expected_plan_id: int | None, *, allow_initial: bool = False) -> Plan | None:
    """Validate optimistic concurrency and that the plan matches absences.

    Row lock is effective on PostgreSQL; the expected ID protects ordinary
    stale UI requests. This local demo is not a multi-tenant collaboration app.
    """
    latest = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1).with_for_update()).first()
    if latest is None:
        if allow_initial and expected_plan_id is None:
            return None
        raise HTTPException(status_code=409, detail="Kein aktueller Plan vorhanden. Bitte aktualisieren.")
    if latest.id != expected_plan_id:
        raise HTTPException(status_code=409, detail="Der Plan wurde zwischenzeitlich geändert. Bitte aktualisieren.")
    if is_outdated(db, latest):
        raise HTTPException(status_code=409, detail="Planungsdaten wurden geändert. Bitte erst neu optimieren.")
    return latest


def _persist_manual_plan(db: Session, latest: Plan | None, pairs: set[tuple[int, int]], workers, shifts, qualification_overrides=None):
    """Append a new plan snapshot; never overwrite earlier plan history."""
    if qualification_overrides is None:
        qualification_overrides = {(r.shift_id, r.worker_id) for r in db.scalars(select(QualificationOverride).where(
            QualificationOverride.plan_id == latest.id)).all()} if latest else set()
    overrides = qualification_overrides & pairs
    violations = validate_assignments(workers, shifts, sorted(pairs), overrides)
    if violations:
        raise HTTPException(status_code=409, detail="Regelkonflikt: " + "; ".join(violations[:3]))
    version = Plan(solver_status="MANUAL", previous_plan_id=latest.id if latest else None, created_at=utcnow_naive())
    db.add(version)
    db.flush()
    for shift_id, worker_id in sorted(pairs):
        db.add(Assignment(plan_id=version.id, shift_id=shift_id, worker_id=worker_id))
        if (shift_id,worker_id) in overrides:
            db.add(QualificationOverride(plan_id=version.id,shift_id=shift_id,worker_id=worker_id))
    db.commit()
    db.refresh(version)
    return plan_data(db, version, workers, shifts)


@app.post("/api/shifts/{shift_id}/assignments")
def assign_worker(shift_id: int, payload: ManualAssignmentInput, db: Session = Depends(get_db)):
    """Manually assign a worker if ALL hard constraints remain satisfied."""
    shift = db.get(Shift, shift_id)
    worker = db.get(Worker, payload.worker_id)
    if shift is None:
        raise HTTPException(status_code=404, detail="Schicht nicht gefunden")
    if worker is None:
        raise HTTPException(status_code=404, detail="Person nicht gefunden")
    latest = _latest_plan_for_edit(db, payload.expected_plan_id, allow_initial=True)
    pairs = {(a.shift_id, a.worker_id) for a in latest.assignments} if latest else set()
    pair = (shift.id, worker.id)
    if pair in pairs:
        raise HTTPException(status_code=409, detail="Person ist bereits in dieser Schicht eingeplant.")
    if sum(sid == shift.id for sid, _ in pairs) >= shift.required:
        raise HTTPException(status_code=409, detail="Diese Schicht ist bereits vollständig besetzt.")
    raw_workers, _, shifts = active_data(db)
    workers = planning_workers(db, raw_workers)
    if worker.id not in {w.id for w in workers} or shift.id not in {s.id for s in shifts}:
        raise HTTPException(status_code=409, detail="Archivierte Personen und Schichten können nicht belegt werden.")
    overrides = {(r.shift_id,r.worker_id) for r in db.scalars(select(QualificationOverride).where(
        QualificationOverride.plan_id == latest.id)).all()} if latest else set()
    if shift.skill not in worker.skills:
        if not payload.override_qualification or payload.confirmation != "QUALIFIKATION_BEWUSST_UMGEHEN":
            raise HTTPException(status_code=409, detail="Qualifikation fehlt. Eine bewusste Ausnahme mit Bestätigung ist erforderlich.")
        overrides.add(pair)
    return _persist_manual_plan(db, latest, pairs | {pair}, workers, shifts, overrides)


@app.delete("/api/shifts/{shift_id}/assignments/{worker_id}")
def unassign_worker(shift_id: int, worker_id: int, expected_plan_id: int, db: Session = Depends(get_db)):
    """Remove exactly one assignment and keep other assignments unchanged."""
    if db.get(Shift, shift_id) is None:
        raise HTTPException(status_code=404, detail="Schicht nicht gefunden")
    if db.get(Worker, worker_id) is None:
        raise HTTPException(status_code=404, detail="Person nicht gefunden")
    latest = _latest_plan_for_edit(db, expected_plan_id)
    assert latest is not None  # removal always requires an existing plan
    pairs = {(a.shift_id, a.worker_id) for a in latest.assignments}
    pair = (shift_id, worker_id)
    if pair not in pairs:
        raise HTTPException(status_code=409, detail="Person ist in dieser Schicht nicht eingeplant.")
    if pair in sc.locks(db):
        raise HTTPException(status_code=409, detail="Zuweisung ist fixiert. Bitte zuerst die Fixierung lösen.")
    raw_workers, _, shifts = active_data(db)
    return _persist_manual_plan(db, latest, pairs - {pair}, planning_workers(db, raw_workers), shifts)


# ---------------------------------------------------------------------------
# v0.4: Local master-data administration. Never hard-delete: archived records
# retain IDs and previous assignment-history references.
# ---------------------------------------------------------------------------

class WorkerInput(SchemaModel):
    name: str = Field(min_length=2, max_length=100)
    skills: list[str] = Field(min_length=1, max_length=12)
    max_hours: float = Field(ge=0.5, le=80)

    @field_validator('name')
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError('Name muss mindestens 2 Zeichen enthalten')
        return v

    @field_validator('skills')
    @classmethod
    def clean_skills(cls, values: list[str]) -> list[str]:
        if any(not s or s != s.strip() for s in values) or len(values) != len(set(values)):
            raise ValueError('Qualifikationen müssen eindeutig und gültig sein')
        return values

    @field_validator('max_hours')
    @classmethod
    def half_hour_steps(cls, v: float) -> float:
        if v * 2 != round(v * 2):
            raise ValueError('Stundenkontingent nur in Schritten von 0,5 Stunden')
        return v


class EventInput(SchemaModel):
    name: str = Field(min_length=2, max_length=120)
    venue: str = Field(min_length=2, max_length=120)

    @field_validator('name', 'venue')
    @classmethod
    def clean_text(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError('Mindestens 2 Zeichen erforderlich')
        return v


class ShiftInput(SchemaModel):
    event_id: int = Field(gt=0)
    label: str = Field(min_length=2, max_length=100)
    skill: str = Field(min_length=1, max_length=60)
    start: datetime
    end: datetime
    required: int = Field(ge=1, le=50)

    @model_validator(mode='after')
    def valid_times(self):
        if self.start.tzinfo is not None or self.end.tzinfo is not None:
            raise ValueError('Für diese lokale Demo bitte Zeit ohne Zeitzone eingeben')
        if self.end <= self.start:
            raise ValueError('Das Schichtende muss nach dem Anfang liegen')
        if self.end - self.start > timedelta(hours=16):
            raise ValueError('Eine Schicht darf maximal 16 Stunden dauern')
        if (self.end - self.start).total_seconds() < 30 * 60:
            raise ValueError('Eine Schicht muss mindestens 30 Minuten dauern')
        if (self.start.second or self.end.second or self.start.microsecond or self.end.microsecond):
            raise ValueError('Bitte Uhrzeiten minutengenau eingeben')
        self.label = self.label.strip()
        self.skill = self.skill.strip()
        if len(self.label) < 2:
            raise ValueError('Schichtbezeichnung muss mindestens 2 Zeichen enthalten')
        return self


class SkillInput(SchemaModel):
    name: str = Field(min_length=2, max_length=60)

    @field_validator('name')
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError('Qualifikation muss mindestens 2 Zeichen enthalten')
        return v


def _require_skills(db: Session, values: list[str]):
    for name in values:
        require_skill(db, name)


def _require_event(db: Session, event_id: int):
    ensure_record(db, Event, event_id, 'Veranstaltung')
    require_active(db, 'event', event_id)


def _modify_shift(item: Shift, data: ShiftInput):
    item.event_id = data.event_id
    item.label = data.label
    item.skill = data.skill
    item.starts_at = data.start
    item.ends_at = data.end
    item.required = data.required


class DeleteWorkerInput(SchemaModel):
    confirmation_name: str
    expected_assignments: int = Field(ge=0)
    expected_plan_versions: int = Field(ge=0)
    expected_leave_requests: int | None = Field(default=None, ge=0)
    expected_scenarios: int | None = Field(default=None, ge=0)


def _worker_delete_preview(db: Session, worker: Worker) -> dict:
    assignment_count = db.scalar(select(func.count()).select_from(Assignment).where(Assignment.worker_id == worker.id)) or 0
    plan_count = db.scalar(select(func.count(distinct(Assignment.plan_id))).where(Assignment.worker_id == worker.id)) or 0
    shift_count = db.scalar(select(func.count(distinct(Assignment.shift_id))).where(Assignment.worker_id == worker.id)) or 0
    simulations_count = db.scalar(select(func.count()).select_from(SimulatedAbsence).where(SimulatedAbsence.worker_id == worker.id)) or 0
    leave_count = db.scalar(select(func.count()).select_from(LeaveRequest).where(LeaveRequest.worker_id == worker.id)) or 0
    return {"worker_id": worker.id, "name": worker.name, "assignments": assignment_count,
            "plan_versions": plan_count, "linked_shifts": shift_count,
            "simulated_absences": simulations_count, "leave_requests": leave_count,
            "scenarios": db.scalar(select(func.count()).select_from(PlanningScenario)),
            "warning": "Unwiderruflich: Person, ihre Urlaubsanträge und sämtliche Zuordnungen in ALLEN Planversionen werden gelöscht. Schichten und Veranstaltungen bleiben bestehen; historische Planinhalte ändern sich. Alle gespeicherten Szenarien werden aus Datenschutzgründen entfernt."}


@app.get('/api/manage/workers/{worker_id}/deletion-preview')
def worker_delete_preview(worker_id: int, db: Session = Depends(get_db)):
    worker = ensure_record(db, Worker, worker_id, 'Person')
    return _worker_delete_preview(db, worker)


@app.delete('/api/manage/workers/{worker_id}')
def hard_delete_worker(worker_id: int, payload: DeleteWorkerInput, db: Session = Depends(get_db)):
    """Explicit destructive action, all foreign-key links removed atomically.

    Old plan shells remain but are redacted: former assignments are erased from
    every version (including the latest). This is *not* undoable and history
    is no longer an immutable snapshot after this operation.
    """
    worker = ensure_record(db, Worker, worker_id, 'Person')
    impact = _worker_delete_preview(db, worker)
    if payload.confirmation_name != worker.name:
        raise HTTPException(status_code=422, detail='Zum Löschen bitte den exakten Personennamen eingeben.')
    if (payload.expected_assignments != impact['assignments']
            or payload.expected_plan_versions != impact['plan_versions']
            or (payload.expected_leave_requests is not None and
                payload.expected_leave_requests != impact['leave_requests'])):
        raise HTTPException(status_code=409, detail='Zuordnungen haben sich seit der Vorschau geändert. Bitte Vorschau neu laden.')
    if (payload.expected_scenarios or 0) != impact['scenarios']:
        raise HTTPException(409, 'Szenarien haben sich geändert. Bitte Löschvorschau neu laden.')
    db.execute(delete(AssignmentLock).where(AssignmentLock.worker_id == worker_id))
    # Scenario snapshots contain worker IDs; purge previews when erasing a person.
    db.execute(delete(PlanningScenario))
    db.execute(delete(Assignment).where(Assignment.worker_id == worker_id))
    db.execute(delete(SimulatedAbsence).where(SimulatedAbsence.worker_id == worker_id))
    db.execute(delete(LeaveRequest).where(LeaveRequest.worker_id == worker_id))
    db.execute(delete(QualificationOverride).where(QualificationOverride.worker_id == worker_id))
    db.execute(delete(ArchivedEntity).where(
        ArchivedEntity.kind == 'worker', ArchivedEntity.entity_id == worker_id))
    db.delete(worker)
    mark_changed(db)
    db.commit()
    return {"deleted": True, **impact}


@app.post('/api/manage/workers', status_code=201)
def create_worker(payload: WorkerInput, db: Session = Depends(get_db)):
    _require_skills(db, payload.skills)
    worker = Worker(name=payload.name, skills=list(payload.skills), unavailable_dates=[],
                    max_minutes=int(payload.max_hours * 60), updated_at=utcnow_naive())
    db.add(worker)
    mark_changed(db)
    db.commit()
    db.refresh(worker)
    return {'id': worker.id, 'name': worker.name}


@app.put('/api/manage/workers/{worker_id}')
def edit_worker(worker_id: int, payload: WorkerInput, db: Session = Depends(get_db)):
    worker = ensure_record(db, Worker, worker_id, 'Person')
    require_active(db, 'worker', worker_id)
    _require_skills(db, payload.skills)
    worker.name = payload.name
    worker.skills = list(payload.skills)
    worker.max_minutes = int(payload.max_hours * 60)
    worker.updated_at = utcnow_naive()
    mark_changed(db)
    db.commit()
    return {'id': worker.id, 'name': worker.name}


@app.post('/api/manage/events', status_code=201)
def create_event(payload: EventInput, db: Session = Depends(get_db)):
    event = Event(name=payload.name, venue=payload.venue)
    db.add(event)
    mark_changed(db)
    db.commit()
    db.refresh(event)
    return {'id': event.id, 'name': event.name}


@app.put('/api/manage/events/{event_id}')
def edit_event(event_id: int, payload: EventInput, db: Session = Depends(get_db)):
    event = ensure_record(db, Event, event_id, 'Veranstaltung')
    require_active(db, 'event', event_id)
    event.name = payload.name
    event.venue = payload.venue
    mark_changed(db)
    db.commit()
    return {'id': event.id, 'name': event.name}


@app.post('/api/manage/shifts', status_code=201)
def create_shift(payload: ShiftInput, db: Session = Depends(get_db)):
    _require_event(db, payload.event_id)
    require_skill(db, payload.skill)
    shift = Shift(event_id=payload.event_id, label=payload.label, skill=payload.skill,
                  starts_at=payload.start, ends_at=payload.end, required=payload.required)
    db.add(shift)
    mark_changed(db)
    db.commit()
    db.refresh(shift)
    return {'id': shift.id, 'label': shift.label}


@app.put('/api/manage/shifts/{shift_id}')
def edit_shift(shift_id: int, payload: ShiftInput, db: Session = Depends(get_db)):
    shift = ensure_record(db, Shift, shift_id, 'Schicht')
    require_active(db, 'shift', shift_id)
    _require_event(db, payload.event_id)
    require_skill(db, payload.skill)
    _modify_shift(shift, payload)
    mark_changed(db)
    db.commit()
    return {'id': shift.id, 'label': shift.label}


@app.post('/api/manage/skills', status_code=201)
def create_skill(payload: SkillInput, db: Session = Depends(get_db)):
    exists = db.scalar(select(Skill).where(Skill.name == payload.name))
    if exists is not None:
        raise HTTPException(status_code=409, detail='Qualifikation existiert bereits (gegebenenfalls archiviert).')
    skill = Skill(name=payload.name)
    db.add(skill)
    mark_changed(db)
    db.commit()
    db.refresh(skill)
    return {'id': skill.id, 'name': skill.name}


@app.put('/api/manage/skills/{skill_id}')
def edit_skill(skill_id: int, payload: SkillInput, db: Session = Depends(get_db)):
    """Rename skill and update legacy string references transactionally."""
    skill = ensure_record(db, Skill, skill_id, 'Qualifikation')
    require_active(db, 'skill', skill_id)
    exists = db.scalar(select(Skill).where(Skill.name == payload.name))
    if exists and exists.id != skill.id:
        raise HTTPException(status_code=409, detail='Diese Qualifikation existiert bereits.')
    previous = skill.name
    if previous != payload.name:
        skill.name = payload.name
        for worker in db.scalars(select(Worker)).all():
            if previous in (worker.skills or []):
                worker.skills = [payload.name if s == previous else s for s in worker.skills]
                worker.updated_at = utcnow_naive()
        for shift in db.scalars(select(Shift)).all():
            if shift.skill == previous:
                shift.skill = payload.name
        mark_changed(db)
        db.commit()
    return {'id': skill.id, 'name': skill.name}


@app.post('/api/manage/{kind}/{record_id}/archive')
def archive(kind: str, record_id: int, db: Session = Depends(get_db)):
    kinds = {'workers': 'worker', 'events': 'event', 'shifts': 'shift', 'skills': 'skill'}
    if kind not in kinds:
        raise HTTPException(status_code=404, detail='Unbekannter Datentyp')
    return modify_archive(db, kinds[kind], record_id, True)


@app.post('/api/manage/{kind}/{record_id}/restore')
def restore(kind: str, record_id: int, db: Session = Depends(get_db)):
    kinds = {'workers': 'worker', 'events': 'event', 'shifts': 'shift', 'skills': 'skill'}
    if kind not in kinds:
        raise HTTPException(status_code=404, detail='Unbekannter Datentyp')
    if kind == 'shift':
        shift = ensure_record(db, Shift, record_id, 'Schicht')
        _require_event(db, shift.event_id)
        require_skill(db, shift.skill)
    if kind == 'worker':
        worker = ensure_record(db, Worker, record_id, 'Person')
        _require_skills(db, worker.skills)
    if kind == 'event':
        for shift in db.scalars(select(Shift).where(Shift.event_id == record_id)).all():
            if not shift.id in archived_ids(db, 'shift'):
                require_skill(db, shift.skill)
    return modify_archive(db, kinds[kind], record_id, False)


# ---------------------------------------------------------------------------
# v0.6 Vacation/absence management (additive, no migration of legacy absences)
# ---------------------------------------------------------------------------

class LeaveInput(SchemaModel):
    worker_id: int = Field(gt=0)
    start: date
    end: date
    category: str = "vacation"
    note: str = Field(default="", max_length=240)

    @model_validator(mode='after')
    def check_dates(self):
        if self.end < self.start:
            raise ValueError('Das Enddatum liegt vor dem Beginn.')
        if (self.end-self.start).days>92:
            raise ValueError('Ein Eintrag darf maximal 93 Kalendertage umfassen.')
        if self.category not in ('vacation','special','training','sick'):
            raise ValueError('Unbekannte Abwesenheitsart.')
        self.note=self.note.strip()
        return self

class LeaveDecision(SchemaModel):
    status: str

    @field_validator('status')
    @classmethod
    def validate_status(cls, value: str) -> str:
        if value not in ('pending','approved','rejected','cancelled'):
            raise ValueError('Unbekannter Status')
        return value


@app.get('/api/leave/overview')
def vacation_overview(year: int = 2027, db: Session = Depends(get_db)):
    if not 2020 <= year <= 2100:
        raise HTTPException(status_code=422,detail='Jahr außerhalb des gültigen Bereichs.')
    workers, _, shifts=active_data(db)
    latest=db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1)).first()
    return leave_overview(db,workers,shifts,latest,year)


@app.post('/api/leave/requests', status_code=201)
def create_leave(payload: LeaveInput, db: Session = Depends(get_db)):
    worker=ensure_record(db,Worker,payload.worker_id,'Person')
    require_active(db,'worker',worker.id)
    if active_leave_overlap(db, worker.id,payload.start,payload.end):
        raise HTTPException(status_code=409, detail='Für diese Person existiert im Zeitraum bereits ein aktiver Antrag.')
    item=LeaveRequest(worker_id=worker.id,starts_on=payload.start.isoformat(),
                      ends_on=payload.end.isoformat(),category=payload.category,
                      status='pending',note=payload.note)
    db.add(item)
    db.commit()
    db.refresh(item)
    return row_data(item,{worker.id:worker.name})


@app.patch('/api/leave/requests/{leave_id}')
def decide_leave(leave_id: int, payload: LeaveDecision, db: Session = Depends(get_db)):
    item=ensure_record(db,LeaveRequest,leave_id,'Urlaubsantrag')
    if item.status in ('cancelled','rejected') and payload.status=='approved':
        raise HTTPException(status_code=409,detail='Abgelehnte oder stornierte Einträge nicht direkt genehmigen. Neuen Antrag erstellen.')
    if payload.status in ('pending','approved'):
        if active_leave_overlap(db,item.worker_id,date.fromisoformat(item.starts_on),date.fromisoformat(item.ends_on),item.id):
            raise HTTPException(status_code=409,detail='Konflikt mit einem anderen aktiven Antrag der Person.')
    previous=item.status
    if previous!=payload.status:
        item.status=payload.status
        if previous=='approved' or payload.status=='approved':
            mark_changed(db)
        db.commit()
    worker=db.get(Worker,item.worker_id)
    return row_data(item,{item.worker_id: worker.name if worker else 'Unbekannt'})


@app.post('/api/leave/demo-2027', status_code=201)
def seed_leave_example(db: Session = Depends(get_db)):
    """Explicit demo action only: never seed vacation rows during application startup."""
    workers,_,_=active_data(db)
    if len(workers)<3:
        raise HTTPException(status_code=409,detail='Mindestens drei aktive Mitarbeitende benötigt.')
    existing=db.scalars(select(LeaveRequest).where(
        LeaveRequest.starts_on <= '2027-12-31', LeaveRequest.ends_on >= '2027-01-01')).first()
    if existing:
        raise HTTPException(status_code=409,detail='Für 2027 liegen bereits Anträge vor. Beispieldaten werden nicht ergänzt.')
    examples=[('2027-01-11','2027-02-08','approved'),('2027-02-01','2027-02-12','approved'),
              ('2027-02-03','2027-02-05','pending'),('2027-04-13','2027-04-28','approved'),
              ('2027-07-02','2027-07-18','pending'),('2027-08-04','2027-08-24','approved'),
              ('2027-09-12','2027-09-27','approved'),('2027-11-09','2027-11-19','pending'),
              ('2027-12-01','2027-12-15','approved')]
    for idx,(start,end,status) in enumerate(examples):
        db.add(LeaveRequest(worker_id=workers[idx%len(workers)].id,starts_on=start,
                            ends_on=end,category='vacation',status=status,note='Fiktives Beispiel'))
    mark_changed(db)
    db.commit()
    return {'created':len(examples),'year':2027,'demo':True}


@app.put('/api/planning/locks/{shift_id}/{worker_id}')
def set_assignment_lock(shift_id: int, worker_id: int, payload: sc.LockInput, db: Session = Depends(get_db)):
    workers, shifts, latest, pairs, _, fixed, _ = sc.state(db)
    if not latest or latest.id != payload.expected_plan_id:
        raise HTTPException(409, 'Plan wurde geändert. Bitte aktualisieren.')
    pair = (shift_id, worker_id)
    row = db.get(AssignmentLock, pair)
    if payload.locked:
        if pair not in pairs:
            raise HTTPException(409, 'Nur vorhandene Zuweisungen können fixiert werden.')
        problems = validate_assignments(workers, shifts, sorted(fixed | {pair}))
        if problems:
            raise HTTPException(409, 'Fixierung nicht zulässig: ' + '; '.join(problems[:3]))
        if row is None:
            db.add(AssignmentLock(shift_id=shift_id, worker_id=worker_id))
    elif row is not None:
        db.delete(row)
    db.commit()
    return {'assignment_locks': sc.pair_rows(sc.locks(db))}


@app.get('/api/scenarios')
def list_scenarios(db: Session = Depends(get_db)):
    *_, fingerprint = sc.state(db)
    rows = db.scalars(select(PlanningScenario).order_by(PlanningScenario.id.desc())).all()
    return [sc.scenario_row(row, fingerprint) for row in rows]


@app.post('/api/scenarios', status_code=201)
def create_scenario(payload: sc.ScenarioInput, db: Session = Depends(get_db)):
    workers, shifts, latest, previous, overrides, fixed, fingerprint = sc.state(db)
    if not payload.name.strip():
        raise HTTPException(422, 'Bitte einen Szenarionamen angeben.')
    if db.scalar(select(func.count()).select_from(PlanningScenario)) >= 30:
        raise HTTPException(409, 'Maximal 30 Szenarien. Bitte zuerst ein altes Szenario löschen.')
    projected = sc.projected(workers, shifts, payload.absences)
    try:
        result = optimize(projected, shifts, previous, strategy=payload.strategy, locked_pairs=fixed)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    pairs = set(map(tuple, result['pairs']))
    sc.ensure_valid(projected, shifts, pairs, fixed)
    baseline = sc.metrics(projected, shifts, previous, overrides)
    outcome = sc.metrics(projected, shifts, pairs)
    row = PlanningScenario(name=payload.name.strip(), fingerprint=fingerprint, data={
        'base_plan_id': latest.id if latest else None, 'absences': [a.model_dump(mode='json') for a in payload.absences],
        'baseline': baseline, 'original': sc.metrics(workers, shifts, previous, overrides), 'outcome': outcome,
        'status': result['status'], 'optimization': sc.optimization_data(result),
        'assignments': sc.pair_rows(pairs), 'added': sc.pair_rows(pairs-previous), 'removed': sc.pair_rows(previous-pairs),
        'shortfalls': result['shortfalls'], 'total_minutes_by_worker': {str(k):v for k,v in result['total_minutes_by_worker'].items()},
    })
    db.add(row)
    db.commit()
    return sc.scenario_row(row, fingerprint)


@app.post('/api/scenarios/{scenario_id}/apply')
def apply_scenario(scenario_id: int, db: Session = Depends(get_db)):
    row = db.get(PlanningScenario, scenario_id)
    if row is None:
        raise HTTPException(404, 'Szenario nicht gefunden.')
    workers, shifts, latest, _, _, fixed, fingerprint = sc.state(db)
    if row.fingerprint != fingerprint:
        raise HTTPException(409, 'Szenario veraltet. Bitte neu berechnen.')
    pairs = {(a['shift_id'], a['worker_id']) for a in row.data['assignments']}
    sc.ensure_valid(workers, shifts, pairs, fixed)
    # Only assignments are adopted; hypothetical absences are not recorded as leave.
    plan = Plan(solver_status='SCENARIO', previous_plan_id=latest.id if latest else None, created_at=utcnow_naive())
    db.add(plan)
    db.flush()
    for sid,wid in sorted(pairs):
        db.add(Assignment(plan_id=plan.id, shift_id=sid, worker_id=wid))
    db.add(PlanOptimization(plan_id=plan.id, data=row.data['optimization']))
    db.commit()
    return plan_data(db, plan, workers, shifts)


@app.delete('/api/scenarios/{scenario_id}')
def delete_scenario(scenario_id: int, db: Session = Depends(get_db)):
    row = db.get(PlanningScenario, scenario_id)
    if row is None:
        raise HTTPException(404, 'Szenario nicht gefunden.')
    db.delete(row)
    db.commit()
    return {'deleted': True}
