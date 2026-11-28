"""Non-destructive, idempotent sample dataset. Never deletes existing rows."""
from datetime import date, datetime, timedelta, time
from sqlalchemy import select
from sqlalchemy.orm import Session
from .models import Event, Shift, Worker


PEOPLE = [
    ("Maja Winter", ["Einlass", "Service"], 1080),
    ("Jonas Becker", ["Technik"], 1080),
    ("Lena Hartmann", ["Service"], 720),
    ("Paul Neumann", ["Einlass"], 1080),
    ("Amira Kaya", ["Technik", "Einlass"], 1080),
    ("Ben Richter", ["Service", "Einlass"], 1080),
    ("Eva Sommer", ["Service"], 720),
    ("Luis Weber", ["Technik", "Service"], 1080),
    ("Marie Hoffmann", ["Einlass"], 720),
    ("Fatima Yilmaz", ["Service", "Einlass"], 1080),
    ("Tom Fischer", ["Technik"], 720),
    ("Noor Schmitt", ["Service", "Technik"], 1080),
]


def seed_demo(db: Session) -> bool:
    # Never reset an existing database or overwrite user changes.
    # A user may have deliberately deleted the final employee. Do not reseed
    # a populated workspace merely because the workers table is now empty.
    if (db.scalar(select(Worker.id).limit(1)) is not None
            or db.scalar(select(Event.id).limit(1)) is not None):
        return False
    for name, skills, max_minutes in PEOPLE:
        db.add(Worker(name=name, skills=skills, unavailable_dates=[], max_minutes=max_minutes))
    event = Event(name="City Expo – Demo", venue="Messehalle Nord")
    db.add(event)
    db.flush()
    start_day = date.today() + timedelta(days=2)
    descriptions = [
        ("Einlass Früh", "Einlass", time(9, 0), time(15, 0), 2),
        ("Bühne / Technik", "Technik", time(11, 0), time(17, 0), 1),
        ("Service Spät", "Service", time(16, 0), time(22, 0), 2),
    ]
    for offset in range(3):
        day = start_day + timedelta(days=offset)
        for label, skill, begin, end, required in descriptions:
            db.add(Shift(event_id=event.id, label=label, skill=skill,
                         starts_at=datetime.combine(day, begin),
                         ends_at=datetime.combine(day, end), required=required))
    db.commit()
    return True
