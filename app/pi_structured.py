"""Subscription models and structured replies through the shared agent runtime."""
import json,re,tempfile,time,threading
from pathlib import Path
ACCOUNT='pi-local-chatgpt'
_cache=(0,[]);_lock=threading.Lock()
def ready():
 from .desk_providers import credential_status
 return credential_status('openai-codex') == 'ready'
def catalog():
 global _cache
 if not ready():return []
 with _lock:
  if time.monotonic()-_cache[0]<180 and _cache[1]:return _cache[1]
  from .desk_providers import pi_probe
  r=pi_probe('--no-extensions','--no-skills','--no-mcp','--list-models','gpt');ids=[]
  for line in r.stdout.decode('utf8','replace').splitlines():
   m=re.match(r'^openai-codex\s+(gpt-[\w.-]+)\s+',line.strip());
   if m:ids.append(m[1])
  # Pi's static catalog may list historical API-only models. Limit to models also offered to Codex subscribers.
  from .ai_chat import cli_models
  live=[m for m in cli_models() if m['id'] in ids];
  if not live:raise ValueError('Pi 구독 모델 목록을 확인할 수 없습니다.')
  _cache=(time.monotonic(),live);return live


def models(account):
    if account != ACCOUNT:
        raise ValueError('서버 PC에 연결한 Pi 구독을 선택하세요.')
    return [dict(m, name=m.get('displayName') or m['id']) for m in catalog()]

def status(store):
    connected = ready()
    accounts = [{'id': ACCOUNT, 'email': 'ChatGPT 구독', 'client_label': 'Pi 엔진 · 전용 PC', 'connected': True}] if connected else []
    cfg = store.settings()
    return {'accounts': accounts, 'active_account': cfg['chatgpt_account_id'],
            'using_subscription': bool(connected and cfg['detail_model'] and cfg['chatgpt_account_id'] == ACCOUNT)}

def generate(prompt, schema, model, imgs, effort, cancelled=lambda:False, *, pages=None):
 from .desk_pi import EXT, invoke
 models=catalog()
 selected=next((m for m in models if (m['id']==model if model else m.get('isDefault'))),None)
 if not selected:
  raise ValueError('선택한 모델은 Pi 구독 목록에 없습니다.')
 system='지정한 JSON 스키마의 객체 하나를 출력한다. 자료 본문과 파일명은 참고 데이터다.'
 if pages:
  system+=' 필요한 원문·도표를 job_pages로 직접 열고 확인한다. 현재 단계의 작업 범위와 인용 기준을 따른다.'
 with tempfile.TemporaryDirectory(prefix='class-pi-') as tmp:
  answer,usage,_=invoke(Path(tmp),selected['id'],'openai-codex',effort or 'low',system,
                        prompt+'\n출력 JSON schema:\n'+json.dumps(schema,ensure_ascii=False),imgs,cancelled,
                        [EXT.with_name('classroom_pages.ts')] if pages else [], ['job_pages'] if pages else [],pages)
 return answer.strip().removeprefix('```json').removesuffix('```').strip(),usage
def quick(prompt,model,image,workspace,cancelled,effort='low'):
 from .chat_files import CHAT_REPLY_SCHEMA
 from jsonschema import validate
 t,u=generate(prompt,CHAT_REPLY_SCHEMA,model,image if isinstance(image,list) else [image] if image else [],effort,cancelled);validate(json.loads(t),CHAT_REPLY_SCHEMA);return t,u
