"""Windows app launcher and singleton local server supervisor."""
import ctypes
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / 'desktop-launch.json'
URL = 'http://127.0.0.1:8766/api/health'


def python_path(windowless=False):
    name = 'pythonw.exe' if windowless else 'python.exe'
    if (ROOT / 'runtime' / name).is_file():
        return str(ROOT / 'runtime' / name)
    for folder in (ROOT / '.venv', ROOT.parent / '.venv'):
        path = folder / 'Scripts' / name
        if path.is_file():
            return str(path)
    raise RuntimeError('Python 실행 환경을 찾을 수 없습니다.')


def healthy():
    try:
        with build_opener(ProxyHandler({})).open(URL, timeout=2) as response:
            result = json.loads(response.read(4096))
            return result.get('ok') is True and result.get('worker') is True
    except Exception:
        return False


def port_in_use(port=8766):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=1):
            return True
    except OSError:
        return False


def background(args, **kwargs):
    return subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW |
                            subprocess.CREATE_NEW_PROCESS_GROUP, **kwargs)


def ensure_server(child, last_start, now):
    # Keep existing servers and slow in-flight work intact. Only restart after
    # our child exits and the port is free; never kill a process by port alone.
    if child is not None and child.poll() is None:
        return child, last_start
    if port_in_use() or now - last_start < 10:
        return child, last_start
    with open(ROOT / 'desktop-server.stdout.log', 'ab') as out, open(ROOT / 'desktop-server.stderr.log', 'ab') as err:
        args = [python_path(), str(ROOT / 'run.py')]
        child = background(args, stdout=out, stderr=err)
    logging.info('Started server process %s', child.pid)
    return child, now


def supervise():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    key = hashlib.sha256(str(ROOT).casefold().encode()).hexdigest()[:24]
    handle = kernel.CreateMutexW(None, False, 'Local\\LectureNotesServer-' + key)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        kernel.CloseHandle(handle)
        return
    try:
        (ROOT / 'desktop-supervisor.pid').write_text(str(os.getpid()), encoding='ascii')
        child, last_start = None, float('-inf')
        while True:
            try:
                child, last_start = ensure_server(child, last_start, time.monotonic())
            except Exception:
                logging.exception('Server start failed')
                last_start = time.monotonic()
            time.sleep(3)
    finally:
        kernel.CloseHandle(handle)


def launch():
    if CONFIG.exists():
        config = json.loads(CONFIG.read_text(encoding='utf-8-sig'))
    else:
        edge = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe'
        config = {'target':str(edge), 'arguments':'--app=http://127.0.0.1:8766 --new-window'}
    target = Path(config['target'])
    if not target.is_file():
        raise RuntimeError('설치된 강의여백 앱을 찾을 수 없습니다.')
    background([python_path(True), str(Path(__file__).resolve()), '--supervise'],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if healthy():
            # Preserve the installed Edge app and its existing profile/storage.
            command = subprocess.list2cmdline([str(target)]) + ' ' + config['arguments']
            subprocess.Popen(command, cwd=str(target.parent))
            return
        time.sleep(1)
    raise RuntimeError('서버가 아직 준비되지 않았습니다. 잠시 후 다시 실행해 주세요.\n계속 실패하면 desktop-server.stderr.log를 확인해 주세요.')


if __name__ == '__main__':
    # A pre-upgrade Windows logon task may still invoke this checkout.
    profile = Path(os.environ.get('LOCALAPPDATA', '')) / 'LectureClassroom' / 'UserData'
    installed = profile.parents[1] / 'Programs' / 'LectureClassroomDesktop'
    if ROOT != installed and (profile / 'desktop-migration.lock').exists():
        sys.exit(0)
    if ROOT != installed and (profile / 'standalone.enabled').exists() and (installed / 'runtime/pythonw.exe').exists():
        if '--supervise' in sys.argv:
            subprocess.Popen([str(installed / 'runtime/pythonw.exe'), str(installed / 'desktop_launcher.py'), '--supervise'], cwd=installed, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            subprocess.Popen([str(installed / 'LectureClassroom.exe')], cwd=installed)
        sys.exit(0)
    handler = RotatingFileHandler(ROOT / 'desktop-launcher.log', maxBytes=500_000, backupCount=2, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(message)s')
    try:
        supervise() if '--supervise' in sys.argv else launch()
    except Exception as exc:
        logging.exception('Desktop launcher failed')
        if '--supervise' not in sys.argv:
            ctypes.windll.user32.MessageBoxW(None, str(exc), '강의여백', 0x10)
