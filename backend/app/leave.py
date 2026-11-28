"""Leave accounting and analysis. Purely additive schema, no destructive migrations.

Year/Month views use calendar days, not promised leave allowance. This demo has
no organizational team model, so overlaps mean concurrent staff absences, not
a legally or operationally proven conflict. Coverage flags are conservative.
"""
from collections import defaultdict
from datetime import date, timedelta
from types import SimpleNamespace
from sqlalchemy import select
from .models import LeaveRequest
from .solver import occupied_dates

ACTIVE = {"pending", "approved"}


def all_days(start: date, end: date):
    day = start
    while day <= end:
        yield day.isoformat()
        day += timedelta(days=1)


def approved_days_by_worker(db, workers):
    ids = {w.id for w in workers}
    result = defaultdict(set)
    if not ids:
        return result
    rows = db.scalars(select(LeaveRequest).where(LeaveRequest.status == "approved")).all()
    for item in rows:
        if item.worker_id in ids:
            result[item.worker_id].update(all_days(date.fromisoformat(item.starts_on), date.fromisoformat(item.ends_on)))
    return result


def planning_workers(db, workers):
    """Immutable planning projection: don't mutate tracked Worker.unavailable_dates."""
    approved = approved_days_by_worker(db, workers)
    return [SimpleNamespace(id=w.id, name=w.name, skills=list(w.skills or []),
                            unavailable_dates=sorted(set(w.unavailable_dates or []) | approved[w.id]),
                            max_minutes=w.max_minutes, updated_at=w.updated_at)
            for w in workers]


def active_leave_overlap(db, worker_id: int, start: date, end: date, ignore_id=None):
    """Detect two concurrent requests for the same employee; preserve audit history."""
    for item in db.scalars(select(LeaveRequest).where(
            LeaveRequest.worker_id == worker_id,
            LeaveRequest.status.in_(list(ACTIVE)))).all():
        if item.id != ignore_id and item.starts_on <= end.isoformat() and item.ends_on >= start.isoformat():
            return item
    return None


def row_data(row, worker_names):
    return {"id":row.id,"worker_id":row.worker_id,
            "worker_name":worker_names.get(row.worker_id,"Unbekannt"),
            "start":row.starts_on,"end":row.ends_on,"category":row.category,
            "status":row.status,"note":row.note,
            "days":(date.fromisoformat(row.ends_on)-date.fromisoformat(row.starts_on)).days+1}


def overview(db, workers, shifts, plan, year: int):
    names = {w.id:w.name for w in workers}
    begin, end = date(year,1,1), date(year,12,31)
    items = db.scalars(select(LeaveRequest).where(
        LeaveRequest.starts_on <= end.isoformat(), LeaveRequest.ends_on >= begin.isoformat()
    ).order_by(LeaveRequest.starts_on,LeaveRequest.worker_id)).all()
    items = [row for row in items if row.worker_id in names]
    entries = [row_data(x,names) for x in items]
    # Overlap episodes for approved and pending: display as simultaneous requests,
    # not definite staffing conflicts. Never include rejected/cancelled applications.
    by_day = defaultdict(set)
    approved_by_day = defaultdict(set)
    for item in items:
        if item.status not in ACTIVE: continue
        a,b=max(date.fromisoformat(item.starts_on),begin),min(date.fromisoformat(item.ends_on),end)
        for day in all_days(a,b):
            by_day[day].add(item.worker_id)
            if item.status=="approved": approved_by_day[day].add(item.worker_id)
    overlap_days = sorted(d for d,people in by_day.items() if len(people)>1)
    episodes=[]
    for day in overlap_days:
        people=tuple(sorted(by_day[day]))
        if episodes and episodes[-1]['end']==(date.fromisoformat(day)-timedelta(days=1)).isoformat() and episodes[-1]['worker_ids']==list(people):
            episodes[-1]['end']=day
        else:
            episodes.append({'start':day,'end':day,'worker_ids':list(people),
                             'names':[names[id] for id in people]})
    # Concrete impact: assignments in the *latest saved plan* whose workers
    # have approved leave on any occupied calendar date. No projected %.
    affected=[]
    if plan is not None:
        active_shift_by_id={s.id:s for s in shifts}
        for pair in plan.assignments:
            shift=active_shift_by_id.get(pair.shift_id)
            if shift and pair.worker_id in names:
                blocked = sorted(day for day in occupied_dates(shift)
                                 if day.startswith(f"{year}-") and pair.worker_id in approved_by_day[day])
                if blocked:
                    affected.append({'shift_id':shift.id,'worker_id':pair.worker_id,
                                     'day':blocked[0], 'affected_days':blocked,
                                     'shift':shift.label,'worker_name':names[pair.worker_id]})
    monthly=[]
    for m in range(1,13):
        days=[day for day in by_day if day.startswith(f'{year}-{m:02d}')]
        approved=[day for day in approved_by_day if day.startswith(f'{year}-{m:02d}')]
        monthly.append({'month':m,'max_simultaneous':max((len(by_day[x]) for x in days),default=0),
                        'approved_calendar_person_days':sum(len(approved_by_day[d]) for d in approved)})
    return {'year':year,'requests':entries,'overlaps':episodes,'monthly':monthly,
            'affected_assignments':affected,'worker_count':len(workers)}
