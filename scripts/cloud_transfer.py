"""Move this single-user app and its SQLite/files to a private Linux server.

The bundle deliberately excludes .env, backups, logs and local test data.
Never publish the output to a source repository or a public download.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import zipfile


ROOT=Path(__file__).resolve().parents[1]
CODE_FILES=('run.py','requirements.txt','deploy/README.md','deploy/lecture-notes.service','deploy/Caddyfile')
CODE_DIRS=('app','static','scripts')
EXCLUDED_NAMES={'__pycache__','.pytest_cache','notes.sqlite3-wal','notes.sqlite3-shm','worker.lock'}


def sha(data):return hashlib.sha256(data).hexdigest()


def safe_relative(name):
    p=Path(name)
    if not name or p.is_absolute() or any(x in ('','.', '..') for x in p.parts) or '\\' in name or ':' in name:
        raise ValueError('압축 파일에 허용되지 않는 경로가 있습니다.')
    return p


def inventory(data_root,connection):
    rows=connection.execute('SELECT id,path,pdf,status FROM files').fetchall()
    mapping={}
    for fid,path,pdf,status in rows:
        mapped={}
        for kind,value in (('path',path),('pdf',pdf)):
            if not value:continue
            original=Path(value).resolve()
            if not original.is_relative_to(data_root) or not original.is_file():
                raise ValueError('자료 경로가 저장소 밖을 가리키거나 파일이 없습니다.')
            mapped[kind]=original.relative_to(data_root).as_posix()
        mapping[fid]=mapped
    return mapping


def export_bundle(data_root,out):
    data_root=Path(data_root).resolve();out=Path(out).resolve()
    if out.is_relative_to(data_root) or out.is_relative_to(ROOT/'backups'):
        raise ValueError('저장소나 기존 백업 안에는 전송 파일을 만들 수 없습니다.')
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='notes-cloud-') as temp:
        snapshot=Path(temp)/'notes.sqlite3'
        with closing(sqlite3.connect(data_root/'notes.sqlite3')) as source,closing(sqlite3.connect(snapshot)) as target:source.backup(target)
        with closing(sqlite3.connect(snapshot)) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('데이터베이스 검사에 실패했습니다.')
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','cancelling') LIMIT 1").fetchone():
                raise ValueError('작업이 끝난 뒤 다시 전송 파일을 만들어 주세요.')
            if db.execute("SELECT 1 FROM quiz_attempts WHERE status='pending' LIMIT 1").fetchone():
                raise ValueError('퀴즈 채점이 끝난 뒤 다시 전송 파일을 만들어 주세요.')
            if db.execute("SELECT 1 FROM file_deletions WHERE status IN ('pending','running') LIMIT 1").fetchone():
                raise ValueError('자료 삭제가 끝난 뒤 다시 전송 파일을 만들어 주세요.')
            for table in ('auth_sessions','auth_attempts'):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    db.execute('DELETE FROM '+table)
            db.commit()
            db.execute('VACUUM')
            mapping=inventory(data_root,db)
            counts={name:db.execute('SELECT COUNT(*) FROM '+name).fetchone()[0] for name in ('courses','files','pages','jobs','quiz_attempts','calls')}
        files={'portable-data/notes.sqlite3':snapshot}
        for p in data_root.rglob('*'):
            if p.is_file() and p.name not in EXCLUDED_NAMES|{'notes.sqlite3'}:files['portable-data/'+p.relative_to(data_root).as_posix()]=p
        for p in CODE_FILES:files[p]=ROOT/p
        for folder in CODE_DIRS:
            for p in (ROOT/folder).rglob('*'):
                if p.is_file() and not any(x in EXCLUDED_NAMES for x in p.parts):files[p.relative_to(ROOT).as_posix()]=p
        manifest={'version':1,'created':time.time(),'counts':counts,'paths':mapping,'entries':{},
                  'note':'Private transfer. No .env or API keys included. Restore only into an empty data directory.'}
        pending=out.with_name(out.name+'.partial')
        try:
            with zipfile.ZipFile(pending,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
                for name,p in sorted(files.items()):
                    safe_relative(name)
                    data=p.read_bytes();manifest['entries'][name]=sha(data);z.writestr(name,data)
                z.writestr('transfer-manifest.json',json.dumps(manifest,ensure_ascii=False,separators=(',',':')))
            with zipfile.ZipFile(pending) as z:
                if z.testzip():raise ValueError('압축 파일 검증에 실패했습니다.')
                for name,expected in manifest['entries'].items():
                    if sha(z.read(name))!=expected:raise ValueError('전송 파일 해시가 맞지 않습니다.')
            pending.replace(out)
        finally:
            pending.unlink(missing_ok=True)
    return {'bundle':str(out),'bytes':out.stat().st_size,'counts':counts,'files':len(files)}


def restore_bundle(bundle,target):
    target=Path(target).resolve();bundle=Path(bundle).resolve()
    if target.exists() and any(target.iterdir()):raise ValueError('복원할 data 폴더가 비어 있어야 합니다.')
    with zipfile.ZipFile(bundle) as z:
        m=json.loads(z.read('transfer-manifest.json'))
        if m.get('version')!=1 or set(z.namelist())!=set(m['entries'])|{'transfer-manifest.json'}:
            raise ValueError('전송 파일 구성이 올바르지 않습니다.')
        names=[n for n in m['entries'] if n.startswith('portable-data/')]
        for name in m['entries']:safe_relative(name)
        # Verify the entire archive before writing any restored user data.
        for name,expected in m['entries'].items():
            if sha(z.read(name))!=expected:raise ValueError('전송 파일 해시가 맞지 않습니다.')
        target.mkdir(parents=True,exist_ok=True)
        for name in names:
            rel=safe_relative(name.removeprefix('portable-data/'))
            destination=(target/rel).resolve()
            if not destination.is_relative_to(target):raise ValueError('자료 경로가 저장소 밖을 가리킵니다.')
            destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(z.read(name))
    dbpath=target/'notes.sqlite3'
    with closing(sqlite3.connect(dbpath)) as db:
        before={r[0] for r in db.execute('SELECT id FROM files')}
        if before!=set(m['paths']):raise ValueError('파일 목록과 경로 기록이 다릅니다.')
        for fid,paths in m['paths'].items():
            values={}
            for kind,rel in paths.items():
                if kind not in ('path','pdf'):raise ValueError('알 수 없는 자료 경로입니다.')
                dest=(target/safe_relative(rel)).resolve()
                if not dest.is_relative_to(target) or not dest.is_file():raise ValueError('복원된 자료를 찾을 수 없습니다.')
                values[kind]=str(dest)
            if values:
                assignments=','.join(k+'=?' for k in values)
                db.execute('UPDATE files SET '+assignments+' WHERE id=?',(*values.values(),fid))
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('복원된 DB 검사에 실패했습니다.')
        db.commit()
    return {'data':str(target),'counts':m['counts'],'files':len(names)}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='command',required=True)
    ex=sub.add_parser('export');ex.add_argument('--data',type=Path,default=ROOT/'data');ex.add_argument('--out',type=Path,required=True)
    imp=sub.add_parser('restore');imp.add_argument('--bundle',type=Path,required=True);imp.add_argument('--target',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(export_bundle(args.data,args.out) if args.command=='export' else restore_bundle(args.bundle,args.target),ensure_ascii=False))
