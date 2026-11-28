from datetime import datetime, timedelta
from types import SimpleNamespace
from app.solver import eligible, incompatible, shortage_explanation, validate_assignments


def worker(id=1, skills=None, absences=None, cap=1080):
    return SimpleNamespace(id=id, name=f"Person {id}", skills=skills or ["Service"],
                           unavailable_dates=absences or [], max_minutes=cap)


def shift(id=1, start="2027-03-10T09:00:00", hours=6, skill="Service", required=1):
    starts = datetime.fromisoformat(start)
    return SimpleNamespace(id=id, starts_at=starts, ends_at=starts + timedelta(hours=hours),
                           skill=skill, required=required)


def test_skill_and_absence_are_hard():
    s = shift()
    assert eligible(worker(), s)
    assert not eligible(worker(skills=["Technik"]), s)
    assert not eligible(worker(absences=["2027-03-10"]), s)


def test_shift_cannot_exceed_worker_limit():
    assert not eligible(worker(cap=300), shift(hours=6))


def test_overlap_and_exact_11_hour_rest():
    s1 = shift(start="2027-03-10T16:00:00", hours=6)
    bad = shift(id=2, start="2027-03-11T08:00:00", hours=6)
    ok = shift(id=3, start="2027-03-11T09:00:00", hours=6)
    assert incompatible(s1, bad)  # 10h rest
    assert not incompatible(s1, ok)  # exactly 11h rest


def test_validator_catches_skill_absence_hours_and_overlap():
    s1 = shift(id=1, start="2027-03-10T09:00:00")
    s2 = shift(id=2, start="2027-03-10T11:00:00")
    errors = validate_assignments([worker(cap=360)], [s1, s2], [(1,1), (2,1)])
    assert any("Stundenlimit" in e for e in errors)
    assert any("Ruhezeit" in e for e in errors)
    assert validate_assignments([worker()], [s1], [(1,1)]) == []


def test_shortfall_reason_does_not_claim_more_than_precheck():
    s = shift(required=2)
    assert "Keine Person" in shortage_explanation(s, [worker(skills=["Technik"])])
    assert "Nur 1" in shortage_explanation(s, [worker()])
