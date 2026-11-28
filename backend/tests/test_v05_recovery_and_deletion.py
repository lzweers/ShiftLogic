"""v0.5 regression tests. Only transient, in-memory SQLite – never PostgreSQL."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, engine as configured_engine
from app.main import app, get_db
from app.management import ensure_skill_catalog
from app.models import Worker, Event, Plan, Assignment, SimulatedAbsence, ArchivedEntity, utcnow_naive
from app.seed import seed_demo


@pytest.fixture
def client():
    assert configured_engine.dialect.name == 'sqlite', 'Refusing non-SQLite test connection'
    engine = create_engine('sqlite:///:memory:', poolclass=StaticPool, connect_args={'check_same_thread': False})
    assert engine.dialect.name == 'sqlite'
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as db:
        seed_demo(db)
        ensure_skill_catalog(db)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as http:
            yield http, Session
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_simulation_can_be_reverted_individually_and_in_bulk(client):
    http, Session = client
    workers = http.get('/api/workspace').json()['workers']
    first, second = workers[:2]
    d = '2027-07-23'
    # Different employee-date pairs are independent.
    for worker in (first, second):
        r=http.post('/api/simulations/absences',json={'worker_id':worker['id'],'date':d})
        assert r.status_code==201, r.text
    ws=http.get('/api/workspace').json()
    assert len(ws['simulated_absences'])==2
    assert ws['workers'][0]['unavailable_dates']==[d]
    assert http.delete(f"/api/simulations/absences/{first['id']}?day={d}").json()=={'restored':1}
    assert len(http.get('/api/workspace').json()['simulated_absences'])==1
    assert http.delete('/api/simulations/absences').json()=={'restored':1}
    assert http.delete('/api/simulations/absences').json()=={'restored':0}
    ws=http.get('/api/workspace').json()
    assert ws['simulated_absences']==[]
    assert all(d not in w['unavailable_dates'] for w in ws['workers'])


def test_simulated_reset_does_not_erase_manual_leave(client):
    http, _ = client
    workers = http.get('/api/workspace').json()['workers']
    first, second = workers[:2]
    d='2027-07-23'
    r=http.patch(f"/api/workers/{first['id']}/absence",json={'date':d,'unavailable':True})
    assert r.status_code==200
    assert http.post('/api/simulations/absences',json={'worker_id':first['id'],'date':d}).status_code==409
    assert http.post('/api/simulations/absences',json={'worker_id':second['id'],'date':d}).status_code==201
    assert http.delete('/api/simulations/absences').json()=={'restored':1}
    ws=http.get('/api/workspace').json()
    assert d in next(w for w in ws['workers'] if w['id']==first['id'])['unavailable_dates']
    assert d not in next(w for w in ws['workers'] if w['id']==second['id'])['unavailable_dates']


def test_manual_change_removes_simulation_marker_and_does_not_get_bulk_reset(client):
    http, _ = client
    wid=http.get('/api/workspace').json()['workers'][0]['id']
    d='2027-07-23'
    assert http.post('/api/simulations/absences',json={'worker_id':wid,'date':d}).status_code==201
    assert http.patch(f'/api/workers/{wid}/absence',json={'date':d,'unavailable':True}).status_code==200
    assert http.get('/api/workspace').json()['simulated_absences']==[]
    assert http.delete('/api/simulations/absences').json()=={'restored':0}
    assert d in http.get('/api/workspace').json()['workers'][0]['unavailable_dates']
    assert http.patch(f'/api/workers/{wid}/absence',json={'date':d,'unavailable':False}).status_code==200
    assert d not in http.get('/api/workspace').json()['workers'][0]['unavailable_dates']


def test_legacy_absences_reset_requires_exact_confirmation(client):
    http, _ = client
    wid=http.get('/api/workspace').json()['workers'][0]['id']
    d='2027-07-23'
    assert http.patch(f'/api/workers/{wid}/absence',json={'date':d,'unavailable':True}).status_code==200
    assert http.post('/api/absences/clear-all',json={'confirmation':'no'}).status_code==422
    assert d in http.get('/api/workspace').json()['workers'][0]['unavailable_dates']
    result=http.post('/api/absences/clear-all',json={'confirmation':'ALLE_ABWESENHEITEN_ZURUECKSETZEN'})
    assert result.status_code==200
    assert result.json()['removed_dates']==1
    assert d not in http.get('/api/workspace').json()['workers'][0]['unavailable_dates']


def test_delete_preview_and_hard_delete_removes_all_links_without_deleting_shifts(client):
    http, Session = client
    data=http.get('/api/workspace').json()
    wid=data['workers'][0]['id']
    name=data['workers'][0]['name']
    sid=data['shifts'][0]['id']
    sid2=data['shifts'][1]['id']
    with Session() as db:
        p1=Plan(solver_status='FEASIBLE',created_at=utcnow_naive())
        db.add(p1)
        db.flush()
        db.add(Assignment(plan_id=p1.id,shift_id=sid,worker_id=wid))
        db.commit()
        p2=Plan(solver_status='MANUAL',created_at=utcnow_naive(),previous_plan_id=p1.id)
        db.add(p2)
        db.flush()
        db.add_all([Assignment(plan_id=p2.id,shift_id=sid,worker_id=wid),
                    Assignment(plan_id=p2.id,shift_id=sid2,worker_id=wid)])
        db.commit()
    assert http.post(f'/api/manage/workers/{wid}/archive').status_code==200
    assert http.post('/api/simulations/absences',json={'worker_id':wid,'date':'2027-07-23'}).status_code==409  # archived
    preview=http.get(f'/api/manage/workers/{wid}/deletion-preview')
    assert preview.status_code==200, preview.text
    impact=preview.json()
    assert impact['assignments']==3
    assert impact['plan_versions']==2
    assert impact['linked_shifts']==2
    assert http.request('DELETE',f'/api/manage/workers/{wid}',json={'confirmation_name':name,
        'expected_assignments':2,'expected_plan_versions':2}).status_code==409
    assert http.request('DELETE',f'/api/manage/workers/{wid}',json={'confirmation_name':'Falsch',
        'expected_assignments':3,'expected_plan_versions':2}).status_code==422
    assert http.get(f'/api/manage/workers/{wid}/deletion-preview').status_code==200
    result=http.request('DELETE',f'/api/manage/workers/{wid}',json={'confirmation_name':name,
        'expected_assignments':3,'expected_plan_versions':2})
    assert result.status_code==200, result.text
    with Session() as db:
        assert db.get(Worker,wid) is None
        assert db.scalar(select(func.count()).select_from(Assignment).where(Assignment.worker_id==wid))==0
        assert db.scalar(select(func.count()).select_from(ArchivedEntity).where(ArchivedEntity.kind=='worker', ArchivedEntity.entity_id==wid))==0
        assert db.scalar(select(func.count()).select_from(Plan))==2
        assert db.scalar(select(func.count()).select_from(Event))==1
    ws=http.get('/api/workspace').json()
    assert ws['plan_outdated'] is True
    assert len(ws['shifts'])==len(data['shifts'])
    assert all(w['id']!=wid for w in ws['manage']['workers'])
    assert http.get(f'/api/manage/workers/{wid}/deletion-preview').status_code==404
    assert http.request('DELETE',f'/api/manage/workers/{wid}',json={'confirmation_name':name,
        'expected_assignments':0,'expected_plan_versions':0}).status_code==404


def test_delete_without_assignments_and_no_reseed_if_all_workers_deleted(client):
    http, Session = client
    for worker in http.get('/api/workspace').json()['workers']:
        preview=http.get(f"/api/manage/workers/{worker['id']}/deletion-preview").json()
        resp=http.request('DELETE',f"/api/manage/workers/{worker['id']}",json={
            'confirmation_name':worker['name'],
            'expected_assignments':preview['assignments'],
            'expected_plan_versions':preview['plan_versions']})
        assert resp.status_code==200, resp.text
    assert http.get('/api/workspace').json()['workers']==[]
    with Session() as db:
        assert seed_demo(db) is False
        assert db.scalar(select(func.count()).select_from(Worker))==0


def test_new_simulation_table_safe_upgrade():
    # Uses an in-memory database: no drop_all, and no user's DB is touched.
    from sqlalchemy import inspect
    isolated=create_engine('sqlite:///:memory:', poolclass=StaticPool,connect_args={'check_same_thread':False})
    assert isolated.dialect.name=='sqlite'
    legacy=[table for table in Base.metadata.tables.values() if table.name != 'simulated_absences']
    Base.metadata.create_all(bind=isolated,tables=legacy)
    S=sessionmaker(bind=isolated, expire_on_commit=False)
    with S() as db:
        seed_demo(db)
        count=db.scalar(select(func.count()).select_from(Worker))
    assert 'simulated_absences' not in inspect(isolated).get_table_names()
    Base.metadata.create_all(bind=isolated)
    with S() as db:
        assert db.scalar(select(func.count()).select_from(Worker))==count
    assert 'simulated_absences' in inspect(isolated).get_table_names()
    isolated.dispose()


def test_delete_cleans_up_simulated_absences_and_keeps_other_worker_absent(client):
    http, Session = client
    workers=http.get('/api/workspace').json()['workers']
    wid=workers[0]['id']; other=workers[1]['id']; day='2027-07-23'
    for candidate in (wid,other):
        assert http.post('/api/simulations/absences',json={'worker_id':candidate,'date':day}).status_code==201
    preview=http.get(f'/api/manage/workers/{wid}/deletion-preview').json()
    assert preview['simulated_absences']==1
    result=http.request('DELETE',f'/api/manage/workers/{wid}',json={
        'confirmation_name':preview['name'],
        'expected_assignments':preview['assignments'],
        'expected_plan_versions':preview['plan_versions']})
    assert result.status_code==200
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(SimulatedAbsence).where(SimulatedAbsence.worker_id==wid))==0
    ws=http.get('/api/workspace').json()
    assert ws['simulated_absences']==[{'worker_id':other,'date':day,'name':workers[1]['name']}]
    assert http.delete('/api/simulations/absences').json()=={'restored':1}


def test_reset_marks_existing_plan_outdated_until_reoptimized(client):
    http, Session=client
    with Session() as db:
        db.add(Plan(solver_status='FEASIBLE',created_at=utcnow_naive()))
        db.commit()
    assert http.get('/api/workspace').json()['plan_outdated'] is False
    wid=http.get('/api/workspace').json()['workers'][0]['id']
    d='2027-07-23'
    assert http.post('/api/simulations/absences',json={'worker_id':wid,'date':d}).status_code==201
    assert http.delete('/api/simulations/absences').json()=={'restored':1}
    workspace=http.get('/api/workspace').json()
    assert workspace['plan_outdated'] is True
    assert len(workspace['plan_history'])==1
    assert workspace['plan_history'][0]['status']=='FEASIBLE'
