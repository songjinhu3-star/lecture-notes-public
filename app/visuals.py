"""Local region planning and explicit crop-to-page geometry."""
import io
import math
import json
from PIL import Image,ImageChops,ImageStat
import pymupdf as fitz
from .store import digest

VISION_VERSION='2026-09-23.elements.1'

def valid_box(b):
    return isinstance(b,(list,tuple)) and len(b)==4 and all(isinstance(v,(int,float)) and math.isfinite(v) and 0<=v<=1 for v in b) and b[0]<b[2] and b[1]<b[3]

def area(b):return max(0,b[2]-b[0])*max(0,b[3]-b[1])

def overlap(a,b):return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])

def crop_bundle(pdf,number,bbox,max_side=1600,pad=.025):
    with fitz.open(pdf) as doc:
        p=doc[number];w,h=p.rect.width,p.rect.height
        b=[max(0,bbox[0]-pad),max(0,bbox[1]-pad),min(1,bbox[2]+pad),min(1,bbox[3]+pad)]
        rect=fitz.Rect(b[0]*w,b[1]*h,b[2]*w,b[3]*h)
        scale=min(3,max_side/max(rect.width,rect.height))
        pix=p.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=rect,alpha=False)
        # Include integer raster clipping, not just the requested padding.
        actual=[pix.x/scale/w,pix.y/scale/h,(pix.x+pix.width)/scale/w,(pix.y+pix.height)/scale/h]
        return pix.tobytes('png'),{'page_box':actual,'width':pix.width,'height':pix.height,'version':VISION_VERSION}

def component_box(box_2d,transform):
    if not isinstance(box_2d,list) or len(box_2d)!=4:raise ValueError('요소 좌표 형식 오류')
    y0,x0,y1,x1=box_2d
    b=[x0/1000,y0/1000,x1/1000,y1/1000]
    if not valid_box(b):raise ValueError('잘라낸 그림의 요소 좌표 범위 오류')
    t=transform['page_box'];out=[t[0]+b[0]*(t[2]-t[0]),t[1]+b[1]*(t[3]-t[1]),t[0]+b[2]*(t[2]-t[0]),t[1]+b[3]*(t[3]-t[1])]
    return [round(max(0,min(1,v)),7) for v in out]

def native_image(doc,info):
    if not info or not info.get('xref'):return None
    raw=doc.extract_image(info['xref'])['image']
    with Image.open(io.BytesIO(raw)) as im:
        buf=io.BytesIO();im.convert('RGB').save(buf,format='PNG');return buf.getvalue()

def template_background(raw):
    """Only a nearly white body with a light header; preserve even tiny dark text."""
    with Image.open(io.BytesIO(raw)) as im:
        im=im.convert('RGB')
        if min(lo for lo,hi in im.getextrema())<145:return False
        center=im.crop((int(im.width*.02),int(im.height*.22),int(im.width*.98),int(im.height*.98)))
        return min(lo for lo,hi in center.getextrema())>=245

def same_nested_pixels(parent,child,parent_box,child_box):
    if not parent or not child:return False
    with Image.open(io.BytesIO(parent)) as a,Image.open(io.BytesIO(child)) as b:
        p=parent_box;c=child_box
        rect=((c[0]-p[0])/(p[2]-p[0])*a.width,(c[1]-p[1])/(p[3]-p[1])*a.height,(c[2]-p[0])/(p[2]-p[0])*a.width,(c[3]-p[1])/(p[3]-p[1])*a.height)
        x=a.crop(rect).convert('RGB').resize((160,100));y=b.convert('RGB').resize((160,100))
        return max(ImageStat.Stat(ImageChops.difference(x,y)).mean)<2.5

