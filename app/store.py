import contextlib
import hashlib
import json
import os
import sqlite3
import time
import uuid
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else dumps(value).encode()).hexdigest()


def uid():
    return uuid.uuid4().hex


DEFAULTS = {
    "chatgpt_account_id": "pi-local-chatgpt", "provider": "chatgpt",
    "screen_model": "", "detail_model": "", "review_model": "", "subscription_task_models": {},
    "max_attempts": 3,
    "role_thinking": {"screen": "minimal", "detail": "low", "review": "low"},
    "review_policy": "selective", "retrieval_limit": 6, "transcript_char_limit": 6200,
}


# Older job fingerprints included these settings even though Pi never used them.
_RETIRED_SETTINGS = frozenset((
    'budget_enabled', 'budget_krw', 'prior_krw', 'prior_confirmed', 'prior_note',
    'safety_krw', 'fx_krw_per_usd', 'fx_basis', 'pricing', 'price_date', 'price_sources',
    'max_output_tokens', 'role_output_tokens',
))


def find_saved_job(conn, course_id, kind, instruction, config, fingerprint_for):
    fingerprint = fingerprint_for(config)
    row = conn.execute('SELECT id FROM jobs WHERE fingerprint=?', (fingerprint,)).fetchone()
    if row is None:
        # Rebuild the original hash with only the retired fields from that job.
        # Stored configs may also contain later checkpoint data, so direct equality is insufficient.
        for saved in conn.execute("""SELECT id,config,fingerprint FROM jobs WHERE course_id=? AND kind=?
                AND instruction=? AND status<>'deleted' AND json_type(config,'$.pricing') IS NOT NULL
                ORDER BY created DESC""", (course_id, kind, instruction)):
            cfg = json.loads(saved['config'])
            old_fields = {k: cfg[k] for k in _RETIRED_SETTINGS if k in cfg}
            if fingerprint_for({**config, **old_fields}) == saved['fingerprint']:
                return fingerprint, saved['id']
    return fingerprint, row['id'] if row else None


