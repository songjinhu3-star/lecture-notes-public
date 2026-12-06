"""Private Serve access. The application must remain bound to loopback."""
import os
import re

from fastapi.responses import JSONResponse


class TailnetAccess:
    def __init__(self):
        self.host = os.environ.get('NOTES_TAILSCALE_HOST', '').strip().lower()
        self.login = os.environ.get('NOTES_TAILSCALE_LOGIN', '').strip()
        if bool(self.host) != bool(self.login) or (self.host and not re.fullmatch(
                r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.[a-z0-9-]+\.ts\.net', self.host)):
            raise ValueError('Tailscale 접속 주소와 로그인 계정을 함께 설정하세요.')

    def gate(self, request):
        if not self.host:
            return None
        # Serve removes incoming identity headers and supplies its own. Local
        # access remains available, but proxied requests cannot use that bypass.
        local = (request.url.hostname in ('localhost', '127.0.0.1')
                 and request.client and request.client.host in ('127.0.0.1', '::1')
                 and not request.headers.get('x-forwarded-for')
                 and not request.headers.get('x-forwarded-proto'))
        if local:
            return None
        if (request.url.hostname != self.host
                or request.headers.get('tailscale-user-login') != self.login):
            return JSONResponse({'detail': '본인 계정으로 Tailscale에 연결해 주세요.'}, status_code=403)
        return None
