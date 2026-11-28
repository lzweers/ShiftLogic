"""v0.3 manual edits – separate disposable in-memory SQLite for EACH test.

Never touches production PostgreSQL; never calls drop_all or deletes source tables.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, engine as configured_engine
from app.main import app, get_db
from app.models import Assignment, Plan, Worker, Shift, utcnow_naive
from app.seed import seed_demo


@pytest.fixture
def client():
    assert configured_engine.dialect.name == "sqlite", "Tests must NEVER use PostgreSQL"
    isolated = create_engine("sqlite:///:memory:", poolclass=StaticPool,
                             connect_args={"check_same_thread": False})
    assert isolated.dialect.name == "sqlite"
    Base.metadata.create_all(bind=isolated)
    TestingSession = sessionmaker(bind=isolated, expire_on_commit=False)
    with TestingSession() as db:
        assert seed_demo(db)

    def override_db():
        with TestingSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as test_client:
            yield test_client, TestingSession
    finally:
        app.dependency_overrides.pop(get_db, None)
        isolated.dispose()


def make_plan(db_session, pairs=()):
    with db_session() as db:
        plan = Plan(solver_status="FEASIBLE", created_at=utcnow_naive())
        db.add(plan)
        db.flush()
        for sid, wid in pairs:
            db.add(Assignment(plan_id=plan.id, shift_id=sid, worker_id=wid))
        db.commit()
        return plan.id


def start(client):
    ws = client.get("/api/workspace").json()
    return ws, ws["shifts"][0]


def compatible(client, shift_id):
    response = client.get(f"/api/shifts/{shift_id}/candidates")
    assert response.status_code == 200
    return [row for row in response.json()["candidates"] if row["state"] == "eligible"]


def test_add_and_remove_create_immutable_snapshots(client):
    api, db_session = client
    ws, shift = start(api)
    worker_id = compatible(api, shift["id"])[0]["worker_id"]

    assert api.post(f"/api/shifts/{shift['id']}/assignments", json={"worker_id": worker_id, "expected_plan_id": 1}).status_code == 409
    initial = make_plan(db_session)
    add = api.post(f"/api/shifts/{shift['id']}/assignments", json={"worker_id": worker_id, "expected_plan_id": initial})
    assert add.status_code == 200, add.text
    added = add.json()
    assert added["id"] != initial
    assert added["status"] == "MANUAL"
    assert added["assigned_count"] == 1
    assert added["added_since_previous"] == 1
    assert added["removed_from_previous"] == 0
    assert {"shift_id": shift["id"], "worker_id": worker_id} in added["assignments"]

    with db_session() as db:
        old = db.get(Plan, initial)
        assert len(old.assignments) == 0
        assert db.get(Plan, added["id"]).previous_plan_id == initial

    current = api.get("/api/workspace").json()
    assert current["plan"]["id"] == added["id"]
    assert next(c for c in api.get(f"/api/shifts/{shift['id']}/candidates").json()["candidates"] if c["worker_id"] == worker_id)["state"] == "assigned"

    delete = api.delete(f"/api/shifts/{shift['id']}/assignments/{worker_id}?expected_plan_id={added['id']}")
    assert delete.status_code == 200, delete.text
    removed = delete.json()
    assert removed["assigned_count"] == 0
    assert removed["removed_from_previous"] == 1
    assert removed["added_since_previous"] == 0
    with db_session() as db:
        assert len(db.get(Plan, added["id"]).assignments) == 1
        assert len(db.get(Plan, removed["id"]).assignments) == 0
        assert db.get(Plan, removed["id"]).previous_plan_id == added["id"]


def test_rejects_duplicate_and_stale_changes(client):
    api, db_session = client
    _, shift = start(api)
    worker_id = compatible(api, shift["id"])[0]["worker_id"]
    initial = make_plan(db_session)
    route = f"/api/shifts/{shift['id']}/assignments"
    response = api.post(route, json={"worker_id": worker_id, "expected_plan_id": initial})
    assert response.status_code == 200
    newest = response.json()["id"]
    assert api.post(route, json={"worker_id": worker_id, "expected_plan_id": initial}).status_code == 409
    assert api.post(route, json={"worker_id": worker_id, "expected_plan_id": newest}).status_code == 409
    assert api.delete(f"{route}/{worker_id}?expected_plan_id={initial}").status_code == 409
    assert api.get("/api/workspace").json()["plan"]["id"] == newest


def test_rejects_unqualified_absent_and_overfilled(client):
    api, db_session = client
    _, shift = start(api)
    eligible = compatible(api, shift["id"])
    nonqualified = next(w for w in api.get("/api/workspace").json()["workers"] if shift["skill"] not in w["skills"])
    initial = make_plan(db_session)
    route = f"/api/shifts/{shift['id']}/assignments"
    bad = api.post(route, json={"worker_id": nonqualified["id"], "expected_plan_id": initial})
    assert bad.status_code == 409 and "Qualifikation fehlt" in bad.json()["detail"]
    assert api.post(route, json={"worker_id": 987654, "expected_plan_id": initial}).status_code == 404
    assert api.post("/api/shifts/987654/assignments", json={"worker_id": eligible[0]["worker_id"], "expected_plan_id": initial}).status_code == 404
    assert api.post(route, json={"worker_id": eligible[0]["worker_id"]}).status_code == 422
    worker = eligible[0]
    absence = api.patch(f"/api/workers/{worker['worker_id']}/absence", json={"date": shift["start"][:10], "unavailable": True})
    assert absence.status_code == 200
    rejected = api.post(route, json={"worker_id": worker["worker_id"], "expected_plan_id": initial})
    assert rejected.status_code == 409 and "optimieren" in rejected.json()["detail"]

    # Create a new consistent plan version as a stand-in for re-optimization.
    with db_session() as db:
        fresh = Plan(solver_status="FEASIBLE", created_at=utcnow_naive())
        db.add(fresh)
        db.commit()
        fresh_id = fresh.id
    successful = api.post(route, json={"worker_id": eligible[1]["worker_id"], "expected_plan_id": fresh_id})
    assert successful.status_code == 200
    # Fill remaining seat, then verify the next otherwise eligible person is rejected.
    latest = successful.json()["id"]
    next_person = eligible[2]["worker_id"]
    full = api.post(route, json={"worker_id": next_person, "expected_plan_id": latest})
    assert full.status_code == 200
    all_filled = full.json()["id"]
    another = eligible[3]["worker_id"]
    assert api.post(route, json={"worker_id": another, "expected_plan_id": all_filled}).status_code == 409
    assert len(api.get("/api/workspace").json()["plan"]["assignments"]) == 2


def test_rejects_worker_conflicts_and_hour_limits(client):
    api, db_session = client
    _, shift = start(api)
    first = compatible(api, shift["id"])[0]["worker_id"]
    # Make a low capacity worker unable to take this 6-hour shift.
    with db_session() as db:
        worker = db.get(Worker, first)
        worker.max_minutes = 60
        db.commit()
    initial = make_plan(db_session)
    bad = api.post(f"/api/shifts/{shift['id']}/assignments", json={"worker_id": first, "expected_plan_id": initial})
    assert bad.status_code == 409
    assert api.get("/api/workspace").json()["plan"]["id"] == initial

    # Separate fresh plan: same person already on an overlapping shift.
    with db_session() as db:
        worker = db.get(Worker, first)
        worker.max_minutes = 1080
        all_shifts = db.scalars(select(Shift).order_by(Shift.starts_at)).all()
        other = next(s for s in all_shifts if s.id != shift["id"] and s.starts_at.date() == all_shifts[0].starts_at.date())
        prev = Plan(solver_status="FEASIBLE", created_at=utcnow_naive())
        db.add(prev)
        db.flush()
        db.add(Assignment(plan_id=prev.id, shift_id=other.id, worker_id=first))
        db.commit()
        prev_id = prev.id
    rejected = api.post(f"/api/shifts/{shift['id']}/assignments", json={"worker_id": first, "expected_plan_id": prev_id})
    assert rejected.status_code == 409
    assert "Regelkonflikt" in rejected.json()["detail"]


def test_first_manual_assignment_without_solver(client, monkeypatch):
    from app import main
    def forbidden(*args, **kwargs):
        pytest.fail('Manual planning must not invoke the solver')
    monkeypatch.setattr(main, 'optimize', forbidden)
    api, db_session = client
    ws, shift = start(api)
    assert ws['plan'] is None
    workers = compatible(api, shift['id'])
    route = f"/api/shifts/{shift['id']}/assignments"
    first = api.post(route, json={'worker_id':workers[0]['worker_id'], 'expected_plan_id':None})
    assert first.status_code == 200, first.text
    plan = first.json()
    assert plan['status'] == 'MANUAL' and plan['assigned_count'] == 1
    assert plan['added_since_previous'] == 1 and plan['optimization'] is None
    with db_session() as db:
        assert db.get(Plan, plan['id']).previous_plan_id is None
        assert len(db.scalars(select(Plan)).all()) == 1
    # A second client acting on an empty view must not overwrite the new plan.
    assert api.post(route,json={'worker_id':workers[1]['worker_id'],'expected_plan_id':None}).status_code == 409
    second = api.post(route,json={'worker_id':workers[1]['worker_id'],'expected_plan_id':plan['id']})
    assert second.status_code == 200 and second.json()['assigned_count'] == 2
    removed = api.delete(f"{route}/{workers[0]['worker_id']}?expected_plan_id={second.json()['id']}")
    assert removed.status_code == 200 and removed.json()['assigned_count'] == 1
    assert api.get('/api/workspace').json()['plan_outdated'] is False


def test_invalid_first_assignment_creates_no_plan(client):
    api, db_session = client
    ws, shift = start(api)
    wid = compatible(api,shift['id'])[0]['worker_id']
    with db_session() as db:
        worker = db.get(Worker,wid)
        worker.max_minutes = 1
        db.commit()
    route = f"/api/shifts/{shift['id']}/assignments"
    assert api.post(route,json={'worker_id':wid,'expected_plan_id':None}).status_code == 409
    assert api.get('/api/workspace').json()['plan'] is None
    with db_session() as db:
        assert db.scalars(select(Plan)).all() == []


def test_first_assignment_preserves_explicit_qualification_exception(client):
    api, _ = client
    ws, shift = start(api)
    wid = next(w['id'] for w in ws['workers'] if shift['skill'] not in w['skills'])
    route = f"/api/shifts/{shift['id']}/assignments"
    payload = {'worker_id':wid,'expected_plan_id':None}
    assert api.post(route,json=payload).status_code == 409
    assert api.get('/api/workspace').json()['plan'] is None
    response = api.post(route,json={**payload,'override_qualification':True,'confirmation':'QUALIFIKATION_BEWUSST_UMGEHEN'})
    assert response.status_code == 200, response.text
    assert response.json()['qualification_overrides'] == [{'shift_id':shift['id'],'worker_id':wid}]
