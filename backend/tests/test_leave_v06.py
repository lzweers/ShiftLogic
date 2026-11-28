"""v0.6 leave workflow tests: disposable in-memory SQLite only, no DROP/RESET."""
from datetime import date
from sqlalchemy import select, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient
from app.database import Base, engine as configured_engine
from app.main import app, get_db
from app.models import Worker, Plan, Assignment, LeaveRequest, QualificationOverride, Shift, utcnow_naive
from app.seed import seed_demo
from app.management import ensure_skill_catalog
from app.leave import planning_workers
from app.solver import eligible
import pytest

@pytest.fixture
def isolated():
    assert configured_engine.dialect.name == 'sqlite'
    temp_engine=create_engine('sqlite:///:memory:',poolclass=StaticPool,connect_args={'check_same_thread':False})
    assert temp_engine.dialect.name=='sqlite'
    Base.metadata.create_all(bind=temp_engine)
    with Session(temp_engine) as db:
        seed_demo(db)
        ensure_skill_catalog(db)
    def override():
        with Session(temp_engine) as db:yield db
    app.dependency_overrides[get_db]=override
    try:
        with TestClient(app) as client:yield client,temp_engine
    finally:
        app.dependency_overrides.pop(get_db,None)
        temp_engine.dispose()


def test_leave_pending_approved_rejected_and_schedule_block(isolated):
    client,engine=isolated
    ws=client.get('/api/workspace').json()
    shift=next(s for s in ws['shifts'] if s['skill']=='Technik')
    person=next(w for w in ws['workers'] if 'Technik' in w['skills'])
    day=shift['start'][:10]
    data={'worker_id':person['id'],'start':day,'end':day,'category':'vacation','note':'Test'}
    pending=client.post('/api/leave/requests',json=data)
    assert pending.status_code==201,pending.text
    item_id=pending.json()['id']
    assert client.get('/api/leave/overview?year='+day[:4]).json()['requests'][0]['status']=='pending'
    with Session(engine) as db:
        projected=planning_workers(db,[db.get(Worker,person['id'])])[0]
        assert eligible(projected,db.get(Shift,shift['id']))
    approved=client.patch(f'/api/leave/requests/{item_id}',json={'status':'approved'})
    assert approved.status_code==200
    with Session(engine) as db:
        projected=planning_workers(db,[db.get(Worker,person['id'])])[0]
        assert not eligible(projected,db.get(Shift,shift['id']))
        assert day not in db.get(Worker,person['id']).unavailable_dates  # NEVER writes into manual dates
    assert client.post('/api/leave/requests',json=data).status_code==409
    cancelled=client.patch(f'/api/leave/requests/{item_id}',json={'status':'cancelled'})
    assert cancelled.status_code==200
    with Session(engine) as db:
        assert eligible(planning_workers(db,[db.get(Worker,person['id'])])[0],db.get(Shift,shift['id']))
    replacement=client.post('/api/leave/requests',json=data)
    assert replacement.status_code==201
    assert client.patch(f"/api/leave/requests/{replacement.json()['id']}",json={'status':'rejected'}).status_code==200


def test_leave_overlaps_and_demo_are_real_not_autoseeded(isolated):
    client,engine=isolated
    before=client.get('/api/leave/overview?year=2027').json()
    assert before['requests']==[]
    first=client.post('/api/leave/demo-2027')
    assert first.status_code==201
    assert client.post('/api/leave/demo-2027').status_code==409
    year=client.get('/api/leave/overview?year=2027').json()
    assert len(year['requests'])==9
    assert year['overlaps']
    assert any(m['approved_calendar_person_days'] for m in year['monthly'])
    assert year['affected_assignments']==[]  # Demo has no 2027 shift


