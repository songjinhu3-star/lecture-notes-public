/* Network only: never cache documents, private HTML, credentials or API results. */
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('fetch',event=>{
  if(event.request.method!=='GET'||event.request.mode!=='navigate')return;
  if(new URL(event.request.url).origin!==self.location.origin)return;
  event.respondWith(fetch(event.request).catch(()=>new Response(
    '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>강의여백 · 연결 확인</title><body style="font-family:system-ui;padding:32px;background:#f6f7f3;color:#294e3d"><h1>서버에 연결할 수 없습니다</h1><p>인터넷 연결을 확인하고 다시 열어 주세요.</p><p>자료와 필기 작업은 서버에 저장됩니다. 로컬 주소를 사용 중이라면 PC의 서버가 켜져 있어야 합니다.</p><a href="/">다시 연결하기</a></body></html>',
    {status:503,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})));
});
