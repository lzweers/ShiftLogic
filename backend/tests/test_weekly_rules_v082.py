from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from fastapi.testclient import TestClient
from app.solver import week_minutes, weekly_load, exceeded_weeks, eligible, validate_assignments, incompatible
from app.conflicts import assignment_health
from app.main import app, _write_lock


def shift(i, start, hours=6):
    t = datetime.fromisoformat(start)
    return NS(id=i, starts_at=t, ends_at=t+timedelta(hours=hours), skill='Service', required=1)


def worker(cap=360):
    return NS(id=1, skills=['Service'], unavailable_dates=[], max_minutes=cap)


def test_week_boundary_splits_night_shift():
    s = shift(1, '2027-01-03T22:00:00')
    assert week_minutes(s) == {'2026-12-28': 120, '2027-01-04': 240}
    assert eligible(worker(240), s)
    assert not eligible(worker(239), s)


def test_midnight_end_does_not_consume_next_week():
    assert week_minutes(shift(1, '2027-01-03T18:00:00')) == {'2026-12-28': 360}


def test_new_week_replenishes_allowance():
    a, b = shift(1, '2027-01-03T09:00:00'), shift(2, '2027-01-04T09:00:00')
    assert weekly_load([a,b]) == {'2026-12-28': 360, '2027-01-04': 360}
    assert not validate_assignments([worker()], [a,b], [(1,1),(2,1)])


def test_same_week_does_not_replenish_allowance():
    a, b = shift(1, '2027-01-04T09:00:00'), shift(2, '2027-01-05T09:00:00')
    assert exceeded_weeks(worker(), [a,b]) == {'2027-01-04'}
    assert any('Stundenlimit' in e for e in validate_assignments([worker()], [a,b], [(1,1),(2,1)]))


def test_rest_rule_applies_across_weeks():
    a, b = shift(1, '2027-01-03T18:00:00'), shift(2, '2027-01-04T08:00:00')
    assert incompatible(a,b)
    assert any('Ruhezeit' in e for e in validate_assignments([worker()], [a,b], [(1,1),(2,1)]))


def test_conflicts_only_flag_overloaded_week():
    shifts = [shift(1, '2027-01-03T09:00:00'), shift(2, '2027-01-04T09:00:00'), shift(3, '2027-01-05T09:00:00')]
    plan = NS(assignments=[NS(shift_id=s.id,worker_id=1) for s in shifts])
    problems, baseline, *_ = assignment_health([worker()], shifts, plan)
    assert set(problems) == {(2,1),(3,1)}
    assert baseline == {(1,1)}


def test_parallel_write_returns_conflict_without_mutating():
    with TestClient(app) as client:
        with _write_lock:
            result = client.post('/api/plans/optimize')
            assert result.status_code == 409
            assert client.get('/api/health').status_code == 200
        assert client.post('/api/plans/optimize?strategy=unknown').status_code == 422
