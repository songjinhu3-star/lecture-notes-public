import uvicorn
import os
from pathlib import Path

if __name__ == "__main__":
    # Site-local offline wheel installation; never load modules from chat workspaces.
    import sys
    root = Path(__file__).resolve().parent
    if (root / 'runtime' / 'python.exe').is_file():
        profile = Path(os.environ['LOCALAPPDATA']) / 'LectureClassroom' / 'UserData'
        profile.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault('NOTES_DATA_DIR', str(profile / 'data'))
        os.environ.setdefault('ROOST_PI_NODE', str(root / 'tools/node.exe'))
        os.environ.setdefault('NOTES_NODE', str(root / 'tools/node.exe'))
        os.environ.setdefault('ROOST_PI_CLI', str(root / 'tools/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'))
    os.environ['ROOST_SERVER_PID_FILE'] = str(Path(__file__).resolve().with_name('server.pid'))
    deps = Path(__file__).resolve().parent / '.agent-libs-85fb963'
    if deps.is_dir():
        sys.path.append(str(deps))
    # The source reader still requires its independent, default-off plugin switch.
    os.environ.setdefault('NOTES_OFFICIAL_READER', '1')
    # Keep this machine's private-network configuration out of imported test apps.
    env = Path(__file__).resolve().parent / '.env'
    if env.exists():
        for line in env.read_text(encoding='utf-8-sig').splitlines():
            key, sep, value = line.partition('=')
            if sep and key.strip() in ('NOTES_TAILSCALE_HOST', 'NOTES_TAILSCALE_LOGIN', 'NOTES_TERMINAL_GATEWAY_HOST'):
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    uvicorn.run("app.main:app", host="127.0.0.1", port=8766, workers=1,proxy_headers=True,forwarded_allow_ips="127.0.0.1", log_level="info")
