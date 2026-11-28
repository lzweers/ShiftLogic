"""Scenario API tests use isolated SQLite and an explicitly fake solver."""
from test_zz_manual_assignments import client, make_plan
from app import main
from app.solver import eligible, validate_assignments, duration_minutes


def fixture_plan(api, session):
    ws = api.get('/api/workspace').json()
    shift = ws['shifts'][0]
    candidates = [c for c in api.get(f"/api/shifts/{shift['id']}/candidates").json()['candidates'] if c['state']=='eligible']
    pair = (shift['id'], candidates[0]['worker_id'])
    return ws, shift, pair, make_plan(session, [pair])


def fake_solver(workers, shifts, previous, strategy='stability', locked_pairs=frozenset()):
    pairs = set(locked_pairs)
    if validate_assignments(workers, shifts, sorted(pairs)):
        raise ValueError('Fixierte Zuweisungen sind nicht zulässig')
    for s in shifts:
        for w in workers:
            if sum(a==s.id for a,b in pairs)>=s.required: break
            p=(s.id,w.id)
            if eligible(w,s) and not validate_assignments(workers,shifts,sorted(pairs|{p})):
                pairs.add(p)
    return {'pairs':sorted(pairs),'status':'FEASIBLE','strategy':strategy,'proven_objectives':[],
            'duration_ms':1,'candidate_count':len(workers)*len(shifts),'locked_count':len(locked_pairs),'objective_values':{},
            'shortfalls':[], 'total_minutes_by_worker':{w.id:sum(duration_minutes(s) for s in shifts if (s.id,w.id) in pairs) for w in workers}}


def create(api, name='Test', absences=None):
    return api.post('/api/scenarios',json={'name':name,'strategy':'fairness','absences':absences or []})


def test_preview_does_not_change_live_plan_and_apply_appends(client,monkeypatch):
    api,session=client; monkeypatch.setattr(main,'optimize',fake_solver)
    ws,shift,pair,version=fixture_plan(api,session)
    before=api.get('/api/workspace').json()
    absence={'worker_id':pair[1],'day':shift['start'][:10]}
    res=create(api,absences=[absence]); assert res.status_code==201,res.text
    s=res.json(); assert s['baseline']['assigned_count']==0; assert s['original']['assigned_count']==1
    assert s['outcome']['assigned_count']>0
    assert {'shift_id':pair[0],'worker_id':pair[1]} not in s['assignments']
    assert api.get('/api/workspace').json()==before
    assert api.get('/api/scenarios').json()[0]['stale'] is False
    applied=api.post(f"/api/scenarios/{s['id']}/apply"); assert applied.status_code==200,applied.text
    assert applied.json()['id']!=version and applied.json()['status']=='SCENARIO'
    assert applied.json()['optimization']['duration_ms']==1
    after=api.get('/api/workspace').json()
    assert after['workers']==before['workers'] and len(after['plan_history'])==len(before['plan_history'])+1
    assert api.get('/api/scenarios').json()[0]['stale'] is True
    assert api.post(f"/api/scenarios/{s['id']}/apply").status_code==409


def test_stale_after_master_data_change(client,monkeypatch):
    api,session=client; monkeypatch.setattr(main,'optimize',fake_solver)
    ws,shift,pair,version=fixture_plan(api,session)
    s=create(api).json()
    r=api.patch(f'/api/workers/{pair[1]}/absence',json={'date':shift['start'][:10],'unavailable':True}); assert r.status_code==200,r.text
    assert api.get('/api/scenarios').json()[0]['stale'] is True
    assert api.post(f"/api/scenarios/{s['id']}/apply").status_code==409
    assert api.get('/api/workspace').json()['plan']['id']==version
    assert api.delete(f"/api/scenarios/{s['id']}").status_code==200
    assert api.get('/api/scenarios').json()==[]


def test_lock_blocks_removal_and_conflicting_scenario(client,monkeypatch):
    api,session=client; monkeypatch.setattr(main,'optimize',fake_solver)
    ws,shift,(sid,wid),version=fixture_plan(api,session)
    url=f'/api/planning/locks/{sid}/{wid}'
    assert api.put(url,json={'expected_plan_id':version+1,'locked':True}).status_code==409
    assert api.put(url,json={'expected_plan_id':version,'locked':True}).status_code==200
    assert api.delete(f'/api/shifts/{sid}/assignments/{wid}?expected_plan_id={version}').status_code==409
    r=create(api,absences=[{'worker_id':wid,'day':shift['start'][:10]}]); assert r.status_code==422,r.text
    assert api.get('/api/scenarios').json()==[]
    r=create(api); assert r.status_code==201,r.text
    assert {'shift_id':sid,'worker_id':wid} in r.json()['assignments']
    assert api.put(url,json={'expected_plan_id':version,'locked':False}).status_code==200
    assert api.get('/api/scenarios').json()[0]['stale'] is True
    assert api.delete(f'/api/shifts/{sid}/assignments/{wid}?expected_plan_id={version}').status_code==200


def test_invalid_absence_rejected(client,monkeypatch):
    api,session=client; monkeypatch.setattr(main,'optimize',fake_solver)
    ws,shift,pair,version=fixture_plan(api,session)
    assert create(api,absences=[{'worker_id':99999,'day':shift['start'][:10]}]).status_code==422
    assert create(api,absences=[{'worker_id':pair[1],'day':'2000-01-01'}]).status_code==422
    assert create(api,name='   ').status_code==422
    assert api.get('/api/scenarios').json()==[]


def test_lock_survives_reoptimization(client,monkeypatch):
    api,session=client; monkeypatch.setattr(main,'optimize',fake_solver)
    ws,shift,(sid,wid),version=fixture_plan(api,session)
    assert api.put(f'/api/planning/locks/{sid}/{wid}',json={'expected_plan_id':version,'locked':True}).status_code==200
    r=api.post('/api/plans/optimize?strategy=fairness'); assert r.status_code==200,r.text
    assert {'shift_id':sid,'worker_id':wid} in r.json()['assignments']
    assert api.get('/api/workspace').json()['assignment_locks']==[{'shift_id':sid,'worker_id':wid}]


def test_person_erasure_purges_scenarios_and_locks(client,monkeypatch):
    api,session=client; monkeypatch.setattr(main,'optimize',fake_solver)
    ws,shift,(sid,wid),version=fixture_plan(api,session)
    assert api.put(f'/api/planning/locks/{sid}/{wid}',json={'expected_plan_id':version,'locked':True}).status_code==200
    assert create(api).status_code==201
    preview=api.get(f'/api/manage/workers/{wid}/deletion-preview').json()
    name=next(w['name'] for w in ws['workers'] if w['id']==wid)
    result=api.request('DELETE',f'/api/manage/workers/{wid}',json={'confirmation_name':name,'expected_assignments':preview['assignments'],'expected_plan_versions':preview['plan_versions'],'expected_scenarios':preview['scenarios']})
    assert result.status_code==200,result.text
    assert api.get('/api/scenarios').json()==[] and api.get('/api/workspace').json()['assignment_locks']==[]
