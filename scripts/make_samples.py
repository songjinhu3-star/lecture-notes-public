"""Synthetic acceptance fixtures, not user lecture material."""
import io
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import fitz
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
from docx import Document
from pptx import Presentation
from pptx.util import Inches, Pt
from app.documents import korean_font


def make(directory):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    pdfmetrics.registerFont(TTFont('Korean',korean_font()))
    target = directory/'검증용-알고리즘.pdf'
    c = canvas.Canvas(str(target),pagesize=(720,450))
    def text(x,y,t,size=15):
        c.setFont('Korean',size);c.setFillColorRGB(.15,.22,.18);c.drawString(x,y,t)
    def title(t):
        text(40,404,t,25)
    title('1주차 알고리즘 · 선형 탐색')
    text(40,350,'선형 탐색은 배열의 원소를 앞에서부터 확인한다.')
    text(40,313,'최악의 시간 복잡도: O(n)')
    text(40,271,'조건이 참이면 탐색을 즉시 종료한다.')
    for i,line in enumerate(['for i in range(n):', '    if a[i] == target:', '        print("found", i)', '        break']):
        text(60,224-i*28,line,17)
    text(40,35,'개발 검증용 합성 강의자료 · 실제 수업 자료 아님',9)
    c.showPage()
    title('1주차 알고리즘 · 입력 크기와 비교 횟수')
    text(40,355,'최악의 경우 비교 횟수는 입력 크기에 비례한다.')
    c.setStrokeColorRGB(.22,.42,.32);c.setLineWidth(1.6)
    c.line(95,85,95,307);c.line(95,85,420,85)
    for i in range(1,5):
        x,y=95+i*70,85+i*46
        c.circle(x,y,3,fill=1)
        if i>1:c.line(x-70,y-46,x,y)
        text(x-5,65,str(i*100),10)
    text(72,316,'비교 횟수',11);text(323,36,'입력 크기 n',11)
    text(480,275,'입력 n     비교 횟수',12)
    for i in range(3):text(490,245-35*i,f'{(i+1)*100}             {(i+1)*100}',12)
    text(473,115,'O(n): 최악의 경우',12)
    c.showPage()
    scan_buffer=io.BytesIO();sc=canvas.Canvas(scan_buffer,pagesize=(720,450))
    sc.setFont('Korean',26);sc.drawString(40,397,'2주차 이진 탐색 · 스캔 필기')
    sc.setFont('Korean',18)
    for y,t in [(332,'전제: 배열이 정렬되어 있어야 한다.'),(281,'매 단계마다 후보 구간을 절반으로 줄인다.'),(224,'n / 2^k <= 1'),(175,'k >= log2(n)'),(109,'mid = (left + right) // 2')]:sc.drawString(50,y,t)
    sc.save()
    with fitz.open(stream=scan_buffer.getvalue(),filetype='pdf') as scan:
        png=scan[0].get_pixmap(matrix=fitz.Matrix(2,2)).tobytes('png')
    c.drawImage(ImageReader(io.BytesIO(png)),0,0,width=720,height=450)
    c.showPage()
    title('2주차 탐색 · 반복 문구와 줄바꿈')
    text(40,340,'정렬된 배열에서만')
    text(40,312,'이진 탐색을 적용할 수 있다.')
    text(40,250,'조건 확인 → 구간 축소')
    text(40,180,'조건 확인 → 구간 축소')
    text(40,120,'값이 없으면 -1을 반환한다. a[i] != target')
    c.showPage()
    title('오늘의 강의 끝')
    text(40,325,'질문이 있으면 다음 시간에 확인합니다.')
    c.showPage();c.save()
    transcript = '''선형 탐색은 배열 원소를 순서대로 확인합니다. 찾는 값이 첫 번째 원소라면 비교를 한 번만 하므로 최선은 O(1)입니다. 찾는 값이 없거나 마지막에 있으면 모든 원소를 확인해야 하므로 최악은 O(n)입니다. 코드의 break는 값을 찾은 뒤 불필요한 비교를 막는 역할입니다. 같은 값이 여러 번 있으면 이 코드는 첫 번째 위치만 찾습니다.

입력 크기와 비교 횟수 그래프를 보세요. 지금 그래프는 최악의 경우를 그린 것입니다. 입력을 두 배로 늘리면 비교 횟수도 두 배가 됩니다. 실제 실행 시간은 하드웨어와 구현에 영향을 받지만, 이 그래프의 세로축은 시간이 아니라 비교 횟수입니다. 표의 100, 200, 300은 각각 입력 원소 수와 최악의 비교 횟수를 나타냅니다.

이진 탐색은 배열이 정렬되어 있어야 쓸 수 있습니다. 정렬되지 않은 배열에서 가운데 값만 보고 절반을 버리면 답이 있는 구간을 잘못 버릴 수 있습니다. 후보 개수가 한 개 이하가 될 때까지 반으로 줄이므로 n / 2^k <= 1에서 k >= log2(n)을 얻습니다. 중간 인덱스 계산의 //는 정수 나눗셈입니다.

이진 탐색에서 조건 확인과 구간 축소는 반복됩니다. 값을 못 찾았을 때 -1을 반환하는 것은 유효한 배열 인덱스와 구분하려는 약속입니다. 첫 번째 조건 확인은 반복 시작 전 전제 확인으로, 두 번째 조건 확인은 반복 도중 범위를 줄일 때의 확인으로 설명하겠습니다.

오늘은 여기까지 하겠습니다. 질문은 다음 시간에 받겠습니다.
'''
    (directory/'수요일_수업기록.txt').write_text(transcript,encoding='utf-8')
    doc=Document();doc.add_paragraph(transcript.split('\n\n')[0]);doc.save(directory/'이름이다른_중복스크립트.docx')
    prs=Presentation();prs.slide_width=Inches(10);prs.slide_height=Inches(6.25)
    slide=prs.slides.add_slide(prs.slide_layouts[6]);box=slide.shapes.add_textbox(Inches(.6),Inches(.5),Inches(9),Inches(4))
    tf=box.text_frame
    tf.text='3주차 · PPT 변환 확인'
    p=tf.add_paragraph();p.text='원본 배치와 한글이 유지되어야 합니다.'
    p=tf.add_paragraph();p.text='if x <= 10: print("한글", x)'
    for p in tf.paragraphs:
        p.font.name='맑은 고딕';p.font.size=Pt(24)
    prs.save(directory/'원본변환-검증.pptx')
    return target


if __name__=='__main__':
    print(make(Path(__file__).resolve().parents[1]/'sample-data'))