class Store:
    def __init__(self, path=None):
        self.asset_lock=threading.RLock()
        self.root = Path(path or os.environ.get("NOTES_DATA_DIR", ROOT / "data")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ("files", "renders", "exports"):
            (self.root / name).mkdir(exist_ok=True)
        self.db = self.root / "notes.sqlite3"
        with self.connect() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS courses(id TEXT PRIMARY KEY,name TEXT NOT NULL,position INTEGER NOT NULL,deleted INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,course_id TEXT NOT NULL,kind TEXT NOT NULL,name TEXT NOT NULL,sha TEXT NOT NULL,path TEXT NOT NULL,pdf TEXT,status TEXT NOT NULL,error TEXT,created REAL NOT NULL,UNIQUE(course_id,kind,sha));
            CREATE TABLE IF NOT EXISTS pages(id TEXT PRIMARY KEY,file_id TEXT NOT NULL,number INTEGER NOT NULL,width REAL,height REAL,title TEXT,chapter_auto TEXT,chapter_manual TEXT,visual_mode TEXT NOT NULL DEFAULT 'auto',data TEXT NOT NULL,UNIQUE(file_id,number));
            CREATE TABLE IF NOT EXISTS segments(id TEXT PRIMARY KEY,course_id TEXT NOT NULL,file_id TEXT NOT NULL,ordinal INTEGER NOT NULL,text TEXT NOT NULL,sha TEXT NOT NULL,source TEXT NOT NULL,UNIQUE(course_id,sha));
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,course_id TEXT NOT NULL,kind TEXT NOT NULL,fingerprint TEXT NOT NULL UNIQUE,status TEXT NOT NULL,config TEXT NOT NULL,instruction TEXT NOT NULL,created REAL NOT NULL,error TEXT);
            CREATE TABLE IF NOT EXISTS job_titles(job_id TEXT PRIMARY KEY,title TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS units(job_id TEXT NOT NULL,page_id TEXT NOT NULL,ordinal INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',stage TEXT NOT NULL DEFAULT 'prepare',error TEXT,notes TEXT,result TEXT,PRIMARY KEY(job_id,page_id));
            CREATE TABLE IF NOT EXISTS steps(job_id TEXT NOT NULL,page_id TEXT NOT NULL,stage TEXT NOT NULL,status TEXT NOT NULL,value TEXT,error TEXT,attempts INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(job_id,page_id,stage));
            CREATE TABLE IF NOT EXISTS study_analysis(page_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY,value TEXT NOT NULL,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS cache_hits(job_id TEXT,page_id TEXT,stage TEXT,key TEXT,created REAL);
            CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY,job_id TEXT,page_id TEXT,stage TEXT,cache_key TEXT,provider TEXT,model TEXT,state TEXT,reserved REAL NOT NULL,estimated REAL,usage TEXT,raw_usage TEXT,pricing TEXT NOT NULL,response_id TEXT,error TEXT,created REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS calls_key ON calls(cache_key);
            CREATE TABLE IF NOT EXISTS quiz_attempts(id TEXT PRIMARY KEY,job_id TEXT NOT NULL,question_id TEXT NOT NULL,request_id TEXT NOT NULL,answer TEXT NOT NULL,status TEXT NOT NULL,verdict TEXT,feedback TEXT,method TEXT,created REAL NOT NULL,grading_job_id TEXT,UNIQUE(job_id,question_id,request_id));
            CREATE INDEX IF NOT EXISTS quiz_attempt_job ON quiz_attempts(job_id,question_id);
            CREATE TABLE IF NOT EXISTS quiz_stars(job_id TEXT NOT NULL,question_id TEXT NOT NULL,created REAL NOT NULL,PRIMARY KEY(job_id,question_id));
            CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS segment_sources(segment_id TEXT,file_id TEXT,ordinal INTEGER,source TEXT,PRIMARY KEY(segment_id,file_id));
            CREATE TABLE IF NOT EXISTS job_files(job_id TEXT,file_id TEXT,kind TEXT,PRIMARY KEY(job_id,file_id));
            CREATE TABLE IF NOT EXISTS cache_refs(key TEXT,file_id TEXT,PRIMARY KEY(key,file_id));
            CREATE TABLE IF NOT EXISTS cache_inputs(key TEXT,file_id TEXT,PRIMARY KEY(key,file_id));
            CREATE TABLE IF NOT EXISTS file_deletions(file_id TEXT PRIMARY KEY,status TEXT NOT NULL,phase TEXT NOT NULL,manifest TEXT NOT NULL,error TEXT,created REAL NOT NULL,updated REAL NOT NULL);
            """)
            c.execute("INSERT OR IGNORE INTO settings VALUES(1,?)", (dumps(DEFAULTS),))
            if 'study_phase' not in {r[1] for r in c.execute('PRAGMA table_info(quiz_attempts)')}:
                c.execute("ALTER TABLE quiz_attempts ADD COLUMN study_phase TEXT NOT NULL DEFAULT 'unspecified'")
            columns = {r[1] for r in c.execute('PRAGMA table_info(calls)')}
            for name,definition in (('sent_at','REAL'),('attempt','INTEGER NOT NULL DEFAULT 1'),('request_meta',"TEXT NOT NULL DEFAULT '{}'")):
                if name not in columns:
                    c.execute(f'ALTER TABLE calls ADD COLUMN {name} {definition}')
                    if name=='sent_at':
                        # Older receipts cannot prove that a request was unsent.
                        c.execute('UPDATE calls SET sent_at=created')
            if 'page_snapshot' not in {r[1] for r in c.execute('PRAGMA table_info(units)')}:
                c.execute("ALTER TABLE units ADD COLUMN page_snapshot TEXT NOT NULL DEFAULT '{}'")
                for p in c.execute('SELECT p.id,p.file_id,p.number,p.title,p.width,p.height,f.name file_name FROM pages p JOIN files f ON f.id=p.file_id').fetchall():
                    c.execute('UPDATE units SET page_snapshot=? WHERE page_id=?',(dumps(dict(p)),p['id']))
            settings=json.loads(c.execute('SELECT value FROM settings WHERE id=1').fetchone()[0])
            # Migrate only the settings for new jobs. Saved job configurations are snapshots.
            current = {name: settings.get(name, default) for name, default in DEFAULTS.items()}
            if (settings.get('provider'), settings.get('chatgpt_account_id')) != ('chatgpt', DEFAULTS['chatgpt_account_id']):
                for name in ('provider', 'chatgpt_account_id', 'screen_model', 'detail_model', 'review_model', 'subscription_task_models'):
                    current[name] = DEFAULTS[name]
            if current != settings:
                c.execute('UPDATE settings SET value=? WHERE id=1', (dumps(current),))
            c.execute('INSERT OR IGNORE INTO segment_sources SELECT id,file_id,ordinal,source FROM segments')
            if not c.execute("SELECT 1 FROM app_meta WHERE key='dependency_migration_v2'").fetchone():
                segments={r['id']:r['file_id'] for r in c.execute('SELECT id,file_id FROM segments')}
                for job in c.execute('SELECT id,config FROM jobs').fetchall():
                    c.execute("INSERT OR IGNORE INTO job_files SELECT ?,p.file_id,'material' FROM units u JOIN pages p ON p.id=u.page_id WHERE u.job_id=?",(job['id'],job['id']))
                    for sid in json.loads(job['config']).get('segment_ids',[]):
                        if sid in segments:c.execute("INSERT OR IGNORE INTO job_files VALUES(?,?,'script')",(job['id'],segments[sid]))
                c.execute('INSERT OR IGNORE INTO cache_refs SELECT a.cache_key,p.file_id FROM calls a JOIN pages p ON p.id=a.page_id')
                c.execute('INSERT OR IGNORE INTO cache_refs SELECT a.key,p.file_id FROM cache_hits a JOIN pages p ON p.id=a.page_id')
                c.execute("INSERT OR IGNORE INTO cache_inputs SELECT a.cache_key,j.file_id FROM calls a JOIN job_files j ON j.job_id=a.job_id WHERE j.kind='script' AND a.stage IN ('align','generate','review','summary','examples')")
                c.execute("INSERT INTO app_meta VALUES('dependency_migration_v2','done')")

    @contextlib.contextmanager
    def connect(self, immediate=False):
        c = sqlite3.connect(self.db, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout=30000")
        try:
            if immediate:
                c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def all(self, sql, args=()):
        with self.connect() as c:
            return [dict(x) for x in c.execute(sql, args)]

    def one(self, sql, args=()):
        rows = self.all(sql, args)
        return rows[0] if rows else None

    def execute(self, sql, args=()):
        with self.connect(True) as c:
            c.execute(sql, args)

    def settings(self):
        return json.loads(self.one("SELECT value FROM settings WHERE id=1")["value"])

    def request_count(self, job_id=None):
        query = "SELECT COUNT(*) n FROM calls WHERE state <> 'not_sent'"
        if job_id is None:
            return self.one(query + " AND provider='chatgpt'")['n']
        return self.one(query + " AND job_id=?", (job_id,))['n']

    def recover(self):
        with self.connect(True) as c:
            c.execute("UPDATE quiz_attempts SET status='error',feedback='서버가 중단되어 채점을 완료하지 못했습니다. 오답으로 기록하지 않았습니다.' WHERE status='pending'")
            c.execute("UPDATE calls SET state='auth_rejected' WHERE state='unknown' AND error IN ('API HTTP 401','API HTTP 403')")
            c.execute("UPDATE calls SET state='not_sent',error='전송 전에 중단됨: 예약 해제' WHERE state='reserved' AND sent_at IS NULL")
            c.execute("UPDATE calls SET state='unknown',error='서버 중단: 응답 완료 여부 확인 필요' WHERE state='reserved'")
            c.execute("UPDATE files SET status='pending',error='저장된 원본에서 추출 재개' WHERE status='processing'")
            c.execute("UPDATE files SET status='failed',error='원본 저장 중 중단됨. 같은 파일을 다시 업로드하세요.' WHERE status='storing'")
            c.execute("UPDATE steps SET status='interrupted',error='서버 중단 후 재개 가능' WHERE status='running'")
            c.execute("UPDATE units SET status='pending',error=NULL WHERE status='running'")
            c.execute("UPDATE jobs SET status='queued',error='저장 지점부터 재개' WHERE status='running'")
            c.execute("UPDATE jobs SET status='cancelled',error=NULL WHERE status='cancelling'")
            c.execute("UPDATE jobs SET status='paused',error='B 기능이 제거되어 실행하지 않습니다.' WHERE kind='study' AND status IN ('queued','running')")
            c.execute("UPDATE units SET status='cancelled' WHERE job_id IN (SELECT id FROM jobs WHERE status='cancelled') AND status IN ('pending','running','failed')")
            c.execute("UPDATE file_deletions SET status='pending' WHERE status='running'")

    def check_job(self, job_id):
        from .control import check_job
        with self.connect() as c:check_job(c,job_id)
