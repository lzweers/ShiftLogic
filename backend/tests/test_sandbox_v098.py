from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import engine as local_engine
from app.models import Worker
from app.sandbox import COOKIE, create_app
from app import main as local

ORIGIN = 'http://localhost:5175'
HEADERS = {'Origin': ORIGIN}


def client(app):
    return TestClient(app, base_url=ORIGIN)


def start(c):
    r = c.post('/api/demo/session', headers=HEADERS)
    assert r.status_code == 200, r.text
    assert 'httponly' in r.headers['set-cookie'].lower()
    assert 'samesite=strict' in r.headers['set-cookie'].lower()
    return r


def workspace(c):
    r = c.get('/api/workspace')
    assert r.status_code == 200, r.text
    return r.json()


def test_no_session_no_data_and_no_local_db_access():
    app = create_app(origin=ORIGIN)
    with client(app) as c:
        assert c.get('/api/health').json()['sandbox'] is True
        assert c.get('/api/workspace').status_code == 401
        assert c.post('/api/plans/optimize', headers=HEADERS).status_code == 401
        assert c.get('/api/demo/session').json()['active'] is False
        assert not app.state.store.sessions
        start(c)
        assert len(workspace(c)['workers']) == 12
        demo = next(iter(app.state.store.sessions.values()))
        assert demo.engine is not local_engine
        assert demo.path.exists()
        path = demo.path
    assert not path.exists()


def test_isolation_reset_and_old_token_rejected():
    app = create_app(origin=ORIGIN)
    with client(app) as a:
        b = client(app)
        start(a); start(b)
        old = a.cookies.get(COOKIE)
        assert a.post('/api/manage/workers', headers=HEADERS, json={'name':'Sandbox Only','skills':['Einlass'],'max_hours':18}).status_code == 201
        assert len(workspace(a)['workers']) == 13
        assert len(workspace(b)['workers']) == 12
        assert a.post('/api/demo/session', headers=HEADERS).status_code == 200
        assert a.cookies.get(COOKIE) == old
        assert a.post('/api/demo/reset', headers=HEADERS).status_code == 200
        assert a.cookies.get(COOKIE) != old
        assert len(workspace(a)['workers']) == 12
        assert len(workspace(b)['workers']) == 12
        attacker = client(app)
        attacker.cookies.set(COOKIE, old)
        assert attacker.get('/api/workspace').status_code == 401


def test_expiration_destroys_data():
    app = create_app(origin=ORIGIN)
    with client(app) as c:
        start(c)
        demo = next(iter(app.state.store.sessions.values()))
        demo.expires = monotonic() - 1
        assert c.get('/api/workspace').status_code == 401
        assert not demo.path.exists()
        assert c.get('/api/demo/session').json()['active'] is False
        start(c)
        assert len(workspace(c)['workers']) == 12


def test_origin_body_and_response_headers():
    app = create_app(origin=ORIGIN)
    with client(app) as c:
        assert c.post('/api/demo/session').status_code == 403
        assert c.post('/api/demo/session', headers={'Origin':'https://other.example'}).status_code == 403
        start(c)
        assert c.patch('/api/workers/1/absence', headers={'Origin':'https://other.example'}, json={}).status_code == 403
        assert c.get('/api/workspace', headers={'Sec-Fetch-Site':'cross-site'}).status_code == 403
        r = c.post('/api/manage/workers', headers=HEADERS, content=b'x'*17000)
        assert r.status_code == 413
        assert r.headers['cache-control'] == 'no-store'
        assert r.headers['x-frame-options'] == 'DENY'
        assert c.get('/openapi.json').status_code == 404


def test_capacity_and_mutation_limits():
    app = create_app(origin=ORIGIN, max_sessions=1)
    with client(app) as a:
        start(a)
        b = client(app)
        assert b.post('/api/demo/session', headers=HEADERS).status_code == 503
        for i in range(8):
            assert a.post('/api/manage/workers', headers=HEADERS, json={'name':f'Person {i}','skills':['Einlass'],'max_hours':18}).status_code == 201
        assert a.post('/api/manage/workers', headers=HEADERS, json={'name':'Excess','skills':['Einlass'],'max_hours':18}).status_code == 429
        demo = next(iter(app.state.store.sessions.values()))
        demo.solves = 15
        assert a.post('/api/plans/optimize', headers=HEADERS).status_code == 429
        demo.writes = 80
        assert a.patch('/api/workers/1/absence', headers=HEADERS, json={}).status_code == 429
        assert a.post('/api/demo/reset', headers=HEADERS).status_code == 200


