import importlib.util
from pathlib import Path
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location('desktop_launcher', Path(__file__).resolve().parents[1] / 'desktop_launcher.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def test_existing_process_and_occupied_port_are_preserved(monkeypatch):
    spawn = Mock()
    monkeypatch.setattr(launcher, 'background', spawn)
    live = Mock(); live.poll.return_value = None
    assert launcher.ensure_server(live, 0, 50) == (live, 0)
    monkeypatch.setattr(launcher, 'port_in_use', lambda: True)
    assert launcher.ensure_server(None, 0, 50) == (None, 0)
    spawn.assert_not_called()


def test_exited_server_restarts_with_backoff(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, 'ROOT', tmp_path)
    monkeypatch.setattr(launcher, 'port_in_use', lambda: False)
    monkeypatch.setattr(launcher, 'python_path', lambda: 'python.exe')
    dead = Mock(); dead.poll.return_value = 1
    child = Mock(pid=123)
    spawn = Mock(return_value=child)
    monkeypatch.setattr(launcher, 'background', spawn)
    assert launcher.ensure_server(dead, 45, 50) == (dead, 45)
    spawn.assert_not_called()
    assert launcher.ensure_server(dead, 0, 50) == (child, 50)
    spawn.assert_called_once()
