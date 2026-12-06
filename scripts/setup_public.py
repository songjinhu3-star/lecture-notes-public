"""Run on the server: configure HTTPS origin and an owner password privately."""
import getpass
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.auth import password_hash


def main():
    host = input('앱에 사용할 도메인 (예: study.example.com): ').strip().lower()
    if len(host)>253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', host):
        raise SystemExit('주소의 도메인만 입력하세요. https://나 경로는 빼 주세요.')
    password = getpass.getpass('로그인 비밀번호 (12~256자): ')
    if not 12 <= len(password) <= 256:
        raise SystemExit('비밀번호 길이를 확인하세요.')
    if password != getpass.getpass('비밀번호 다시 입력: '):
        raise SystemExit('비밀번호가 다릅니다.')
    config = ROOT/'.env.public'
    fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(f'NOTES_PUBLIC_URL=https://{host}\nNOTES_PASSWORD_HASH={password_hash(password)}\n')
    os.chmod(config, 0o600)
    (ROOT/'deploy'/'Caddyfile').write_text(f'{host} {{\n    reverse_proxy 127.0.0.1:8766\n}}\n', encoding='utf-8')
    print('로그인 설정과 HTTPS 설정을 저장했습니다. 서비스 재시작 후 적용됩니다. 기존 로그인은 만료됩니다.')


if __name__ == '__main__':
    main()
