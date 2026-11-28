"""Scenario previews use immutable projections and a conservative workspace fingerprint."""
import hashlib
import json
from collections import defaultdict
from datetime import date
from types import SimpleNamespace
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .models import AssignmentLock, Plan, QualificationOverride, PlanningRevision
from .management import active_data
from .leave import planning_workers
from .solver import occupied_dates, validate_assignments
from .conflicts import assignment_health


class ScenarioAbsence(BaseModel):
    worker_id: int = Field(gt=0)
    day: date


class ScenarioInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    strategy: Literal['stability', 'fairness'] = 'stability'
    absences: list[ScenarioAbsence] = Field(default_factory=list, max_length=30)


class LockInput(BaseModel):
    expected_plan_id: int = Field(gt=0)
    locked: bool


def locks(db):
    return {(r.shift_id, r.worker_id) for r in db.scalars(select(AssignmentLock)).all()}


def pair_rows(pairs):
    return [{'shift_id': sid, 'worker_id': wid} for sid, wid in sorted(pairs)]


def state(db):
    raw, _, shifts = active_data(db)
    workers = planning_workers(db, raw)
    latest = db.scalars(select(Plan).order_by(Plan.id.desc()).limit(1)).first()
    pairs = {(a.shift_id, a.worker_id) for a in latest.assignments} if latest else set()
    overrides = {(r.shift_id, r.worker_id) for r in db.scalars(select(QualificationOverride).where(
        QualificationOverride.plan_id == latest.id)).all()} if latest else set()
    fixed = locks(db)
    revision = db.get(PlanningRevision, 1)
    content = [latest.id if latest else None, sorted(pairs), sorted(overrides), sorted(fixed),
               revision.changed_at.isoformat() if revision else None,
               sorted((w.id, w.name, sorted(w.skills), w.max_minutes, sorted(w.unavailable_dates)) for w in workers),
               sorted((s.id, s.event_id, s.label, s.skill, s.starts_at.isoformat(), s.ends_at.isoformat(), s.required) for s in shifts)]
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()
    return workers, shifts, latest, pairs, overrides, fixed, digest


def projected(workers, shifts, absences):
    dates = defaultdict(set)
    valid_days = set().union(*(occupied_dates(s) for s in shifts))
    valid_workers = {w.id for w in workers}
    for item in absences:
        if item.worker_id not in valid_workers or item.day.isoformat() not in valid_days:
            raise HTTPException(422, 'Szenario-Ausfall muss eine aktive Person und einen Einsatztag betreffen.')
        dates[item.worker_id].add(item.day.isoformat())
    return [SimpleNamespace(**{**vars(w), 'unavailable_dates': sorted(set(w.unavailable_dates) | dates[w.id])}) for w in workers]


def metrics(workers, shifts, pairs, overrides=()):
    plan = SimpleNamespace(assignments=[SimpleNamespace(shift_id=s,worker_id=w) for s,w in pairs])
    _, _, _, effective, _, _ = assignment_health(workers, shifts, plan, overrides=overrides)
    required = sum(s.required for s in shifts)
    filled = sum(min(s.required, len(effective[s.id])) for s in shifts)
    return {'required_count': required, 'assigned_count': filled,
            'coverage_percent': round(100 * filled / required, 1) if required else 0,
            'open_positions': required - filled}


def ensure_valid(workers, shifts, pairs, fixed):
    errors = validate_assignments(workers, shifts, sorted(pairs))
    if errors or not fixed <= pairs:
        raise HTTPException(409, 'Szenario nicht übernehmbar: ' + ('; '.join(errors[:3]) or 'Fixierung fehlt.'))


def optimization_data(result):
    return {key: result[key] for key in ('strategy','proven_objectives','duration_ms','candidate_count','locked_count','objective_values')}


def scenario_row(row, fingerprint):
    return {'id': row.id, 'name': row.name, 'created_at': row.created_at.isoformat()+'Z',
            'stale': row.fingerprint != fingerprint, **row.data}