def test_manual_override_explicit_never_overrides_absences(isolated):
    client,engine=isolated
    ws=client.get('/api/workspace').json()
    shift=next(s for s in ws['shifts'] if s['skill']=='Technik')
    person=next(w for w in ws['workers'] if 'Technik' not in w['skills'] and shift['start'][:10] not in w['unavailable_dates'] and w['max_hours']>=6)
    with Session(engine) as db:
        plan=Plan(solver_status='FEASIBLE',created_at=utcnow_naive())
        db.add(plan);db.commit();version=plan.id
    url=f"/api/shifts/{shift['id']}/assignments"
    request={'worker_id':person['id'],'expected_plan_id':version}
    assert client.post(url,json=request).status_code==409
    assert client.post(url,json={**request,'override_qualification':True}).status_code==409
    result=client.post(url,json={**request,'override_qualification':True,'confirmation':'QUALIFIKATION_BEWUSST_UMGEHEN'})
    assert result.status_code==200,result.text
    assert result.json()['qualification_overrides']==[{'shift_id':shift['id'],'worker_id':person['id']}]
    with Session(engine) as db:
        assert db.scalars(select(QualificationOverride)).first() is not None
    assert client.get(f"/api/shifts/{shift['id']}/candidates").json()['candidates'][0]['state']=='assigned'
    client.patch(f"/api/workers/{person['id']}/absence",json={'date':shift['start'][:10],'unavailable':True})
    with Session(engine) as db:
        newer=Plan(solver_status='FEASIBLE',created_at=utcnow_naive())
        db.add(newer);db.commit();version=newer.id
    rejected=client.post(url,json={**request,'expected_plan_id':version,'override_qualification':True,'confirmation':'QUALIFIKATION_BEWUSST_UMGEHEN'})
    assert rejected.status_code==409 and 'Regelkonflikt' in rejected.json()['detail']


def test_leave_deletion_links_are_removed_and_other_workers_preserved(isolated):
    client,engine=isolated
    ws=client.get('/api/workspace').json()
    worker=ws['workers'][0]
    leave=client.post('/api/leave/requests',json={'worker_id':worker['id'],'start':'2027-05-02','end':'2027-05-05'})
    assert leave.status_code==201
    preview=client.get(f"/api/manage/workers/{worker['id']}/deletion-preview").json()
    assert preview['leave_requests']==1
    removed=client.request('DELETE',f"/api/manage/workers/{worker['id']}",json={'confirmation_name':worker['name'],'expected_assignments':preview['assignments'],'expected_plan_versions':preview['plan_versions']})
    assert removed.status_code==200,removed.text
    with Session(engine) as db:
        assert db.scalars(select(LeaveRequest).where(LeaveRequest.worker_id==worker['id'])).first() is None


@pytest.mark.parametrize('end_hour,expected', [(0,False),(4,True)])
def test_v08_overnight_leave_across_new_year(isolated,end_hour,expected):
    from datetime import datetime
    client,engine=isolated
    with Session(engine) as db:
        shift=db.scalars(select(Shift).where(Shift.skill=='Technik')).first()
        worker=next(w for w in db.scalars(select(Worker)).all() if 'Technik' in w.skills)
        shift.starts_at=datetime(2030,12,31,20)
        shift.ends_at=datetime(2031,1,1,end_hour)
        plan=Plan(solver_status='MANUAL',created_at=utcnow_naive())
        db.add(plan);db.flush()
        db.add(Assignment(plan_id=plan.id,shift_id=shift.id,worker_id=worker.id))
        sid,wid=shift.id,worker.id
        db.commit()
    req=client.post('/api/leave/requests',json={'worker_id':wid,'start':'2031-01-01','end':'2031-01-01'})
    assert req.status_code==201,req.text
    assert client.patch(f"/api/leave/requests/{req.json()['id']}",json={'status':'approved'}).status_code==200
    result=client.get('/api/leave/overview?year=2031').json()['affected_assignments']
    assert bool(result)==expected
    assert client.get('/api/leave/overview?year=2030').json()['affected_assignments']==[]
    if expected:
        assert len(result)==1 and result[0]['shift_id']==sid
        assert result[0]['day']=='2031-01-01' and result[0]['affected_days']==['2031-01-01']
    report=client.get('/api/conflicts/analysis').json()
    record=next(s for s in report['shifts'] if s['shift_id']==sid)
    assert bool(record['invalid_assignments'])==expected
