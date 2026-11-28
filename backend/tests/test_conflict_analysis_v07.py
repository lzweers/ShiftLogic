"""v0.7 risk engine integration and pure scenario tests.

Each API test uses an in-memory SQLite DB, independent of PostgreSQL.
There are deliberately NO drop_all() calls.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, engine as configured_engine
from app.main import app, get_db
from app.seed import seed_demo
from app.models import Plan, Worker, Assignment, Shift, LeaveRequest, utcnow_naive
from app.conflicts import analyze


@pytest.fixture
def isolated_client():
    assert configured_engine.dialect.name == 'sqlite'
    isolated = create_engine('sqlite:///:memory:', poolclass=StaticPool, connect_args={'check_same_thread':False})
    Base.metadata.create_all(isolated)
    SessionTest = sessionmaker(bind=isolated, expire_on_commit=False)
    with SessionTest() as db:
        seed_demo(db)
    def override():
        with SessionTest() as db:
            yield db
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as client:
            yield client, SessionTest
    finally:
        app.dependency_overrides.pop(get_db, None)
        isolated.dispose()


def make_plan(session, pairs):
    with session() as db:
        p = Plan(solver_status='MANUAL', created_at=utcnow_naive())
        db.add(p); db.flush()
        for sid, wid in pairs:
            db.add(Assignment(plan_id=p.id, shift_id=sid, worker_id=wid))
        db.commit()
        return p.id


def test_no_plan_is_read_only_and_reports_unplanned_need(isolated_client):
    client, session = isolated_client
    data = client.get('/api/conflicts/analysis')
    assert data.status_code == 200, data.text
    payload = data.json()
    assert payload['plan_id'] is None
    assert payload['can_apply_direct'] is False
    assert payload['summary']['open_positions'] == payload['summary']['required_positions']
    assert payload['summary']['effective_coverage_percent'] == 0
    assert all(not s['actionable'] for s in payload['shifts'])
    with session() as db:
        assert db.scalar(select(func.count()).select_from(Plan)) == 0


def test_direct_suggestion_respects_rules_and_can_be_applied(isolated_client):
    client, session = isolated_client
    ws = client.get('/api/workspace').json()
    target = next(s for s in ws['shifts'] if s['skill'] == 'Technik')
    pid = make_plan(session, [])
    analysis = client.get('/api/conflicts/analysis').json()
    relevant = next(s for s in analysis['shifts'] if s['shift_id'] == target['id'])
    assert relevant['missing'] == target['required']
    assert relevant['direct_suggestions']
    suggestion = relevant['direct_suggestions'][0]
    assert suggestion['can_apply'] is True
    response = client.post(f"/api/shifts/{target['id']}/assignments", json={
        'worker_id': suggestion['worker_id'], 'expected_plan_id': pid,
    })
    assert response.status_code == 200, response.text
    afterwards = client.get('/api/conflicts/analysis').json()
    new = next(s for s in afterwards['shifts'] if s['shift_id'] == target['id'])
    assert new['assigned_count'] == 1
    assert new['missing'] == target['required'] - 1


def test_approved_leave_explains_invalid_assignment_and_does_not_mutate(isolated_client):
    client, session = isolated_client
    ws = client.get('/api/workspace').json()
    shift = next(s for s in ws['shifts'] if s['skill'] == 'Technik')
    worker = next(w for w in ws['workers'] if 'Technik' in w['skills'] and shift['start'][:10] not in w['unavailable_dates'])
    pid = make_plan(session, [(shift['id'], worker['id'])])
    req = client.post('/api/leave/requests',json={
        'worker_id':worker['id'], 'start':shift['start'][:10], 'end':shift['start'][:10],
        'category':'vacation'
    })
    assert req.status_code == 201, req.text
    pending = client.get('/api/conflicts/analysis').json()
    pending_shift = next(s for s in pending['shifts'] if s['shift_id'] == shift['id'])
    assert pending_shift['invalid_assignments'] == []
    assert pending_shift['pending_leave_notes']
    assert pending['summary']['pending_leave_warnings'] >= 1
    approved = client.patch(f"/api/leave/requests/{req.json()['id']}",json={'status':'approved'})
    assert approved.status_code == 200
    info = client.get('/api/conflicts/analysis').json()
    record = next(s for s in info['shifts'] if s['shift_id'] == shift['id'])
    assert record['invalid_assignments'][0]['worker_id'] == worker['id']
    assert 'Genehmigter Urlaub' in record['invalid_assignments'][0]['reasons'][0]
    assert record['missing'] == shift['required']
    assert record['status'] == 'critical'
    assert not info['can_apply_direct']
    assert info['plan_outdated']
    with session() as db:
        assert db.scalar(select(func.count()).select_from(Assignment)) == 1
        assert db.scalar(select(func.count()).select_from(Plan)) == 1
        assert db.get(Plan,pid) is not None


def test_shortlist_does_not_offer_unqualified_or_absent_people(isolated_client):
    client, session = isolated_client
    ws = client.get('/api/workspace').json()
    target = next(s for s in ws['shifts'] if s['skill'] == 'Technik')
    make_plan(session, [])
    analysis = client.get('/api/conflicts/analysis').json()
    listed = next(s for s in analysis['shifts'] if s['shift_id'] == target['id'])['direct_suggestions']
    ids = {c['worker_id'] for c in listed}
    for worker in ws['workers']:
        if worker['id'] in ids:
            assert 'Technik' in worker['skills']
            assert target['start'][:10] not in worker['unavailable_dates']


def test_one_swap_is_a_valid_hypothetical_change():
    # Construct a tiny deterministic situation in which a qualified worker on a
    # conflicting shift can be moved and their position filled by someone else.
    now=datetime(2027,7,2,8)
    eve=SimpleNamespace(name='Event',venue='Ort')
    wanted=SimpleNamespace(id=1,label='Technik A',skill='Technik',starts_at=now,ends_at=now+timedelta(hours=6),required=1,event=eve)
    source=SimpleNamespace(id=2,label='Technik B',skill='Technik',starts_at=now+timedelta(hours=1),ends_at=now+timedelta(hours=7),required=1,event=eve)
    # In this example both persons are qualified; if both can simply fill target,
    # direct candidates exist and the simulator may additionally find the swap.
    a=SimpleNamespace(id=10,name='Alex',skills=['Technik'],unavailable_dates=[],max_minutes=900)
    b=SimpleNamespace(id=11,name='Berta',skills=['Technik'],unavailable_dates=[],max_minutes=900)
    snap=SimpleNamespace(id=5,assignments=[SimpleNamespace(shift_id=2,worker_id=10)])
    report=analyze([a,b],[wanted,source],snap)
    record=next(s for s in report['shifts'] if s['shift_id']==1)
    assert any(x['worker_id']==10 and x['replacement_id']==11 for x in record['swap_suggestions'])
    assert all(not row['can_apply'] for row in record['swap_suggestions'])


def test_overnight_leave_is_recognized_in_risk_engine():
    now=datetime(2027,8,4,20)
    event=SimpleNamespace(name='Festival',venue='Ort')
    shift=SimpleNamespace(id=1,label='Nacht',skill='Service',starts_at=now,ends_at=now+timedelta(hours=8),required=1,event=event)
    worker=SimpleNamespace(id=1,name='Eva',skills=['Service'],max_minutes=1000,unavailable_dates=['2027-08-05'])
    snap=SimpleNamespace(id=1,assignments=[SimpleNamespace(shift_id=1,worker_id=1)])
    report=analyze([worker],[shift],snap,approved_absences={1:{'2027-08-05'}},outdated=True)
    record=report['shifts'][0]
    assert record['invalid_assignments']
    assert 'Genehmigter Urlaub' in record['invalid_assignments'][0]['reasons'][0]
    assert record['missing']==1


def test_v08_surplus_is_critical_and_cannot_inflate_coverage(isolated_client):
    client, session = isolated_client
    ws = client.get('/api/workspace').json()
    shift = next(s for s in ws['shifts'] if s['skill'] == 'Technik')
    people = [w for w in ws['workers'] if 'Technik' in w['skills']][:2]
    pid = make_plan(session, [(shift['id'], w['id']) for w in people])
    report = client.get('/api/conflicts/analysis').json()
    record = next(s for s in report['shifts'] if s['shift_id'] == shift['id'])
    plan = client.get('/api/workspace').json()['plan']
    assert record['status'] == 'critical'
    assert record['assigned_count'] == 2 and record['valid_count'] == 1
    assert record['overstaffed_count'] == 1 and record['missing'] == 0
    assert not report['can_apply_direct']
    assert report['summary']['overstaffed_positions'] == 1
    assert plan['assigned_count'] == report['summary']['effective_assigned'] == 1
    assert plan['coverage_percent'] == report['summary']['effective_coverage_percent']
    assert plan['saved_assignment_count'] == 2 and len(plan['assignments']) == 2
    with session() as db:
        assert len(db.get(Plan, pid).assignments) == 2


def test_v08_surplus_cannot_cover_gap_on_another_shift():
    now = datetime(2027, 7, 1, 8)
    event = SimpleNamespace(name='Event', venue='Ort')
    shifts = [SimpleNamespace(id=i,label=str(i),skill='Service',starts_at=now,
              ends_at=now+timedelta(hours=6),required=1,event=event) for i in (1,2)]
    workers = [SimpleNamespace(id=i,name=str(i),skills=['Service'],unavailable_dates=[],max_minutes=720) for i in (1,2,3)]
    snap = SimpleNamespace(id=1,assignments=[SimpleNamespace(shift_id=1,worker_id=i) for i in (1,2,3)])
    report = analyze(workers, shifts, snap)
    assert report['summary']['effective_coverage_percent'] == 50
    assert report['summary']['open_positions'] == 1
    assert report['summary']['overstaffed_positions'] == 2
    assert all(not c['can_apply'] for s in report['shifts'] for c in s['direct_suggestions'])


def test_v08_workspace_excludes_invalid_saved_assignment(isolated_client):
    client, session = isolated_client
    ws = client.get('/api/workspace').json()
    shift = next(s for s in ws['shifts'] if s['skill'] == 'Technik')
    worker = next(w for w in ws['workers'] if 'Technik' in w['skills'])
    make_plan(session, [(shift['id'], worker['id'])])
    response = client.patch(f"/api/workers/{worker['id']}/absence",json={'date':shift['start'][:10],'unavailable':True})
    assert response.status_code == 200
    plan = client.get('/api/workspace').json()['plan']
    report = client.get('/api/conflicts/analysis').json()
    assert plan['assigned_count'] == report['summary']['effective_assigned'] == 0
    assert plan['invalid_assignment_count'] == 1
    assert plan['saved_assignment_count'] == 1
    assert len(plan['assignments']) == 1
    assert sum(s['missing'] for s in plan['shortfalls']) == report['summary']['open_positions']


def test_matching_manual_and_conflict_engine_share_weekly_allowance(isolated_client):
    client, session = isolated_client
    with session() as db:
        worker = db.scalars(select(Worker).order_by(Worker.id)).first()
        worker.max_minutes = 360
        shifts = db.scalars(select(Shift).order_by(Shift.id)).all()[:3]
        for s, start in zip(shifts, ['2027-01-03T09:00:00','2027-01-04T09:00:00','2027-01-05T09:00:00']):
            s.starts_at = datetime.fromisoformat(start)
            s.ends_at = s.starts_at + timedelta(hours=6)
            s.skill = worker.skills[0]
        a,b,c = [s.id for s in shifts]
        wid = worker.id
        db.commit()
    pid = make_plan(session, [(a,wid)])
    matches = client.get(f'/api/shifts/{b}/candidates').json()['candidates']
    candidate = next(row for row in matches if row['worker_id']==wid)
    assert candidate['state'] == 'eligible'
    assert candidate['weekly_hours'] == [{'week_start':'2027-01-04','other_hours':0.0,'shift_hours':6.0}]
    resp = client.post(f'/api/shifts/{b}/assignments', json={'worker_id':wid,'expected_plan_id':pid})
    assert resp.status_code == 200, resp.text
    pid = resp.json()['id']
    candidate = next(row for row in client.get(f'/api/shifts/{c}/candidates').json()['candidates'] if row['worker_id']==wid)
    assert candidate['state'] == 'excluded'
    assert client.post(f'/api/shifts/{c}/assignments', json={'worker_id':wid,'expected_plan_id':pid}).status_code == 409
    data = client.get('/api/conflicts/analysis').json()
    assert data['summary']['invalid_assignments'] == 0
