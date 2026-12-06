"""Subscription inference receipts; never fall back to API-key billing."""
import json
import time

from jsonschema import validate, ValidationError
from .control import check_job
from .store import dumps, digest, uid
from . import pi_structured as pi
from .providers import SYSTEM, SCHEMAS, Blocked, RequestNotSent, ProviderFailure, PROMPT_VERSION


def call_subscription(gateway, job, page_id, stage, schema_name, payload, images, role):
    cfg = json.loads(job['config'])
    account = cfg.get('chatgpt_account_id')
    model = cfg.get(role + '_model')
    if account != pi.ACCOUNT or not model:
        raise RequestNotSent('모델 설정에서 Pi 구독 모델을 선택한 뒤 재개하세요.')
    schema=SCHEMAS[schema_name]
    key=digest(['classroom-agent.1',job['id'],PROMPT_VERSION,account,model,SYSTEM,schema,payload,[digest(x) for x in images]])
    thinking = cfg.get('role_thinking', {}).get(role, 'low')
    cid=uid()
    with gateway.store.connect(True) as c:
        check_job(c,job['id'])
        old=c.execute('SELECT value FROM cache WHERE key=?',(key,)).fetchone()
        if old:
            gateway.cache_references(c,key,page_id,payload)
            c.execute('INSERT INTO cache_hits VALUES(?,?,?,?,?)',(job['id'],page_id,stage,key,time.time()))
            return json.loads(old[0])
        if c.execute("SELECT 1 FROM calls WHERE cache_key=? AND state IN ('reserved','unknown')",(key,)).fetchone():
            raise RequestNotSent('이전 구독 요청의 완료 여부가 미확인이라 새 요청은 보내지 않았습니다. 사용 기록에서 확인 후 재시도를 허용하세요.')
        attempt=1+c.execute("SELECT count(*) FROM calls WHERE job_id=? AND page_id=? AND stage=? AND state<>'not_sent'",(job['id'],page_id,stage)).fetchone()[0]
        meta = {'role': role, 'prompt_version': PROMPT_VERSION, 'image_count': len(images),
                'account_id': account, 'retry': attempt > 1, 'thinking': thinking}
        # The two required legacy columns keep existing databases readable.
        c.execute("""INSERT INTO calls(id,job_id,page_id,stage,cache_key,provider,model,state,
                      reserved,pricing,created,attempt,request_meta)
                      VALUES(?,?,?,?,?,'chatgpt',?,'reserved',0,'{}',?,?,?)""",
                  (cid,job['id'],page_id,stage,key,model,time.time(),attempt,dumps(meta)))
        gateway.cache_references(c,key,page_id,payload)
        c.execute('INSERT OR IGNORE INTO cache_refs SELECT ?,file_id FROM job_files WHERE job_id=?',(key,job['id']))
    try:
        available = any(m['id'] == model for m in pi.catalog())
        if not available:
            raise ValueError('선택한 Pi 구독 모델을 사용할 수 없습니다.')
    except Exception as exc:
        gateway.store.execute("UPDATE calls SET state='not_sent',error=? WHERE id=? AND sent_at IS NULL",
                              ('Pi 모델 목록을 확인할 수 없습니다.', cid))
        message = str(exc) if isinstance(exc, ValueError) else 'Pi 모델 목록을 확인할 수 없습니다.'
        raise RequestNotSent(message) from None

    from .classroom_agent import JobPages
    from .desk_pi import SubscriptionLimit
    pages = JobPages(gateway.store, job)
    gateway.mark_sent(cid, job['id'])
    try:
        answer, raw_usage = pi.generate(SYSTEM + '\n' + dumps(payload), schema, model, images,
                                        thinking, pages.cancelled, pages=pages)
    except SubscriptionLimit as exc:
        gateway.store.execute("UPDATE calls SET state='settled',error=? WHERE id=?", (str(exc), cid))
        gateway.store.check_job(job['id'])
        raise Blocked(str(exc)) from None
    except Exception:
        message = 'Pi 연결이 중단되어 요청 완료 여부를 확인하지 못했습니다.'
        gateway.store.execute("UPDATE calls SET state='unknown',error=? WHERE id=?", (message, cid))
        gateway.store.check_job(job['id'])
        raise Blocked(message) from None

    usage = None if not raw_usage else {'input': raw_usage.get('input_tokens', 0),
                                        'output': raw_usage.get('output_tokens', 0),
                                        'cached': raw_usage.get('cache_read', 0)}
    error = None
    try:
        result = json.loads(answer)
        validate(result, schema)
    except (ValueError, ValidationError, TypeError):
        error = 'Pi 응답이 요청한 JSON 형식과 일치하지 않습니다.'
    with gateway.store.connect(True) as c:
        c.execute("UPDATE calls SET state='settled',usage=?,raw_usage=?,error=? WHERE id=?",
                  (dumps(usage) if usage is not None else None, dumps(raw_usage) if raw_usage is not None else None, error, cid))
        if not error:
            c.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?)', (key,dumps(result),time.time()))
    if error:
        raise ProviderFailure(error)
    return result
