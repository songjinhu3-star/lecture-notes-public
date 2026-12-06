import json,hashlib,tempfile,subprocess,os
from pathlib import Path
from .ai_chat import ChatInterrupted
class WorkbookToolError(ValueError):
    pass

from .desk_providers import PROVIDERS, MODEL_ID, credential_status, pi_environment
NODE=Path(__file__).resolve().parents[1]/'tools/node.exe'
CLI=Path(__file__).resolve().parents[1]/'tools/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
EXT=Path(__file__).with_name('classroom_pages.ts')


class SubscriptionLimit(ValueError):
    """The Pi provider explicitly rejected this call for a usage limit."""


def runtime_paths():
    return (Path(os.environ.get('ROOST_PI_NODE') or NODE),
            Path(os.environ.get('ROOST_PI_CLI') or CLI))


def invoke(work, model, provider, effort, system, prompt, imgs, cancelled, extensions=(), tools=(), handler=None):
    if provider != 'openai-codex' and provider not in PROVIDERS:
        raise ValueError('프로바이더를 확인하세요.')
    if credential_status(provider) != 'ready':
        raise ValueError('서버 PC의 Pi에서 선택한 프로바이더의 로그인을 확인하세요.')
    if not model or not MODEL_ID.fullmatch(model):
        raise ValueError('모델을 확인하세요.')
    env=pi_environment()
    node,cli=runtime_paths()
    cmd=[str(node),str(cli),'--provider',provider,'--model',model,'--no-extensions','--no-mcp',
         '--no-skills','--no-prompt-templates','--no-context-files','--no-session','--mode','json','-p']
    if effort:
        cmd.extend(['--thinking',effort])
    for extension in extensions:
        cmd.extend(['--extension',str(extension)])
    cmd.extend(['--tools',','.join(tools)] if tools else ['--no-tools'])
    cmd.extend(['--append-system-prompt',system])
    with tempfile.TemporaryDirectory(dir=work.parent) as tmp:
        env['LECTURE_TOOL_CHANNEL']=tmp
        handled=set()
        for i,img in enumerate(imgs or []):
            f=Path(tmp)/f'attached-{i}.png';f.write_bytes(img);cmd.append('@'+str(f))
        proc=subprocess.Popen(cmd,cwd=work,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        first=True
        try:
            while True:
                for req in Path(tmp).glob('*.req'):
                    if req.name in handled:continue
                    handled.add(req.name)
                    try:
                        if req.stat().st_size>500000 or not handler:raise ValueError()
                        v=json.loads(req.read_text('utf8'))
                        limit = {'delegate_team': 120000, 'spawn_subagents': 120000, 'delegate_bot': 30000, 'create_personal_bot': 30000, 'install_space_app': 200000, 'python_workbench': 100000}.get(v.get('name'), 10000)
                        if v.get('name') not in tools or req.stat().st_size>limit:raise ValueError()
                        result={'content':handler(v['name'],v['args'],work)}
                    except ChatInterrupted:raise
                    except WorkbookToolError as error:result={'error':str(error)[:900]}
                    except Exception:result={'error':'요청한 도구를 실행하지 못했어요. 경로·파일 형식·자료 범위를 확인하세요.'}
                    pending=req.with_suffix('.tmp');pending.write_text(json.dumps(result,ensure_ascii=False),'utf8');pending.replace(req.with_suffix('.res'))
                if cancelled():raise ChatInterrupted()
                try:raw,_=proc.communicate(prompt.encode('utf8') if first else None,timeout=.5);break
                except subprocess.TimeoutExpired:first=False
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
    final=None
    usage={"input_tokens":0,"output_tokens":0,"cache_read":0}
    has_usage = False
    for line in raw.splitlines():
        try:e=json.loads(line)
        except ValueError:continue
        if e.get('type')=='message_end' and e.get('message',{}).get('role')=='assistant':
            final=e['message']
            tokens=final.get('usage') or {}
            has_usage |= any(key in tokens for key in ('input', 'output', 'cacheRead', 'cacheWrite'))
            usage['input_tokens']+=tokens.get('input',0)+tokens.get('cacheRead',0)+tokens.get('cacheWrite',0)
            usage['output_tokens']+=tokens.get('output',0)
            usage['cache_read']+=tokens.get('cacheRead',0)
    if final and final.get('stopReason') == 'error':
        detail = str(final.get('errorMessage') or '').lower()
        if final.get('status') == 429 or any(tag in detail for tag in (
                'subscription_sharing_usage_limit_exceeded', 'rate_limit_exceeded', 'usage_limit_reached',
                'you have hit your chatgpt usage limit')):
            raise SubscriptionLimit('구독 사용 한도에 도달했습니다. 한도를 확인한 뒤 작업을 재개하세요.')
    if proc.returncode or not final or final.get('stopReason') in ('aborted','error'):raise ValueError('Pi가 선택한 구독 모델로 답변을 완료하지 못했어요. 다른 공급자로 전환하지 않았어요.')
    answer=''.join(t['text'] for t in final.get('content',[]) if t.get('type')=='text');
    if not answer.strip():raise ValueError('Pi가 최종 답변을 반환하지 않았어요.')
    return answer, usage if has_usage else {}, raw
