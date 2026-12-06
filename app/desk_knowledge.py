"""Source-backed concept bookmarks and independently inspectable retrieval."""
import re,json
from .answer_sources import pool,retrieve

def search(store,q,scope=''):
    if client := getattr(store,'classroom_client',None):
        return client.call('search',q=q,cid=scope)
    if not isinstance(q,str) or not 1<=len(q.strip())<=3000:raise ValueError('검색어를 입력하세요.')
    courses=store.all('SELECT id,name FROM courses WHERE deleted=0 AND (?=\'\' OR id=?)',(scope,scope));rows=[dict(r,course=c['name']) for c in courses for r in pool(store,c['id'])];return retrieve(store,None,[q],rows=rows,per_kind=3,max_chars=10000)
