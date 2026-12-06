import json
from pathlib import Path
import sqlite3
import zipfile

import pytest
from test_improvements import owned
from app.store import Store
from app.main import create_app
from scripts.cloud_transfer import export_bundle,restore_bundle


def test_portable_private_bundle_restores_files_and_records(owned,tmp_path):
    s,course,pages=owned
    from app.auth import Auth
    Auth(s)
    s.execute('INSERT INTO auth_sessions VALUES(?,?,?)',('private-session',9999999999,'v1'))
    s.execute('INSERT INTO auth_attempts VALUES(?,?)',('private-client',123))
    bundle=tmp_path/'transfer.zip';out=export_bundle(s.root,bundle)
    assert out['counts']['files']==3
    with zipfile.ZipFile(bundle) as z:
        names=z.namelist()
        assert 'app/quiz.py' in names and 'static/manifest.json' in names
        assert 'portable-data/notes.sqlite3' in names
        assert '.env' not in names and not any(n.startswith('backups/') for n in names)
        m=json.loads(z.read('transfer-manifest.json'))
        assert len(m['paths'])==3
    target=tmp_path/'new-server'/'data';restore_bundle(bundle,target)
    recovered=Store(target)
    assert not recovered.all('SELECT * FROM auth_sessions')
    assert not recovered.all('SELECT * FROM auth_attempts')
    assert s.one('SELECT token FROM auth_sessions')['token']=='private-session'
    assert len(recovered.all('SELECT * FROM pages'))==len(pages)
    assert all(Path(f['path']).is_file() for f in recovered.all("SELECT path FROM files WHERE status='ready'"))
    with pytest.raises(ValueError):restore_bundle(bundle,target)
    with pytest.raises(ValueError):export_bundle(s.root,s.root/'transfer.zip')


def test_bundle_refuses_busy_or_broken_material(owned,tmp_path):
    s,course,pages=owned
    j=s.one('SELECT id FROM jobs')
    if not j:
        from test_improvements import job
        j=job(s,course,[pages[0]])
    with pytest.raises(ValueError):export_bundle(s.root,tmp_path/'busy.zip')
    s.execute("UPDATE jobs SET status='complete'")
    f=s.one("SELECT id FROM files WHERE kind='material'")
    s.execute('UPDATE files SET path=? WHERE id=?',(str(tmp_path/'outside.pdf'),f['id']))
    with pytest.raises(ValueError):export_bundle(s.root,tmp_path/'broken.zip')


