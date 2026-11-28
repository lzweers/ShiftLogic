from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Worker(Base):
    __tablename__ = "workers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    skills: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    unavailable_dates: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    max_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1080)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    venue: Mapped[str] = mapped_column(String(120), nullable=False)


class Shift(Base):
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    skill: Mapped[str] = mapped_column(String(60), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    required: Mapped[int] = mapped_column(Integer, nullable=False)
    event: Mapped[Event] = relationship()


class Plan(Base):
    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)
    solver_status: Mapped[str] = mapped_column(String(30), nullable=False)
    previous_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"), nullable=True)
    assignments: Mapped[list["Assignment"]] = relationship(cascade="all, delete-orphan", back_populates="plan")


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (UniqueConstraint("plan_id", "shift_id", "worker_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"), nullable=False)
    shift_id: Mapped[int] = mapped_column(ForeignKey("shifts.id"), nullable=False)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    plan: Mapped[Plan] = relationship(back_populates="assignments")


class Skill(Base):
    """Catalog of qualifications; existing Worker.skills stays JSON in v0.4."""
    __tablename__ = "skills"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)


class ArchivedEntity(Base):
    """Append-only archival marker to retain existing assignment foreign keys."""
    __tablename__ = "archived_entities"
    __table_args__ = (UniqueConstraint("kind", "entity_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)


class PlanningRevision(Base):
    """Last modification of planning master data; existing plans become stale."""
    __tablename__ = "planning_revision"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class SimulatedAbsence(Base):
    """Provenance for demo-only absences; manually entered dates are never tagged."""
    __tablename__ = "simulated_absences"
    __table_args__ = (UniqueConstraint("worker_id", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)


class LeaveRequest(Base):
    """Dedicated leave ledger. Only approved periods block scheduling.

    Older manual and simulated absences remain in Worker.unavailable_dates.
    Dates are inclusive, date-only and local to the demo organization.
    """
    __tablename__ = "leave_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    starts_on: Mapped[str] = mapped_column(String(10), nullable=False)
    ends_on: Mapped[str] = mapped_column(String(10), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="vacation")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    note: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)


class QualificationOverride(Base):
    """Explicitly acknowledged manual skill override for one plan snapshot."""
    __tablename__ = "qualification_overrides"
    __table_args__ = (UniqueConstraint("plan_id", "shift_id", "worker_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"), nullable=False)
    shift_id: Mapped[int] = mapped_column(ForeignKey("shifts.id"), nullable=False)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)


class AssignmentLock(Base):
    """Global planning lock; survives subsequent plan versions."""
    __tablename__ = 'assignment_locks'
    shift_id: Mapped[int] = mapped_column(ForeignKey('shifts.id'), primary_key=True)
    worker_id: Mapped[int] = mapped_column(ForeignKey('workers.id'), primary_key=True)


class PlanningScenario(Base):
    """Preview only; results are never inserted into live plan history."""
    __tablename__ = 'planning_scenarios'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class PlanOptimization(Base):
    __tablename__ = 'plan_optimization'
    plan_id: Mapped[int] = mapped_column(ForeignKey('plans.id'), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
