"""Study sheets rendered from text and trusted, scoped image bytes only."""
import io,re
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,PageBreak,Image,KeepTogether
from PIL import Image as PILImage

GUIDE="""PDF는 정해진 양식이 없다. 목적에 맞게 text 대신 blocks 배열로 자유롭게 구성한다. 블록은 {kind:heading/paragraph/formula/callout,text,선택 label}, {kind:list,items:문자열배열,numbered:true/false}, {kind:table,rows:헤더포함 2차원 배열}, {kind:sources,refs:실제 sources 번호 배열}, {kind:figure,attachment_image:이번 첨부 이미지 순번(1부터) 또는 figure_source:실제 sources 번호,text:캡션}, {kind:break}. JSON 키와 문자열은 큰따옴표로. figure_source는 해당 원본 PDF 페이지 전체를 삽입한다. 이미지가 필요할 때만 사용. 비교는 표, 계산은 단계별, 글은 소제목처럼 선택하고 모든 블록을 강제하지 마라. 수식은 유니코드 기호와 ^{지수}, _{아래첨자}, √(식), (분자)/(분모)로 적고 부호를 확인한다. 확인하지 않은 출처와 교수 발언은 만들지 않는다."""

GUIDE+='\nPDF 편집 기준: 정보를 읽는 순서를 먼저 정한다. 소제목을 문서 제목과 반복하지 않는다. 짧은 대조는 문장, 여러 항목의 같은 속성을 비교할 때 표. 같은 공식과 적용 예제는 자연스럽게 이어 두고 연습 공간이나 요청한 구획이 아니면 break를 넣지 않는다. 박스보다 본문을 우선하고, 짧은 핵심 문장은 굵은 글씨만 써도 된다. 공식은 본문보다 크게, 출처와 캡션은 조용하게. 페이지를 채우기 위한 불필요한 내용이나 장식을 만들지 않는다.'

