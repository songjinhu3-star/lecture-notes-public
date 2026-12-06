from fastapi.testclient import TestClient
from app.main import create_app
from app.store import Store

def test_independent_entry(tmp_path):
    app = create_app(Store(tmp_path), run_worker=False)
    with TestClient(app) as client:
        assert client.get('/api/health').json()['app'] == 'classroom'
        assert 'data-classroom-app' in client.get('/').text
        assert client.get('/api/study-workspace/projects').status_code == 404
        assert client.get('/api/courses').json() == []