def plan_visuals(pdf,number,data):
    visuals=[dict(v) for v in data['visuals'] if valid_box(v['bbox'])]
    skipped=[];native={};kept=[]
    with fitz.open(pdf) as doc:
        infos=doc[number].get_image_info(hashes=True,xrefs=True)
        for v in visuals:
            info=next((i for i in infos if i.get('digest',b'').hex()==v.get('hash')),None)
            if info:native[v['id']]=native_image(doc,info)
            if v.get('repeated') and area(v['bbox'])>.8 and native.get(v['id']) and template_background(native[v['id']]):
                skipped.append({'region_id':v['id'],'reason':'로컬 검사: 반복되는 밝은 머리말 배경, 본문은 비어 있음'});continue
            duplicate=next((k for k in kept if v.get('hash') and k.get('hash')==v['hash'] and overlap(k['bbox'],v['bbox'])/max(area(v['bbox']),area(k['bbox']))>.97),None)
            if duplicate:
                duplicate.setdefault('aliases',[]).append(v['id']);skipped.append({'region_id':v['id'],'reason':'같은 이미지·같은 배치 중복'});continue
            kept.append(v)
        # Merge a contained rendering only after verifying the contained pixels
        # match. Retain the parent, so unique surrounding information is not lost.
        removed=set()
        for parent in sorted(kept,key=lambda v:-area(v['bbox'])):
            for child in kept:
                if child['id']==parent['id'] or child['id'] in removed or area(child['bbox'])>=area(parent['bbox'])*.98:continue
                if overlap(parent['bbox'],child['bbox'])/area(child['bbox'])>.995 and same_nested_pixels(native.get(parent['id']),native.get(child['id']),parent['bbox'],child['bbox']):
                    removed.add(child['id']);parent.setdefault('aliases',[]).append(child['id']);skipped.append({'region_id':child['id'],'reason':'상위 이미지 안의 동일 픽셀 확인: 한 번만 분석'})
        kept=[v for v in kept if v['id'] not in removed]
    # Nearby callouts and embedded small overlays add distinct information.
    # Preserve ALL their pixels in one contextual crop instead of independently
    # analyzing an arrow's padded crop (which repeats the underlying diagram).
    grouped=set();groups=[]
    for parent in sorted(kept,key=lambda v:-area(v['bbox'])):
        if parent['id'] in grouped or parent['kind']!='image' or area(parent['bbox'])<.05:continue
        members=[parent];b=list(parent['bbox'])
        for child in kept:
            if child['id']==parent['id'] or child['id'] in grouped:continue
            c=child['bbox'];small=(area(c)<.2 and area(c)<area(parent['bbox'])*.85) if child['kind']=='vector' else (area(c)<.06 and area(c)<area(parent['bbox'])*.5)
            xgap=max(0,max(b[0],c[0])-min(b[2],c[2]));ygap=max(0,max(b[1],c[1])-min(b[3],c[3]))
            related=child['kind']=='vector' and ((xgap==0 and ygap<.012) or (ygap==0 and xgap<.012))
            overlay=child['kind']=='image' and overlap(parent['bbox'],c)/area(c)>.99 and area(c)<area(parent['bbox'])*.15
            if small and (related or overlay):
                members.append(child);b=[min(b[0],c[0]),min(b[1],c[1]),max(b[2],c[2]),max(b[3],c[3])]
        if len(members)>1:
            ids=[m['id'] for m in members];grouped.update(ids)
            groups.append({'id':parent['id']+':group:'+digest([[m['id'],m['bbox'],m.get('hash')] for m in members])[:10],'kind':'group','bbox':b,'decision':'detail','members':ids,'reason':'겹치거나 연결된 그림·작은 주석을 모두 포함한 한 개의 문맥 영역'})
            skipped.extend({'region_id':m['id'],'reason':'문맥 그룹에 포함하여 한 번만 분석 (서로 다른 내용도 픽셀 보존)'} for m in members)
    return {'version':VISION_VERSION+'.group3','regions':[v for v in kept if v['id'] not in grouped]+groups,'skipped':skipped},native

def elements_from_analysis(region,analysis,transform,lines):
    elements=[];uncertain=[]
    for item in analysis.get('elements',[]):
        label=item['label'].strip()
        if not label:continue
        try:b=component_box(item['box_2d'],transform)
        except (ValueError,TypeError):uncertain.append('요소 좌표 오류: '+label);continue
        if not valid_box(b):uncertain.append('요소 좌표 오류: '+label);continue
        # Prefer existing glyph positions when the literal label is extractable.
        exact=[line for line in lines if label in line['text'] and overlap(b,line['bbox'])>0]
        if len(exact)==1:continue
        confidence=item['confidence']
        reason=item.get('uncertain','')
        if not 0<=confidence<=1:confidence=0
        if area(b)>.5*area(region['bbox']):reason=reason or '개별 요소로 보기에는 표시 영역이 큼'
        elements.append({'id':region['id']+':element:'+digest([label,b])[:12],'kind':'visual_element','label':label,'bbox':b,'parent_id':region['id'],'confidence':confidence,'uncertain':reason,'position_basis':'vision','crop_box':item['box_2d']})
    return elements,uncertain
