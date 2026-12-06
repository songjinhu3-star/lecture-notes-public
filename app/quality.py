"""Deterministic grounding checks; semantic uncertainty is never a success."""
import re
from difflib import SequenceMatcher
from .documents import anchor_boxes
from .visuals import area

def compact(text):return re.sub(r'\s+','',text).lower()

def concept(text):
    text=compact(text)
    for a,b in (('테스트','테스팅'),('testing','테스팅'),('maintenance','유지보수')):text=text.replace(a,b)
    return text

def region_meta(data,anchor):
    r=next((r for r in data['lines']+data['visuals']+data.get('elements',[]) if r['id']==anchor['region_id']),None)
    if not r:return {'id':anchor['region_id'],'missing':True}
    label=r.get('label',r.get('text',''))
    first=next((x for x in data['lines'] if x['bbox'][1]<.18),None)
    return {'id':r['id'],'kind':r['kind'],'label':label,'quote':anchor['quote'],'bbox':r['bbox'],'is_title':bool(first and r['id']==first['id']),'confidence':r.get('confidence',1),'uncertain':r.get('uncertain',''),'parent_id':r.get('parent_id')}

def precise_candidate(data,n):
    requested=concept(n.get('target_label',''))
    if not requested:return None
    candidates=[]
    for r in data['lines']+data.get('elements',[]):
        label=r.get('label',r.get('text',''))
        if requested and concept(label)==requested and r.get('confidence',1)>=.85 and not r.get('uncertain'):
            candidates.append(r)
    return candidates[0] if len(candidates)==1 else None

def validate_notes(data,proposed,matched):
    source={s['id']:s for s in matched};seen=[];notes=[]
    for note in proposed:
        n=dict(note);n.setdefault('concerns',[]);n.setdefault('scope','element');n.setdefault('target_label','')
        issues=[];boxes=[];risk=[]
        chosen=[region_meta(data,a) for a in n['anchors']]
        coarse=any(a.get('is_title') or area(a.get('bbox',[0,0,1,1]))>.15 for a in chosen)
        replacement=precise_candidate(data,n)
        if n['scope']=='element' and coarse and replacement:
            previous=n['anchors'];n['anchors']=[{'region_id':replacement['id'],'quote':replacement.get('label',replacement.get('text','')),'occurrence':0}]
            n['anchor_correction']={'from':previous,'reason':'설명 대상과 정확히 같은 이름의 내부 요소로 연결'}
            risk.append('제목/전체 그림에서 내부 요소로 위치 수정')
        if not n['anchors']:issues.append('표시 위치 없음')
        chosen=[region_meta(data,a) for a in n['anchors']]
        for a,meta in zip(n['anchors'],chosen):
            try:boxes.extend(anchor_boxes(data,a))
            except ValueError as e:issues.append(str(e))
            if meta.get('kind')=='visual_element':risk.append('시각적으로 찾은 요소 위치 확인')
            if n['scope']=='element' and (meta.get('is_title') or area(meta.get('bbox',[0,0,1,1]))>.15):
                issues.append('특정 요소 설명을 제목 또는 큰 전체 영역에 연결함')
            if n['scope']=='whole' and (meta.get('is_title') or area(meta.get('bbox',[0,0,0,0]))>.15):risk.append('전체 과정 설명에 해당하는지 확인')
            label=concept(meta.get('label',''));target=concept(n.get('target_label',''))
            if target and label and target not in label and label not in target:risk.append('설명 대상과 강조 요소 이름 불일치')
        if n['source']=='lecture':
            segment=source.get(n['segment_id'])
            if not segment or not n['evidence'] or n['evidence'] not in segment['text']:issues.append('강의 근거 인용 또는 연결 구간 불일치')
            else:
                n.update(source_file_id=segment['file_id'],source_location=segment['source'])
                outside=segment['text'].replace(n['evidence'],'')
                if re.search(r'않|아니|경우|제외|예외|단,|unless|except|\bnot\b',outside,re.I):risk.append('인용 밖 조건·예외 문맥 확인')
        elif n.get('segment_id') or n.get('evidence'):issues.append('AI 보충에 강의 출처가 혼재함')
        text=compact(n['text'])
        if not text or text in compact(data['text']):issues.append('원문 반복 또는 빈 설명')
        if any(text==old or (len(text)>25 and SequenceMatcher(None,text,old).ratio()>.92) for old in seen):issues.append('같은 페이지의 중복 설명')
        seen.append(text)
        if len(n['text'])>350:issues.append('필기가 너무 깁니다. 핵심 조건을 유지하며 줄여야 함')
        if n['concerns']:risk.extend(n['concerns'])
        n.update(boxes=boxes if not issues else [],issues=list(dict.fromkeys(issues)),review_reasons=list(dict.fromkeys(risk)),anchor_details=chosen,status='rejected' if issues else 'draft')
        notes.append(n)
    return notes

def local_review(note):
    if note['issues']:
        note['status']='needs_review';note['review']={'mode':'local','supported':False,'relevant':False,'useful':False,'position_correct':False,'reason':'; '.join(note['issues']),'correction':'표시 위치·근거를 확인하세요.'}
        return True
    # A narrow fast path: verbatim evidence, an explicit matching text label,
    # no visual/whole-page/uncertain grounding. Paraphrases need semantic review.
    text=compact(note['text']);evidence=compact(note.get('evidence',''))
    anchor_words=[concept(a.get('quote','')) for a in note['anchor_details']]
    if note['source']=='lecture' and text and text in evidence and not note['review_reasons'] and any(w and w in concept(note['text']) for w in anchor_words):
        note['status']='verified';note['review']={'mode':'local','supported':True,'relevant':True,'useful':True,'position_correct':True,'reason':'강의 근거를 그대로 인용한 필기이며 강조 문구와 일치함','correction':''}
        return True
    return False

def review_payload(notes,indices,matched):
    sources={s['id']:s for s in matched};items=[]
    for i in indices:
        n=notes[i];segment=sources.get(n.get('segment_id'));context=''
        if segment and n.get('evidence'):
            at=segment['text'].find(n['evidence'])
            context=segment['text'][max(0,at-160):at+len(n['evidence'])+160]
        items.append({'index':i,'text':n['text'],'source':n['source'],'scope':n['scope'],'target_label':n['target_label'],'anchors':[dict(a) for a in n['anchor_details']],'segment_id':n.get('segment_id',''),'evidence':n.get('evidence',''),'context':context,'flags':n['review_reasons']})
    return items
