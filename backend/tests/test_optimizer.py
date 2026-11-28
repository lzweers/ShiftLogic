import pytest
from datetime import datetime, timedelta
from types import SimpleNamespace

pytest.importorskip('ortools', reason='CP-SAT test requires OR-Tools (installed by Docker)')
from app.solver import optimize, validate_assignments


def w(i, skills=('Service',), days=(), cap=720):
    return SimpleNamespace(id=i, name=f'P{i}', skills=list(skills), unavailable_dates=list(days), max_minutes=cap)


def s(i, start, skill='Service', req=1):
    t = datetime.fromisoformat(start)
    return SimpleNamespace(id=i, starts_at=t, ends_at=t+timedelta(hours=6), skill=skill, required=req)


def test_cp_sat_covers_qualified_staff_and_keeps_previous():
    workers = [w(1), w(2), w(3, ('Technik',))]
    shifts = [s(1, '2027-06-01T09:00:00'), s(2, '2027-06-01T10:00:00', 'Technik')]
    result = optimize(workers, shifts)
    assert result['assigned_count'] == 2
    assert result['shortfalls'] == []
    assert not validate_assignments(workers, shifts, result['pairs'])
    followup = optimize(workers, shifts, result['pairs'])
    assert followup['removed_from_previous'] == 0


def test_cp_sat_leaves_gap_when_not_enough_qualified_workers():
    workers = [w(1, days=['2027-06-01']), w(2, ('Technik',))]
    shifts = [s(1, '2027-06-01T09:00:00', req=2)]
    result = optimize(workers, shifts)
    assert result['assigned_count'] == 0
    assert result['shortfalls'][0]['missing'] == 2


def test_cp_sat_prevents_rest_break_violations():
    workers = [w(1)]
    shifts = [s(1, '2027-06-01T16:00:00'), s(2, '2027-06-02T08:00:00')]
    result = optimize(workers, shifts)
    assert result['assigned_count'] == 1
    assert not validate_assignments(workers, shifts, result['pairs'])


def test_solver_resets_weekly_cap_and_respects_rest():
    workers = [w(1, cap=360)]
    shifts = [s(1, '2027-01-03T09:00:00'), s(2, '2027-01-04T09:00:00'), s(3, '2027-01-05T09:00:00')]
    result = optimize(workers, shifts)
    assert result['assigned_count'] == 2
    assert not validate_assignments(workers, shifts, result['pairs'])


def test_solver_splits_sunday_night_between_weeks():
    workers = [w(1, cap=240)]
    shifts = [s(1, '2027-01-03T22:00:00')]
    assert optimize(workers, shifts)['pairs'] == [(1,1)]


def test_lexicographic_strategies_never_trade_coverage():
    workers = [w(1, cap=720), w(2, cap=720)]
    shifts = [s(1, '2027-01-04T09:00:00'), s(2, '2027-01-05T09:00:00')]
    previous = [(1,1),(2,1)]
    stable = optimize(workers, shifts, previous, strategy='stability')
    fair = optimize(workers, shifts, previous, strategy='fairness')
    assert stable['assigned_count'] == fair['assigned_count'] == 2
    assert stable['removed_from_previous'] == 0
    assert sorted(fair['total_minutes_by_worker'].values()) == [360,360]
    assert stable['proven_objectives'] == ['coverage','stability','fairness']
    assert fair['proven_objectives'] == ['coverage','fairness','stability']


def test_fixed_pair_is_hard_constraint_even_in_fairness_mode():
    workers=[w(1),w(2)]
    shifts=[s(1,'2027-06-01T09:00:00'),s(2,'2027-06-02T09:00:00')]
    result=optimize(workers,shifts,strategy='fairness',locked_pairs={(1,2)})
    assert (1,2) in result['pairs'] and result['locked_count']==1
    assert result['assigned_count']==2 and result['duration_ms']>=0
    assert result['objective_values']['uncovered_positions']==0


def test_ineligible_fixed_pair_is_rejected_not_silently_removed():
    with pytest.raises(ValueError,match='Fixierte'):
        optimize([w(1,days=['2027-06-01'])],[s(1,'2027-06-01T09:00:00')],locked_pairs={(1,1)})


def test_mutually_incompatible_fixed_pairs_are_rejected():
    with pytest.raises(ValueError,match='Fixierte'):
        optimize([w(1)],[s(1,'2027-06-01T09:00:00'),s(2,'2027-06-01T10:00:00')],locked_pairs={(1,1),(2,1)})
