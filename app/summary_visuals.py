"""Read original slide graphics and retain only source-backed notebook figures."""
import json
import math
from .providers import SCHEMAS,obj,arr,STR
from .documents import crop_png
from .store import digest

BOX={'type':'array','items':{'type':'number','minimum':0,'maximum':1},'minItems':4,'maxItems':4}
SCHEMAS['notebook_visual']=obj(reading=STR,figures={'type':'array','maxItems':3,'items':obj(bbox=BOX,description=STR)})


def box(value):
    if not isinstance(value,list) or len(value)!=4 or any(type(n) not in (int,float) or not math.isfinite(n) or not 0<=n<=1 for n in value):
        raise ValueError('요약 그림의 원본 영역이 올바르지 않습니다.')
    if value[2]-value[0]<.03 or value[3]-value[1]<.03:raise ValueError('요약 그림 영역이 너무 작습니다.')
    return value


def collect(pipeline,job,pid,pages,cards):
    figures=[]
    cfg=json.loads(job['config'])
    for page,card in zip(pages,cards):
        data=json.loads(page['data']);mode=cfg.get('page_options',{}).get(page['id'],{}).get('visual_mode',page['visual_mode'])
        if mode=='exclude':continue
        if mode!='include' and not data.get('visuals') and not data.get('scan'):continue
        def analyze():
            source=pipeline.store.one("SELECT pdf FROM files WHERE id=? AND status='ready'",(page['file_id'],))
            if not source:raise ValueError('시각자료 원본을 찾을 수 없습니다.')
            image=crop_png(source['pdf'],page['number'],max_side=1900)
            value=pipeline.gateway.call(job,pid,'notebook:visual:'+page['id'],'notebook_visual',{
                'version':'notebook-visual.1','source':card,'instruction':job['instruction'],
                'task':'원본 슬라이드 이미지를 읽어 복습용 요약의 시각 근거를 추출한다. reading에 그래프의 축·범례·조건·경향, 도표의 관계·단계, 그림의 학습 의미를 정확히 정리한다. '
                '스캔이면 본문도 읽는다. 보이지 않거나 판독 불가능한 값은 추측하지 말고 한계를 밝힌다. 외부 지식으로 보충하지 않는다. '
                'figures에는 복습할 때 실제 그림을 함께 보아야 이해되는 그래프·도식·사진·표만 최대 3개 고른다. 장식·로고·본문 전체·제목은 제외한다. 없으면 빈 배열. '
                '각 bbox는 첨부 전체 이미지 기준 [왼쪽,위,오른쪽,아래] 0~1 좌표다. 축 이름·범례·필요한 주석을 잘라내지 않고 그림 전체를 포함한다. description은 그림의 의미와 주의할 조건을 간결하게 설명한다.'
            },images=[image])
            if not isinstance(value.get('reading'),str) or not isinstance(value.get('figures'),list) or len(value['figures'])>3:raise ValueError('시각자료 분석 형식을 확인할 수 없습니다.')
            for figure in value['figures']:
                box(figure['bbox'])
                if not figure['description'].strip():raise ValueError('그림 설명이 비어 있습니다.')
            return value
        value=pipeline.step(job,pid,'notebook:visual:'+page['id'],analyze)
        card['visual_reading']=value['reading']
        for item in value['figures']:
            bbox=box(item['bbox'])
            figures.append({'figure_id':digest([page['id'],bbox])[:24],'page_id':page['id'],'file_id':page['file_id'],
                'file_name':page['file_name'],'page_number':page['number']+1,'bbox':bbox,'description':item['description']})
    return figures


def selected(sheet,candidates):
    lookup={f['figure_id']:f for f in candidates};out=[];seen=set()
    values=sheet.get('figures',[])
    if not isinstance(values,list) or len(values)>2:raise ValueError('요약 한 단위에는 핵심 그림을 최대 2개 넣을 수 있습니다.')
    for f in values:
        fid=f.get('figure_id')
        if fid not in lookup or fid in seen or not isinstance(f.get('caption'),str) or not f['caption'].strip():raise ValueError('요약 그림의 출처나 설명이 올바르지 않습니다.')
        item=lookup[fid]
        if item['page_id'] not in sheet['source_page_ids']:raise ValueError('그림 출처가 요약 근거에서 빠졌습니다.')
        out.append({**item,'caption':f['caption']});seen.add(fid)
    return out


def render(store,figure,cid):
    page=store.one("SELECT p.number,f.pdf FROM pages p JOIN files f ON f.id=p.file_id JOIN courses c ON c.id=f.course_id WHERE p.id=? AND f.id=? AND f.course_id=? AND c.deleted=0 AND f.status='ready'",(figure['page_id'],figure['file_id'],cid))
    if not page:raise ValueError('그림 원본이 삭제되었거나 사용할 수 없습니다.')
    return crop_png(page['pdf'],page['number'],box(figure['bbox']),max_side=1600,context=False)


def find(store,jid,fid):
    job=store.one("SELECT course_id FROM jobs WHERE id=? AND kind='summary' AND status<>'deleted'",(jid,))
    if not job:raise ValueError('요약을 찾을 수 없습니다.')
    for u in store.all("SELECT result FROM units WHERE job_id=? AND status<>'deleted' AND result IS NOT NULL",(jid,)):
        r=json.loads(u['result'])
        for f in r.get('notebook',{}).get('figures',[]):
            if f['figure_id']==fid and f['page_id'] in r.get('input_page_ids',[]):return render(store,f,job['course_id'])
    raise ValueError('이 요약에 포함된 그림이 아닙니다.')
