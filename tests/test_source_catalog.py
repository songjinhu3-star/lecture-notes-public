import pymupdf
import pytest
from app import workbook_sources
from app.store import Store

def test_course_catalog_counts_zero_indexed_pages_and_blocks_other_courses(tmp_path):
    store = Store(tmp_path)
    for cid in ('c1', 'c2'):
        store.execute('INSERT INTO courses VALUES(?,?,0,0)', (cid, cid))
        fname = cid+'.pdf'
        path = store.root/'files'/fname
        with pymupdf.open() as doc:
            for page in ('one', 'two'):
                doc.new_page().insert_text((60, 80), page)
            doc.save(path)
        store.execute("INSERT INTO files(id,course_id,kind,name,sha,path,pdf,status,created) "
                      "VALUES(?,?,'material',?,?,?,?,'ready',0)",
                      (cid, cid, fname, cid, str(path), str(path)))
        for index in range(2):
            store.execute('INSERT INTO pages(id,file_id,number,data) VALUES(?,?,?,?)',
                          (f'{cid}-{index}', cid, index, '{}'))
    assert workbook_sources.catalog(store, ['c1'])['c1']['total'] == 2
    data, images = workbook_sources.read(store,['c1'],'c1',2,2)
    assert data['parts'][0]['text'].strip() == 'two'
    assert images
    with pytest.raises(ValueError):
        workbook_sources.read(store,['c1'],'c2',1,1)
