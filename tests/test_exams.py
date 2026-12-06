import io,json
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from test_improvements import owned,delete
from test_questions import completed_base
from app.main import create_app
from app.engine import Pipeline
from app.exams import profile
from app.questions import settings
from app.lifecycle import resume_job
from app.providers import Blocked


class ExamGateway:
    def __init__(self):self.sent=[];self.block=False
    def call(self,job,pid,stage,schema,payload,images=(),role='detail'):
        self.sent.append((schema,payload,len(images)))
        if self.block:self.block=False;raise Blocked('temporary interruption')
        if schema=='exam_types':
            return {'types':[{'format':'빈칸형','description':'문장 속 용어를 채운다.','example':'Fill in the blank','source_page_id':payload['sources'][0]['page_id']},
                             {'format':'서술형','description':'이유를 설명한다.','example':'Explain why','source_page_id':payload['sources'][0]['page_id']}], 'uncertainties':[]}
        assert schema=='formatted_questions'
        return {'questions':[{'mode':payload['mode'],'format':f,'question':f'문항 {len(self.sent)}-{i}',
             'answer':'답','explanation':'근거 설명','source_page_ids':[payload['sources'][0]['page_id']]}
             for i,f in enumerate(payload['format_plan'])]}


def upload(client,c,name,data):
    r=client.post(f'/api/courses/{c}/upload/exam',files={'file':(name,data)},headers={'X-Notes-Client':'local'})
    assert r.status_code==200,r.text
    return r.json()['id']


def test_upload_analyze_select_formats_scope_and_delete(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=ExamGateway();p=Pipeline(s,g)
    before=s.one('SELECT COUNT(*) n FROM segments')['n']
    with TestClient(create_app(s,False)) as client:
        fid=upload(client,c,'past-exam.txt',b'1. Fill in the blank: (   ).\n2. Explain why.')
        while p.tick():pass
        d=client.get('/api/courses/'+c).json()
        assert len(d['pages'])==len(ps) # Exam pages must not enter lecture selection.
        assert s.one('SELECT COUNT(*) n FROM segments')['n']==before
        assert {t['format'] for t in d['exam_profile']['types']}=={'빈칸형','서술형'}
        assert len(g.sent)==1
        assert upload(client,c,'same.txt',b'1. Fill in the blank: (   ).\n2. Explain why.')==fid
        assert not p.tick() # Upload dedup never bills again.
        jid=p.create_job(c,[ps[0]['id']],'examples','추가 요청',base,
            {'mode':'reasoning','count':7,'formats':['빈칸형','서술형'],'custom_format':'표 해석형'})
        while p.tick():pass
        qs=[q for u in s.all('SELECT result FROM units WHERE job_id=?',(jid,)) for q in json.loads(u['result'])['questions']]
        assert [q['format'] for q in qs]==['빈칸형','서술형','표 해석형','빈칸형','서술형','표 해석형','빈칸형']
        payloads=[payload for schema,payload,_ in g.sent if schema=='formatted_questions']
        assert all(x['exam_patterns'] and {z['page_id'] for z in x['sources']}=={ps[0]['id']} for x in payloads)
        assert client.get('/api/jobs/'+jid).json()['job']['exam_reference_names']==['past-exam.txt']
        delete(s,fid)
        assert profile(s,c)['types']==[]
        after=[q for u in s.all('SELECT result FROM units WHERE job_id=?',(jid,)) for q in json.loads(u['result'])['questions']]
        assert after==qs
        assert s.one('SELECT COUNT(*) n FROM segments')['n']==before


def test_photo_analysis_and_explicit_resume(owned):
    s,c,ps=owned;completed_base(s,c,ps);g=ExamGateway();g.block=True;p=Pipeline(s,g)
    data=io.BytesIO();Image.new('RGB',(600,800),'white').save(data,format='PNG')
    with TestClient(create_app(s,False)) as client:fid=upload(client,c,'scan.png',data.getvalue())
    while p.tick():pass
    j=profile(s,c)['files'][0]['analysis'];assert j['status']=='blocked'
    assert g.sent[0][2]==1
    resume_job(s,j['id'])
    while p.tick():pass
    assert profile(s,c)['files'][0]['analysis']['status']=='complete'
    assert s.one('SELECT pdf FROM files WHERE id=?',(fid,))['pdf'].endswith('.pdf')


def test_no_exam_and_custom_format_validation(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=ExamGateway();p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'examples','',base,
        {'mode':'recall','count':2,'formats':[],'custom_format':'OX형'})
    while p.tick():pass
    assert g.sent[0][1]['exam_patterns']==[]
    assert all(q['format']=='OX형' for q in json.loads(s.one('SELECT result FROM units WHERE job_id=?',(jid,))['result'])['questions'])
    for value in ({'formats':[]},{'formats':['invalid']},{'formats':['빈칸형','서술형'],'count':1},{'custom_format':'x'*101}):
        with pytest.raises(ValueError):settings({'mode':'recall','count':2,**value})
