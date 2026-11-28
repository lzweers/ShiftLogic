from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app.database import engine, SessionLocal
from app.models import Worker, Event, Shift
from app.main import app
from app.seed import seed_demo


def test_isolated_sqlite_and_idempotent_seed():
    assert engine.dialect.name == "sqlite"
    with TestClient(app) as client:
        assert client.get('/api/health').json()['status'] == 'ok'
        data = client.get('/api/workspace').json()
        assert len(data['workers']) == 12
        assert len(data['shifts']) == 9
        assert data['plan'] is None
        with SessionLocal() as db:
            assert seed_demo(db) is False
            assert db.scalar(select(func.count()).select_from(Worker)) == 12
            assert db.scalar(select(func.count()).select_from(Event)) == 1
            assert db.scalar(select(func.count()).select_from(Shift)) == 9


def test_absence_patch_and_validation():
    with TestClient(app) as client:
        data = client.get('/api/workspace').json()
        worker_id = data['workers'][0]['id']
        day = data['shifts'][0]['start'][:10]
        response = client.patch(f'/api/workers/{worker_id}/absence', json={'date': day, 'unavailable': True})
        assert response.status_code == 200
        assert day in response.json()['unavailable_dates']
        assert day in next(w for w in client.get('/api/workspace').json()['workers'] if w['id'] == worker_id)['unavailable_dates']
        response = client.patch(f'/api/workers/{worker_id}/absence', json={'date': day, 'unavailable': False})
        assert response.status_code == 200
        assert day not in response.json()['unavailable_dates']
        assert client.patch('/api/workers/999999/absence', json={'date': day, 'unavailable': True}).status_code == 404
        assert client.patch(f'/api/workers/{worker_id}/absence', json={'date': 'oops', 'unavailable': True}).status_code == 422


def test_plan_persistence_using_safe_stub_not_production_solver(monkeypatch):
    from app import main
    def stub_optimize(workers, shifts, previous, strategy="stability", locked_pairs=frozenset()):
        # Tests persistence without OR-Tools. Actual solver has separate tests.
        return {"status": "FEASIBLE", "strategy": strategy, "proven_objectives": [], "duration_ms": 1, "candidate_count": 1, "locked_count": len(locked_pairs), "objective_values": {}, "pairs": [(shifts[0].id, workers[0].id)],
                "required_count": sum(s.required for s in shifts), "assigned_count": 1,
                "shortfalls": [], "removed_from_previous": 0, "added_since_previous": 1,
                "total_minutes_by_worker": {w.id: 0 for w in workers}}
    monkeypatch.setattr(main, "optimize", stub_optimize)
    with TestClient(app) as client:
        first = client.post('/api/plans/optimize')
        assert first.status_code == 200, first.text
        assert first.json()['assigned_count'] == 1
        assert first.json()['id'] == 1
        updated = client.get('/api/workspace').json()
        assert updated['plan']['id'] == 1
        second = client.post('/api/plans/optimize')
        assert second.status_code == 200
        assert second.json()['id'] == 2
        assert second.json()['removed_from_previous'] == 0
