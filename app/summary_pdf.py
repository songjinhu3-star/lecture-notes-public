"""Portrait revision notebooks with original, source-backed figure crops."""
import json
import io
from html import escape
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle, Image, KeepTogether, SimpleDocTemplate, PageBreak
from PIL import Image as PILImage
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from .documents import korean_font


def export_notebook(store, job_id):
    job = store.one("SELECT * FROM jobs WHERE id=? AND kind='summary' AND status<>'deleted'",(job_id,))
    if not job: raise ValueError('요점정리를 찾을 수 없습니다.')
    course = store.one('SELECT name FROM courses WHERE id=?',(job['course_id'],))['name']
    rows = [json.loads(u['result']) for u in store.all("SELECT result FROM units WHERE job_id=? AND status<>'deleted' AND result IS NOT NULL ORDER BY ordinal",(job_id,))]
    rows = [r for r in rows if r.get('notebook') or ('number' not in r and r.get('text') and '자료로 사용됨' not in r['text'])]
    if not rows: raise ValueError('완료된 요점정리가 아직 없습니다.')
    font = 'RevisionKorean'
    if font not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(font,korean_font()))
    target = store.root/'exports'/f'{job_id}.pdf'; temporary = target.with_suffix('.tmp.pdf')
    width,height = A4; margin=43; usable=width-2*margin
    c=canvas.Canvas(str(temporary),pagesize=A4);c.setTitle(course+' · 시험 전 요점정리')
    def flowables(r,size):
        body=ParagraphStyle('body',fontName=font,fontSize=size,leading=size*1.52,wordWrap='CJK',textColor='#273b37',spaceAfter=0)
        head=ParagraphStyle('head',parent=body,fontSize=size+2,leading=(size+2)*1.4,textColor='#176656')
        small=ParagraphStyle('small',parent=body,fontSize=size-1.4,leading=(size-1.4)*1.4,textColor='#66756e')
        def p(text,style=body):return Paragraph(escape(text).replace('\n','<br/>'),style)
        out=[];sheet=r.get('notebook')
        if not sheet:return [p(r.get('text',''))]
        out += [p(sheet['overview']),Spacer(1,12)]
        for section in sheet['sections']:
            out += [p(section['heading'],head),Spacer(1,5)]
            for point in section['points']:out += [p('• '+point),Spacer(1,4)]
            out += [Spacer(1,7)]
        if sheet.get('figures'):
            from .summary_visuals import render
            for figure in sheet['figures']:
                data=render(store,figure,job['course_id'])
                with PILImage.open(io.BytesIO(data)) as bitmap:w,h=bitmap.size
                scale=min(usable/w,230/h)
                picture=Image(io.BytesIO(data),width=w*scale,height=h*scale)
                out.append(KeepTogether([picture,Spacer(1,5),p(figure['caption']),
                    p(f"{figure['file_name']} · {figure['page_number']}쪽",small),Spacer(1,12)]))
        if sheet['comparisons']:
            table=Table([[p(x['terms']),p(x['difference'])] for x in sheet['comparisons']],colWidths=[usable*.25,usable*.75])
            table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),'#eff5f0'),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),9),('RIGHTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
            out += [table,Spacer(1,10)]
        if sheet['pitfalls']:out += [p('헷갈리지 않기',head),Spacer(1,4)]
        for item in sheet['pitfalls']:out += [p('• '+item),Spacer(1,3)]
        if sheet['recall']:out += [Spacer(1,8),p('가리고 떠올리기',head),Spacer(1,4)]
        for i,item in enumerate(sheet['recall'],1):out += [p(f'{i}. '+item['question']),p('답  '+item['answer'],small),Spacer(1,4)]
        sources={}
        for source in r.get('sources',[]):sources.setdefault(source['file_name'],[]).append(source['page_number'])
        def ranges(ns):
            runs=[]
            for n in sorted(set(ns)):
                if runs and n==runs[-1][-1]+1:runs[-1].append(n)
                else:runs.append([n])
            return ', '.join(str(x[0]) if len(x)==1 else f'{x[0]}–{x[-1]}' for x in runs)
        out += [Spacer(1,10),p('자료 범위 · '+' / '.join(f'{name} {ranges(ns)}쪽' for name,ns in sources.items()),small)]
        if r.get('exam_sources'):
            exam={}
            for source in r['exam_sources']:exam.setdefault(source['file_name'],[]).append(source['page_number'])
            out += [p('기출 참고 · '+' / '.join(f'{name} {ranges(ns)}쪽' for name,ns in exam.items()),small)]
        if r.get('script_sources'):
            out += [p('스크립트 참고 · '+' / '.join(dict.fromkeys(x['name']+' · '+x['location'] for x in r['script_sources'])),small)]
        if r.get('source_deleted'):out += [p('근거 스크립트 삭제됨 · 과거 결과',small)]
        if r.get('review',{}).get('issues'):out += [p('검토 필요 · '+' / '.join(r['review']['issues']),small)]
        return out
    if any(r.get('notebook',{}).get('figures') for r in rows):
        # Let image-rich sheets continue naturally instead of shrinking the text.
        doc=SimpleDocTemplate(str(temporary),pagesize=A4,leftMargin=margin,rightMargin=margin,topMargin=60,bottomMargin=43,
                              title=course+' · 시험 전 요점정리')
        title_style=ParagraphStyle('visual-title',fontName=font,fontSize=19,leading=26,spaceAfter=12,keepWithNext=True,textColor='#183d33')
        story=[]
        for index,r in enumerate(rows):
            if index:story.append(PageBreak())
            story.append(Paragraph(escape(r.get('notebook',{}).get('title','저장된 요약')),title_style))
            story.extend(flowables(r,10.5))
        def frame(pdf,document):
            pdf.saveState();pdf.setFont(font,10);pdf.setFillColorRGB(.09,.35,.29)
            pdf.drawString(margin,height-35,course+' / 시험 전 요점정리')
            pdf.setFont(font,8);pdf.setFillColorRGB(.45,.5,.47)
            pdf.drawString(margin,24,'원본 본문·시각자료 + 검증된 강의 필기 기반 · AI 재구성')
            pdf.drawRightString(width-margin,24,str(document.page));pdf.restoreState()
        doc.build(story,onFirstPage=frame,onLaterPages=frame)
        temporary.replace(target);return target
    for i,r in enumerate(rows,1):
        top=height-116; available=top-43
        for size in (10.5,10,9.5,9):
            items=flowables(r,size); heights=[f.wrap(usable,10000)[1] for f in items]
            if sum(heights)<=available:break
        if sum(heights)>available:raise ValueError('한 쪽 분량을 넘는 요점정리입니다. 범위를 나누거나 분량을 늘려 다시 만들어 주세요.')
        c.setFillColorRGB(.09,.35,.29);c.setFont(font,10);c.drawString(margin,height-40,course+'  /  시험 전 요점정리')
        title=Paragraph(escape(r.get('notebook',{}).get('title','저장된 요약')),ParagraphStyle('title',fontName=font,fontSize=19,leading=26,wordWrap='CJK',textColor='#183d33'))
        _,th=title.wrap(usable,60);title.drawOn(c,margin,height-58-th)
        y=top
        for f,h in zip(items,heights):y-=h;f.drawOn(c,margin,y)
        c.setFont(font,8);c.setFillColorRGB(.45,.5,.47);c.drawString(margin,24,'원본 본문 + 검증된 강의 필기 기반 · AI 재구성');c.drawRightString(width-margin,24,f'{i} / {len(rows)}')
        c.showPage()
    c.save();temporary.replace(target);return target
