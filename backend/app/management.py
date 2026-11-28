"""CRUD support without destructive schema migrations or hard-delete operations.

This is intentionally a local demo, not an authenticated multi-user system.
"""
from datetime import datetime
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from .models import ArchivedEntity, PlanningRevision, Skill, Worker, Event, Shift, utcnow_naive


def archived_ids(db: Session, kind: str) -> set[int]:
    return set(db.scalars(select(ArchivedEntity.entity_id).where(ArchivedEntity.kind == kind)).all())


def is_archived(db: Session, kind: str, entity_id: int) -> bool:
    return entity_id in archived_ids(db, kind)


def active_data(db: Session):
    """Return active planning entities in deterministic order."""
    inactive_events = archived_ids(db, 'event')
    active_events = [e for e in db.scalars(select(Event).order_by(Event.id)).all() if e.id not in inactive_events]
    active_event_ids = {e.id for e in active_events}
    active_workers = [w for w in db.scalars(select(Worker).order_by(Worker.name, Worker.id)).all()
                      if w.id not in archived_ids(db, 'worker')]
    active_shifts = [s for s in db.scalars(select(Shift).order_by(Shift.starts_at, Shift.id)).all()
                     if s.id not in archived_ids(db, 'shift') and s.event_id in active_event_ids]
    return active_workers, active_events, active_shifts


def all_management_data(db: Session):
    """Include archived records so accidental archival can be undone."""
    archived_workers = archived_ids(db, 'worker')
    archived_events = archived_ids(db, 'event')
    archived_shifts = archived_ids(db, 'shift')
    archived_skills = archived_ids(db, 'skill')
    all_workers = db.scalars(select(Worker).order_by(Worker.name, Worker.id)).all()
    all_events = db.scalars(select(Event).order_by(Event.name, Event.id)).all()
    all_shifts = db.scalars(select(Shift).order_by(Shift.starts_at, Shift.id)).all()
    all_skills = db.scalars(select(Skill).order_by(Skill.name, Skill.id)).all()
    return {
        "workers": [{"id": w.id, "name": w.name, "skills": w.skills,
                     "max_hours": w.max_minutes / 60, "unavailable_dates": w.unavailable_dates,
                     "archived": w.id in archived_workers} for w in all_workers],
        "events": [{"id": e.id, "name": e.name, "venue": e.venue,
                    "archived": e.id in archived_events} for e in all_events],
        "shifts": [{"id": s.id, "event_id": s.event_id, "label": s.label,
                    "skill": s.skill, "start": s.starts_at.isoformat(), "end": s.ends_at.isoformat(),
                    "required": s.required, "archived": s.id in archived_shifts or s.event_id in archived_events,
                    "directly_archived": s.id in archived_shifts} for s in all_shifts],
        "skills": [{"id": s.id, "name": s.name, "archived": s.id in archived_skills} for s in all_skills],
    }


def mark_changed(db: Session):
    """Call inside the same transaction as each successful master-data mutation."""
    state = db.get(PlanningRevision, 1)
    if state is None:
        db.add(PlanningRevision(id=1, changed_at=utcnow_naive()))
    else:
        state.changed_at = utcnow_naive()


def is_outdated(db: Session, plan) -> bool:
    if plan is None:
        return False
    revision = db.get(PlanningRevision, 1)
    if revision and revision.changed_at > plan.created_at:
        return True
    # Backwards compatibility for absence updates before v0.4.
    return db.scalars(select(Worker.id).where(Worker.updated_at > plan.created_at).limit(1)).first() is not None


def ensure_record(db: Session, model, record_id: int, label: str):
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f'{label} nicht gefunden')
    return record


def require_active(db: Session, kind: str, record_id: int):
    if is_archived(db, kind, record_id):
        raise HTTPException(status_code=409, detail='Dieser Datensatz ist archiviert. Bitte zuerst wiederherstellen.')


def require_skill(db: Session, name: str):
    item = db.scalar(select(Skill).where(Skill.name == name))
    if item is None or is_archived(db, 'skill', item.id):
        raise HTTPException(status_code=422, detail=f'Unbekannte oder archivierte Qualifikation: {name}')
    return item


def modify_archive(db: Session, kind: str, record_id: int, archive: bool):
    model = {'worker': Worker, 'event': Event, 'shift': Shift, 'skill': Skill}[kind]
    record = ensure_record(db, model, record_id, kind.capitalize())
    marker = db.scalar(select(ArchivedEntity).where(ArchivedEntity.kind == kind,
                                                   ArchivedEntity.entity_id == record_id))
    if archive and marker is None:
        if kind == 'skill':
            workers, _, shifts = active_data(db)
            if any(record.name in w.skills for w in workers) or any(s.skill == record.name for s in shifts):
                raise HTTPException(status_code=409, detail='Qualifikation wird noch verwendet. Erst Zuordnungen ändern.')
        db.add(ArchivedEntity(kind=kind, entity_id=record_id))
        mark_changed(db)
        db.commit()
    elif not archive and marker is not None:
        db.delete(marker)
        mark_changed(db)
        db.commit()
    return {"id": record_id, "archived": archive}


def ensure_skill_catalog(db: Session):
    """Register qualifications from pre-v0.4 records, no existing record changes."""
    names = set()
    for w in db.scalars(select(Worker)).all():
        names.update(w.skills or [])
    names.update(s.skill for s in db.scalars(select(Shift)).all())
    existing = set(db.scalars(select(Skill.name)).all())
    for name in sorted(names - existing):
        db.add(Skill(name=name))
    db.commit()