def render(title,d,refs=(),images=(),page_image=None):
    for n,f in [('Sheet','malgun.ttf'),('SheetB','malgunbd.ttf'),('SheetSym','seguisym.ttf')]:
        if n not in fm.getRegisteredFontNames():fm.registerFont(TTFont(n,'C:/Windows/Fonts/'+f))
    fm.registerFontFamily('Sheet',normal='Sheet',bold='SheetB'); chars=fm.getFont('Sheet').face.charWidths; symbols=fm.getFont('SheetSym').face.charWidths
    style=d.get('style',{});style=style if isinstance(style,dict) else {}
    def color(k,default):
        v=style.get(k,default);return v if isinstance(v,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',v) else default
    def num(k,default,lo,hi):
        v=style.get(k,default);return max(lo,min(hi,v)) if type(v) in (float,int) else default
    serif=style.get('font')=='serif';regular='SheetSerif' if serif else 'Sheet';heavy='SheetSerif' if serif else 'SheetB'
    if serif and regular not in fm.getRegisteredFontNames():fm.registerFont(TTFont(regular,'C:/Windows/Fonts/batang.ttc',subfontIndex=0));fm.registerFontFamily(regular,normal=regular,bold=regular)
    chars=fm.getFont(regular).face.charWidths;margin=num('margin',38,24,76);body=num('body_size',11,9,15)
    def inline(s):
        if not isinstance(s,str) or len(s)>50000:raise ValueError('본문 형식 오류')
        s=''.join('<font name="SheetSym">'+escape(ch)+'</font>' if ord(ch) not in chars and ord(ch) in symbols else escape(ch) for ch in s)
        s=re.sub(r'\*\*([^*\n]+)\*\*',r'<b>\1</b>',s);s=re.sub(r'\^\{([^{}\n]+)\}',r'<super>\1</super>',s);s=re.sub(r'_\{([^{}\n]+)\}',r'<sub>\1</sub>',s);return s.replace('\n','<br/>')
    teal=color('accent','#10757C');ink='#183044';muted='#526575';out=io.BytesIO();doc=SimpleDocTemplate(out,pagesize=(595,842),leftMargin=margin,rightMargin=margin,topMargin=48,bottomMargin=43,title=title);story=[]
    def para(s,size=11,color=ink,bold=False,**kw):return Paragraph(inline(s),ParagraphStyle('sheet',fontName=heavy if bold else regular,fontSize=size+(body-11),leading=(size+body-11)*1.58,textColor=colors.HexColor(color),wordWrap='CJK',spaceAfter=6,**kw))
    def panel(label,text,bg):
        if text:story.extend([Spacer(1,5),para('**'+label+'**\n'+text,11,backColor=colors.HexColor(bg),borderColor=colors.HexColor('#DCE6EA'),borderWidth=.5,borderPadding=9,leftIndent=10,rightIndent=10,spaceBefore=7),Spacer(1,9)])
    blocks=d.get('blocks');lookup={r['number']:r for r in refs}
    if blocks is not None:
        from reportlab.platypus import LongTable,TableStyle
        if not isinstance(blocks,list) or not 1<=len(blocks)<=350:raise ValueError('문서 블록 수 오류')
        story.append(para(title,23,color=color('title_color',ink),bold=True,spaceBefore=4));figures=0
        for b in blocks:
            k=b['kind'];s=b.get('text','')
            if k=='heading':story.append(para(s,14,color('heading_color',ink),True,keepWithNext=True,spaceBefore=11))
            elif k=='paragraph':story.append(para(s))
            elif k=='formula':story.extend([para(b.get('label') or '공식',9,teal,True,spaceBefore=8,keepWithNext=True),para(s,15,leftIndent=10)])
            elif k=='callout' and re.fullmatch(r'#[0-9a-fA-F]{6}',str(b.get('background',''))):panel(b.get('label') or '핵심',s,b['background'])
            elif k=='callout':story.extend([para(b.get('label') or '핵심',10,teal,True,spaceBefore=7,keepWithNext=True),para(s,11,leftIndent=10)])
            elif k=='list':
                for i,item in enumerate(b['items'],1):story.append(para((str(i)+'.  ' if b.get('numbered') else '•  ')+item,leftIndent=9))
            elif k=='table':
                data=b['rows'];n=len(data[0]) if data else 0
                if not 1<=n<=8 or len(data)>250 or any(not isinstance(row,list) or len(row)!=n for row in data):raise ValueError('표 구성 오류')
                weights=[max(6,min(44,max(len(str(row[j])) for row in data)))**0.72 for j in range(n)]
                table=LongTable([[para(str(v),9,bold=i==0) for v in row] for i,row in enumerate(data)],colWidths=[(doc.width-12)*v/sum(weights) for v in weights],repeatRows=1,splitInRow=1);table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),.85,colors.HexColor('#65878B')),('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#D5E1E4'))]));story.extend([table,Spacer(1,8)])
            elif k=='sources':
                matched=[lookup[i] for i in b['refs'] if type(i)==int and i in lookup];story.append(para('출처  ·  '+'; '.join(r['name']+' '+r['location'] for r in matched),8,muted) if matched else para('확인된 출처 없음',8,muted))
            elif k=='figure':
                figures+=1
                if figures>24:raise ValueError('그림은 24개까지입니다.')
                img=None;a=b.get('attachment_image');n=b.get('figure_source');label=''
                if type(a)==int and 1<=a<=len(images):img=images[a-1];label=f'첨부 이미지 {a}'
                elif type(n)==int and n in lookup and page_image:img=page_image(lookup[n]);label=lookup[n]['name']+' '+lookup[n]['location']
                if img:
                    with PILImage.open(io.BytesIO(img)) as im:w,h=im.size
                    scale=min((doc.width-14)/w,350/h);story.append(KeepTogether([Image(io.BytesIO(img),width=w*scale,height=h*scale),para(label+('  ·  '+s if s else ''),8,muted)]))
                else:story.append(para('원본 이미지를 확인할 수 없어 생략했습니다.',8,muted))
            elif k=='break':story.append(PageBreak())
            else:raise ValueError('알 수 없는 문서 블록')
    else:
        text=d['text'];story.append(para(title,19,color=color('title_color',ink),bold=True));
        if not isinstance(text,str) or not 0<len(text.strip())<=50000:raise ValueError('본문 길이 오류')
        for line in text.splitlines():
            m=re.match(r'^#{1,6}\s+(.+)',line.strip());story.append(para(m[1],14,color('heading_color',teal),True) if m else para(line) if line.strip() else Spacer(1,5))
    def frame(c,doc):
        c.saveState();c.setFont('Sheet',8);c.setFillColor(colors.HexColor(muted));c.drawString(42,815,title[:54] if doc.page>1 else '강의여백  /  STUDY NOTES');c.setStrokeColor(colors.HexColor('#D8E2E6'));c.line(42,807,553,807);c.line(42,32,553,32);c.drawString(42,18,'강의여백  |  학습 자료');c.drawRightString(553,18,str(doc.page));c.restoreState()
    doc.build(story,onFirstPage=frame,onLaterPages=frame);return out.getvalue()

def source_image(store,r):
    if client := getattr(store,'classroom_client',None):
        import base64
        raw = client.call('image',ref=r)
        return base64.b64decode(raw) if raw else None
    import fitz
    from pathlib import Path
    m=re.fullmatch(r'PDF (\d+)쪽',r['location']);f=store.one("SELECT pdf,path FROM files WHERE id=? AND kind='material' AND status='ready'",(r['file_id'],)) if m else None
    if not f:return None
    p=Path(f['pdf'] or f['path']).resolve();
    if not p.is_relative_to((store.root/'files').resolve()) or p.suffix.lower()!='.pdf' or not p.is_file():return None
    with fitz.open(p) as doc:
        n=int(m[1])-1
        if not 0<=n<len(doc):return None
        page=doc[n];pix=page.get_pixmap(matrix=fitz.Matrix(1150/max(page.rect.width,page.rect.height),1150/max(page.rect.width,page.rect.height)),alpha=False);return pix.tobytes('png')
