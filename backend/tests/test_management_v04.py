"""v0.4 master-data integration tests – ALWAYS disposable in-memory SQLite.

The previous DataBridge incident is why these tests never call drop_all,
never connect to PostgreSQL and never mutate the developer's real demo data.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, engine as configured_engine
from app.main import app, get_db
from app.models import Worker, Event, Shift, Plan, Assignment, ArchivedEntity, Skill, utcnow_naive
from app.seed import seed_demo
from app.management import ensure_skill_catalog


@pytest.fixture
def client():
    assert configured_engine.dialect.name == 'sqlite'
    isolated = create_engine('sqlite:///:memory:', poolclass=StaticPool,
                             connect_args={'check_same_thread': False})
    assert isolated.dialect.name == 'sqlite'
    Base.metadata.create_all(bind=isolated)
    Session = sessionmaker(bind=isolated, expire_on_commit=False)
    with Session() as db:
        seed_demo(db)
        ensure_skill_catalog(db)

    def override_db():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as http:
            yield http, Session
    finally:
        app.dependency_overrides.pop(get_db, None)
        isolated.dispose()


def post(http, url, data):
    return http.post(url, json=data)


def test_create_events_shifts_workers_and_qualifications(client):
    http, Session = client
    new_skill = post(http, '/api/manage/skills', {'name': 'Lichttechnik'})
    assert new_skill.status_code == 201
    skill = new_skill.json()['id']
    event = post(http, '/api/manage/events', {'name': 'Open Air Festival', 'venue': 'Park West'})
    assert event.status_code == 201
    event_id = event.json()['id']
    worker = post(http, '/api/manage/workers', {'name': 'Nora Keller', 'max_hours': 12.5,
                                                'skills': ['Lichttechnik', 'Technik']})
    assert worker.status_code == 201
    wid = worker.json()['id']
    shift = post(http, '/api/manage/shifts', {'event_id': event_id, 'label': 'Lichtpult',
        'skill': 'Lichttechnik', 'start': '2027-07-14T17:00', 'end': '2027-07-14T23:00', 'required': 2})
    assert shift.status_code == 201, shift.text
    sid = shift.json()['id']
    data = http.get('/api/workspace').json()
    assert len(data['workers']) == 13
    assert len(data['shifts']) == 10
    assert any(row['id']==wid and row['max_hours']==12.5 for row in data['workers'])
    assert any(row['id']==sid and row['skill']=='Lichttechnik' for row in data['shifts'])
    assert any(row['id']==skill and row['name']=='Lichttechnik' for row in data['manage']['skills'])
    matches = http.get(f'/api/shifts/{sid}/candidates').json()['candidates']
    assert any(row['worker_id']==wid and row['state']=='eligible' for row in matches)
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(Worker)) == 13
        assert db.scalar(select(func.count()).select_from(Shift)) == 10


def test_edit_records_and_rename_skill_updates_references(client):
    http, Session = client
    data = http.get('/api/workspace').json()
    worker = data['workers'][0]
    s = data['shifts'][0]
    assert http.put(f"/api/manage/workers/{worker['id']}", json={
        'name':'Neue Fachkraft', 'max_hours':19.5, 'skills':['Technik']}).status_code==200
    e = data['events'][0]
    assert http.put(f"/api/manage/events/{e['id']}",json={
        'name':'Sommermesse', 'venue':'Halle 2'}).status_code==200
    assert http.put(f"/api/manage/shifts/{s['id']}",json={
        'event_id':e['id'], 'label':'Aufbau Technik', 'skill':'Technik',
        'start':'2027-07-14T10:00','end':'2027-07-14T16:00','required':4}).status_code==200
    skill = next(k for k in data['manage']['skills'] if k['name']=='Technik')
    result=http.put(f"/api/manage/skills/{skill['id']}",json={'name':'Eventtechnik'})
    assert result.status_code==200, result.text
    current=http.get('/api/workspace').json()
    assert next(w for w in current['workers'] if w['id']==worker['id'])['skills']==['Eventtechnik']
    assert next(s2 for s2 in current['shifts'] if s2['id']==s['id'])['skill']=='Eventtechnik'
    assert next(e2 for e2 in current['events'] if e2['id']==e['id'])['venue']=='Halle 2'
    with Session() as db:
        assert db.get(Skill,skill['id']).name=='Eventtechnik'


def test_archive_restore_and_history_integrity(client):
    http, Session = client
    ws = http.get('/api/workspace').json()
    wid = ws['workers'][0]['id']
    sid = ws['shifts'][0]['id']
    with Session() as db:
        plan=Plan(solver_status='FEASIBLE',created_at=utcnow_naive())
        db.add(plan)
        db.flush()
        db.add(Assignment(plan_id=plan.id,shift_id=sid,worker_id=wid))
        db.commit()
        plan_id=plan.id
    archived=http.post(f'/api/manage/workers/{wid}/archive')
    assert archived.status_code==200, archived.text
    ws=http.get('/api/workspace').json()
    assert ws['plan_outdated'] is True
    assert wid not in [w['id'] for w in ws['workers']]
    assert ws['plan']['assigned_count']==0  # inactive worker excluded from current coverage
    assert next(w for w in ws['manage']['workers'] if w['id']==wid)['archived'] is True
    assert http.post(f'/api/shifts/{sid}/assignments',json={'worker_id':wid,'expected_plan_id':plan_id}).status_code==409
    with Session() as db:
        assert db.get(Worker,wid) is not None
        assert any(a.worker_id==wid for a in db.get(Plan,plan_id).assignments)
    restored=http.post(f'/api/manage/workers/{wid}/restore')
    assert restored.status_code==200
    assert wid in [w['id'] for w in http.get('/api/workspace').json()['workers']]


def test_archive_event_cascades_visibility_only_not_deletion(client):
    http, Session = client
    current=http.get('/api/workspace').json()
    event_id=current['events'][0]['id']
    shift_ids={s['id'] for s in current['shifts']}
    assert http.post(f'/api/manage/events/{event_id}/archive').status_code==200
    ws=http.get('/api/workspace').json()
    assert ws['shifts']==[]
    assert ws['events']==[]
    with Session() as db:
        assert {s.id for s in db.scalars(select(Shift)).all()} == shift_ids
        assert db.scalar(select(func.count()).select_from(ArchivedEntity))==1
    assert http.post(f'/api/manage/events/{event_id}/restore').status_code==200
    assert {s['id'] for s in http.get('/api/workspace').json()['shifts']} == shift_ids


def test_invalid_payloads_rejected_without_changes(client):
    http, _=client
    before=http.get('/api/workspace').json()
    event_id=before['events'][0]['id']
    invalids=[
        post(http,'/api/manage/workers',{'name':'J','skills':['Technik'],'max_hours':10}),
        post(http,'/api/manage/workers',{'name':'Ulla Demo','skills':['NichtVorhanden'],'max_hours':10}),
        post(http,'/api/manage/workers',{'name':'Ulla Demo','skills':['Technik'],'max_hours':10.3}),
        post(http,'/api/manage/shifts',{'event_id':event_id,'label':'Test','skill':'Technik',
            'start':'2027-01-01T19:00','end':'2027-01-01T15:00','required':2}),
        post(http,'/api/manage/shifts',{'event_id':event_id,'label':'Test','skill':'Technik',
            'start':'2027-01-01T09:00','end':'2027-01-02T09:00','required':2}),
        post(http,'/api/manage/shifts',{'event_id':999999,'label':'Test','skill':'Technik',
            'start':'2027-01-01T09:00','end':'2027-01-01T12:00','required':2}),
    ]
    assert [r.status_code for r in invalids]==[422]*5+[404]
    assert len(http.get('/api/workspace').json()['workers'])==len(before['workers'])
    assert len(http.get('/api/workspace').json()['shifts'])==len(before['shifts'])


def test_skills_cannot_archive_while_still_used(client):
    http, _=client
    skill=next(k for k in http.get('/api/workspace').json()['manage']['skills'] if k['name']=='Service')
    response=http.post(f"/api/manage/skills/{skill['id']}/archive")
    assert response.status_code==409
    assert 'verwendet' in response.json()['detail']


def test_new_metadata_marks_existing_plan_outdated(client):
    http, Session=client
    with Session() as db:
        plan=Plan(solver_status='FEASIBLE',created_at=utcnow_naive())
        db.add(plan)
        db.commit()
    assert http.get('/api/workspace').json()['plan_outdated'] is False
    assert post(http,'/api/manage/events',{'name':'Extra Event','venue':'Westhalle'}).status_code==201
    assert http.get('/api/workspace').json()['plan_outdated'] is True


def test_upgrade_adds_missing_tables_without_changing_old_rows():
    """Simulate existing v0.3 SQLite schema, then apply only create_all()."""
    from sqlalchemy import inspect
    isolated = create_engine('sqlite:///:memory:', poolclass=StaticPool,
                             connect_args={'check_same_thread': False})
    assert isolated.dialect.name == 'sqlite'
    legacy = [Worker.__table__, Event.__table__, Shift.__table__, Plan.__table__, Assignment.__table__]
    Base.metadata.create_all(bind=isolated, tables=legacy)
    Session = sessionmaker(bind=isolated, expire_on_commit=False)
    with Session() as db:
        seed_demo(db)
        plan = Plan(solver_status='FEASIBLE', created_at=utcnow_naive())
        db.add(plan)
        db.commit()
        assert db.scalar(select(func.count()).select_from(Worker)) == 12
    assert 'skills' not in inspect(isolated).get_table_names()
    Base.metadata.create_all(bind=isolated)
    with Session() as db:
        ensure_skill_catalog(db)
        assert db.scalar(select(func.count()).select_from(Worker)) == 12
        assert db.scalar(select(func.count()).select_from(Shift)) == 9
        assert db.scalar(select(func.count()).select_from(Plan)) == 1
        assert set(db.scalars(select(Skill.name)).all()) == {'Einlass', 'Technik', 'Service'}
    assert {'skills', 'archived_entities', 'planning_revision'} <= set(inspect(isolated).get_table_names())
    isolated.dispose()


def test_reoptimizer_receives_only_active_entities_after_archiving(client, monkeypatch):
    from app import main
    http, Session = client
    ws = http.get('/api/workspace').json()
    archived_worker = ws['workers'][0]['id']
    archived_shift = ws['shifts'][0]['id']
    assert http.post(f'/api/manage/workers/{archived_worker}/archive').status_code == 200
    assert http.post(f'/api/manage/shifts/{archived_shift}/archive').status_code == 200
    observed = {}
    def optimizer_stub(workers, shifts, prev, strategy="stability", locked_pairs=frozenset()):
        observed['workers'] = {w.id for w in workers}
        observed['shifts'] = {s.id for s in shifts}
        return {'status': 'FEASIBLE', 'strategy': strategy, 'proven_objectives': [], 'duration_ms': 0, 'candidate_count': 0, 'locked_count': len(locked_pairs), 'objective_values': {}, 'pairs': []}
    monkeypatch.setattr(main, 'optimize', optimizer_stub)
    result = http.post('/api/plans/optimize')
    assert result.status_code == 200, result.text
    assert archived_worker not in observed['workers']
    assert archived_shift not in observed['shifts']
    assert result.json()['required_count'] == sum(s['required'] for s in http.get('/api/workspace').json()['shifts'])
    assert http.get('/api/workspace').json()['plan_outdated'] is False
