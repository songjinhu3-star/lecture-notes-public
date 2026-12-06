import json
import pytest
from test_improvements import owned
from app.ai_chat import StudyChat,ChatInterrupted
from app.chat_files import read,inventory
from app.chat_attachments import folder,save_upload
from app.store import uid


def request(fid,source='course',kind='read_file',start=1,end=1,query=''):
    return dict(type=kind,source=source,file_id=fid,start=start,end=end,query=query)


def test_original_pdf_images_search_and_scope(owned):
    s,c,pages=owned;StudyChat(s);fid=pages[0]['file_id']
    result,images=read(s,c,request(fid))
    assert result['total']==1 and result['parts'][0]['number']==1
    assert 'Lecture' in result['parts'][0]['text'] and images[0].startswith(b'\x89PNG')
    result,images=read(s,c,request(fid,kind='search_file',query='Testing'))
    assert result['parts'][0]['number']==1 and result['next_start'] is None and not images
    other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'Other'))
    assert not inventory(s,other)
    with pytest.raises(ValueError):read(s,other,request(fid))
    with pytest.raises(ValueError):read(s,c,request('../.env'))
    with pytest.raises(ValueError):read(s,c,request(fid,end=5))
    s.execute("UPDATE files SET pdf=? WHERE id=?",(str(s.root/'notes.sqlite3'),fid))
    with pytest.raises(ValueError):read(s,c,request(fid))


def test_full_attachment_beyond_excerpt_and_unsent_not_readable(owned):
    s,c,_=owned;chat=StudyChat(s);aid=uid();target=folder(s,aid);target.mkdir(parents=True)
    text='x'*64000+'AFTER_CACHE_CONTENT';(target/'original').write_text(text,encoding='utf-8')
    save_upload(s,c,aid,'long.txt',len(text))
    assert not any(f['id']==aid for f in inventory(s,c))
    with pytest.raises(ValueError):read(s,c,request(aid,'attachment'))
    chat.submit(c,{'question':'read','request_id':'full-original','attachment_ids':[aid]})
    result,_=read(s,c,request(aid,'attachment','search_file',query='AFTER_CACHE_CONTENT'))
    assert result['total']==17 and result['parts'][0]['number']==17
    result,_=read(s,c,request(aid,'attachment',start=17,end=17))
    assert result['parts'][0]['text']=='AFTER_CACHE_CONTENT'
    s.execute('UPDATE courses SET deleted=1 WHERE id=?',(c,))
    with pytest.raises(ValueError):read(s,c,request(aid,'attachment'))


def test_read_loop_feeds_original_image_and_preserves_usage_receipts(owned):
    s,c,pages=owned;fid=pages[0]['file_id'];calls=[]
    def runner(*args):
        calls.append(args)
        if len(calls)==1:
            assert 'file_access' in args[0]
            return json.dumps({'answer':'읽는 중','actions':[request(fid)]}),{'input_tokens':7,'output_tokens':2}
        assert 'file_results' in args[0] and 'Lecture' in args[0] and 'image_number' in args[0]
        assert args[2][0].startswith(b'\x89PNG')
        return json.dumps({'answer':'원본 확인 완료','actions':[]}),{'input_tokens':9,'output_tokens':3}
    chat=StudyChat(s,runner);chat.submit(c,{'question':'원본 읽어줘','request_id':'read-loop-test'});chat.tick()
    m=chat.messages(c)['messages'][0]
    assert m['status']=='complete' and m['answer']=='원본 확인 완료' and len(calls)==2
    assert m['usage']=={'input_tokens':16,'output_tokens':5}
    assert m['context_meta']['file_reads'][0]['numbers']==[1] and not m['actions']


def test_read_limit_and_interrupted_followup_never_retries(owned):
    s,c,pages=owned;fid=pages[0]['file_id'];calls=[]
    def repeated(*args):
        calls.append(args);return json.dumps({'answer':'read','actions':[request(fid)]}),{}
    chat=StudyChat(s,repeated);chat.submit(c,{'question':'read','request_id':'limited-read'});chat.tick()
    m=chat.messages(c)['messages'][-1]
    assert len(calls)==4 and m['status']=='complete' and not m['actions']
    assert len(m['context_meta']['file_reads'])==3 and not chat.tick()
    calls.clear()
    def interrupted(*args):
        if calls:raise ChatInterrupted()
        return repeated(*args)
    chat.runner=interrupted;chat.submit(c,{'question':'again','request_id':'interrupt-reading'});chat.tick()
    assert chat.messages(c)['messages'][-1]['status']=='interrupted' and not chat.tick()


def test_invalid_read_returned_as_data_without_mutating(owned):
    s,c,_=owned;calls=[]
    def runner(*args):
        calls.append(args)
        if len(calls)==1:return json.dumps({'answer':'read','actions':[request('not-my-file')]}),{}
        assert 'error' in args[0]
        return json.dumps({'answer':'파일을 찾지 못했습니다.','actions':[]}),{}
    chat=StudyChat(s,runner);chat.submit(c,{'question':'read','request_id':'invalid-read'});chat.tick()
    m=chat.messages(c)['messages'][0]
    assert m['status']=='complete' and m['context_meta']['file_reads'][0]['status']=='failed'
    assert not m['actions']
