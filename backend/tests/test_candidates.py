"""Read-only suitability checks using the isolated SQLite test database."""
from fastapi.testclient import TestClient
from app.main import app


def test_candidates_recommend_and_explain_missing_skills():
    with TestClient(app) as client:
        ws = client.get('/api/workspace').json()
        shift = next(s for s in ws['shifts'] if s['skill'] == 'Technik')
        data = client.get(f"/api/shifts/{shift['id']}/candidates").json()
        assert data['shift_id'] == shift['id']
        assert data['required_skill'] == 'Technik'
        eligible = [c for c in data['candidates'] if c['state'] == 'eligible']
        assert eligible
        assert all('Technik' in c['skills'] for c in data['candidates'])
        assert data['hidden_unqualified_count'] > 0
        expanded = client.get(f"/api/shifts/{shift['id']}/candidates?include_unqualified=true").json()
        excluded = [c for c in expanded['candidates'] if c['state'] == 'excluded']
        assert any('Qualifikation fehlt' in c['reasons'] for c in excluded)
        assert len(expanded['candidates']) == len(ws['workers'])
        assert client.get('/api/shifts/999999/candidates').status_code == 404


def test_candidates_reflect_absences_without_changing_plan():
    with TestClient(app) as client:
        ws = client.get('/api/workspace').json()
        shift = ws['shifts'][0]
        data = client.get(f"/api/shifts/{shift['id']}/candidates").json()
        eligible = next(c for c in data['candidates'] if c['state'] == 'eligible')
        date = shift['start'][:10]
        worker_id = eligible['worker_id']
        client.patch(f'/api/workers/{worker_id}/absence', json={'date': date, 'unavailable': True})
        after = client.get(f"/api/shifts/{shift['id']}/candidates").json()
        chosen = next(c for c in after['candidates'] if c['worker_id'] == worker_id)
        assert chosen['state'] == 'excluded'
        assert 'Als abwesend eingetragen' in chosen['reasons']
        client.patch(f'/api/workers/{worker_id}/absence', json={'date': date, 'unavailable': False})
        restored = client.get(f"/api/shifts/{shift['id']}/candidates").json()
        assert next(c for c in restored['candidates'] if c['worker_id'] == worker_id)['state'] == 'eligible'
