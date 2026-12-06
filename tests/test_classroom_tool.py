import base64
import json
import pymupdf
import pytest
from fastapi.testclient import TestClient
from app.classroom_agent import JobPages
from app.classroom_tool import ClassroomTool
from app.desk_pi import WorkbookToolError
from app.main import create_app
from app.store import Store

def test_one_classroom_for_agent_and_ui(tmp_path):
    store=Store(tmp_path)
    app=create_app(store,run_worker=False)
    with pymupdf.open() as pdf:
        for number in (1,2):
            pdf.new_page().insert_text((45,70),f'Lecture source page number {number}.')
        raw=pdf.tobytes()
    files=[{'name':'slides.pdf','data':base64.b64encode(raw).decode()}]
    with TestClient(app,headers={'X-Notes-Client':'local'}) as client:
        course=client.post('/api/courses',json={'name':'math'}).json()
        cid=course['id']
        root='/api/courses/'+cid
        scope=[{'id':cid,'name':'math'}]
        tool=ClassroomTool(store,(),{cid:'math'},files,None,lambda:False,lambda _:None)
        saved=tool({'op':'save','attachment':1,'kind':'material'})
        duplicate=client.post(root+'/upload/material',files={'file':('slides.pdf',raw)}).json()
        assert duplicate=={'id':saved['id'],'duplicate':True}
        assert app.state.pipeline.tick()
        assert tool({'op':'wait_file','file':saved['id']})['status']=='ready'
        for kind in ('notes','summary','examples'):
            args={'op':'create','kind':kind,'ranges':[{'file_id':saved['id'],'start':2,'end':2}]}
            jid=tool(args)['job_id']
            assert tool(args)['job_id']==jid
            assert client.get('/api/jobs/'+jid).json()['units'][0]['number']==1
            pages=JobPages(store,store.one('SELECT * FROM jobs WHERE id=?',(jid,)))
            assert json.loads(pages('job_pages',{'op':'list'},None)[0]['text'])[0]['original']==2
            assert pages('job_pages',{'op':'read','page':1},None)[1]['type']=='image'
            with pytest.raises(WorkbookToolError):
                pages('job_pages',{'op':'read','page':2},None)
        assert len(client.get(root).json()['jobs'])==3