def test_concurrent_mutations_are_bounded(monkeypatch):
    app = create_app(origin=ORIGIN)
    entered, release = Event(), Event()
    def slow(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        raise ValueError('test solver')
    monkeypatch.setattr(local, 'optimize', slow)
    with client(app) as a:
        b = client(app)
        start(a); start(b)
        # Share the lifespan's event loop via the existing TestClient portal.
        b.portal = a.portal
        with ThreadPoolExecutor() as pool:
            result = pool.submit(a.post, '/api/plans/optimize', headers=HEADERS)
            try:
                assert entered.wait(5)
                assert b.post('/api/plans/optimize', headers=HEADERS).status_code == 409
                assert a.post('/api/demo/reset', headers=HEADERS).status_code == 409
                assert len(workspace(b)['workers']) == 12
            finally:
                release.set()
            assert result.result().status_code == 422


def test_https_cookie_and_static_frontend(tmp_path):
    (tmp_path / 'index.html').write_text('<html>ShiftLogic</html>')
    origin = 'https://demo.example'
    app = create_app(origin=origin, static_dir=tmp_path)
    with TestClient(app, base_url=origin) as c:
        assert 'ShiftLogic' in c.get('/').text
        assert "frame-ancestors 'none'" in c.get('/').headers['content-security-policy']
        r = c.post('/api/demo/session', headers={'Origin':origin})
        assert r.status_code == 200
        assert 'secure' in r.headers['set-cookie'].lower()
        assert len(workspace(c)['workers']) == 12


def test_real_solver_and_scenarios_in_isolated_session():
    import pytest
    pytest.importorskip('ortools', reason='Requires actual CP-SAT runtime')
    app = create_app(origin=ORIGIN)
    with client(app) as a:
        b = client(app)
        start(a); start(b)
        shift = workspace(a)['shifts'][0]
        candidates = a.get(f"/api/shifts/{shift['id']}/candidates").json()['candidates']
        wid = next(c['worker_id'] for c in candidates if c['state']=='eligible')
        manual = a.post(f"/api/shifts/{shift['id']}/assignments", headers=HEADERS,
                        json={'worker_id':wid,'expected_plan_id':None})
        assert manual.status_code == 200, manual.text
        r = a.post('/api/plans/optimize', headers=HEADERS)
        assert r.status_code == 200, r.text
        assert r.json()['assigned_count'] > 0
        assert workspace(a)['plan_history'][0]['previous_plan_id'] == manual.json()['id']
        pair = r.json()['assignments'][0]
        removed = a.delete(f"/api/shifts/{pair['shift_id']}/assignments/{pair['worker_id']}?expected_plan_id={r.json()['id']}", headers=HEADERS)
        assert removed.status_code == 200, removed.text
        assert removed.json()['assigned_count'] == r.json()['assigned_count'] - 1
        before = workspace(a)
        assert workspace(b)['plan'] is None
        r = a.post('/api/scenarios', headers=HEADERS, json={'name':'Fairness Demo','strategy':'fairness','absences':[]})
        assert r.status_code == 201, r.text
        assert workspace(a) == before
        assert b.get('/api/scenarios').json() == []
        assert a.post('/api/demo/reset', headers=HEADERS).status_code == 200
        assert workspace(a)['plan'] is None
        assert a.get('/api/scenarios').json() == []


def test_manual_first_assignment_isolated_and_reset():
    app = create_app(origin=ORIGIN)
    with client(app) as a:
        b = client(app)
        start(a); start(b)
        shift = workspace(a)['shifts'][0]
        route = f"/api/shifts/{shift['id']}/assignments"
        candidates = a.get(f"/api/shifts/{shift['id']}/candidates").json()['candidates']
        wid = next(c['worker_id'] for c in candidates if c['state']=='eligible')
        r = a.post(route,headers=HEADERS,json={'worker_id':wid,'expected_plan_id':None})
        assert r.status_code == 200, r.text
        assert r.json()['assigned_count'] == 1
        assert workspace(b)['plan'] is None
        assert a.post('/api/demo/reset',headers=HEADERS).status_code == 200
        assert workspace(a)['plan'] is None
