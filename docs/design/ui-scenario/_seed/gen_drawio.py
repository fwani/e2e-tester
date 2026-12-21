#!/usr/bin/env python3
"""ITB UI 페이지 시나리오 .drawio 생성기.

손으로 XML 을 쓰지 않는 이유는 좌표 계산 때문이다 — 카드 높이가 줄 수에 따라
달라지고, 그 높이가 다음 행의 y 를 정한다. 수정할 일이 생기면 이 파일을 고치고
다시 돌린다.
"""
from xml.sax.saxutils import escape

# ---- 색 (FigJam 팔레트와 같은 값을 쓴다. 보드를 옮겨온 것이므로)
C = {
    "white":  ("#FFFFFF", "#B3B3B3"),
    "gray":   ("#D9D9D9", "#B3B3B3"),
    "blue":   ("#C2E5FF", "#3DADFF"),   # 목록 = 허브
    "yellow": ("#FFECBD", "#FFC943"),   # 분기
    "green":  ("#CDF4D3", "#66D575"),   # 떠나는 곳 · 복귀
    "orange": ("#FFE0C2", "#FF9E42"),   # 사람이 이어받는 자리
    "red":    ("#FFCDC2", "#FF7556"),   # 갈라짐 · 주의
    "violet": ("#DCCCFF", "#874FFF"),
    "note":   ("#FFFBF0", "#FFC943"),
}

W = 280          # 카드 기본 폭
LINE = 18        # 한 줄 높이
PAD_V = 34       # 카드 위아래 여백
FONT = 13


def card_h(label, w=W):
    """줄 수로 높이를 잰다. <br> 로 나눈 뒤 폭에 맞춰 접히는 것을 어림한다."""
    lines = 0
    for raw in label.split("<br>"):
        plain = raw.replace("<b>", "").replace("</b>", "")
        # 한글은 글자당 약 13px, 폭에서 좌우 여백 24px 을 뺀다
        per = max(1, int((w - 24) / 13))
        lines += max(1, -(-len(plain) // per))
    return max(56, lines * LINE + PAD_V)


class Page:
    def __init__(self, pid, name, page_w=1700, page_h=1200):
        self.pid, self.name = pid, name
        self.page_w, self.page_h = page_w, page_h
        self.cells = []

    def _add(self, xml):
        self.cells.append(xml)

    def text(self, cid, label, x, y, size=26, bold=True, w=1200, color="#1E1E1E"):
        style = (f"text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;"
                 f"fontSize={size};fontColor={color};"
                 f"fontStyle={'1' if bold else '0'};")
        self._add(
            f'<mxCell id="{cid}" value={q(label)} style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{size + 12}" as="geometry"/></mxCell>')
        return cid

    def box(self, cid, label, x, y, tone="white", w=W, h=None, shape="rounded", dashed=False):
        fill, stroke = C[tone]
        h = h if h is not None else card_h(label, w)
        if shape == "rhombus":
            base = "rhombus;"
        elif shape == "square":
            base = "rounded=0;"
        else:
            base = "rounded=1;arcSize=12;"
        style = (f"{base}whiteSpace=wrap;html=1;fontSize={FONT};align=center;verticalAlign=middle;"
                 f"fillColor={fill};strokeColor={stroke};strokeWidth=2;"
                 f"{'dashed=1;' if dashed else ''}")
        self._add(
            f'<mxCell id="{cid}" value={q(label)} style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return (cid, x, y, w, h)

    def note(self, cid, label, x, y, w=340):
        h = card_h(label, w)
        style = ("shape=note;size=16;whiteSpace=wrap;html=1;fontSize=12;align=left;"
                 "verticalAlign=top;spacingLeft=8;spacingTop=4;"
                 f"fillColor={C['note'][0]};strokeColor={C['note'][1]};")
        self._add(
            f'<mxCell id="{cid}" value={q(label)} style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    def edge(self, cid, src, dst, label="", dashed=False, color="#757575",
             exit_=None, entry=None, style_extra=""):
        pts = ""
        if exit_:
            pts += f"exitX={exit_[0]};exitY={exit_[1]};exitDx=0;exitDy=0;"
        if entry:
            pts += f"entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;"
        style = (f"edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;jettySize=auto;orthogonalLoop=1;"
                 f"fontSize=12;endArrow=classic;strokeWidth=2;strokeColor={color};"
                 f"labelBackgroundColor=#FFFFFF;{pts}{'dashed=1;' if dashed else ''}{style_extra}")
        self._add(
            f'<mxCell id="{cid}" value={q(label)} style="{style}" edge="1" parent="1" '
            f'source="{src}" target="{dst}"><mxGeometry relative="1" as="geometry"/></mxCell>')

    def xml(self):
        body = "\n        ".join(self.cells)
        return (
            f'  <diagram id="{self.pid}" name={q(self.name)}>\n'
            f'    <mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" guides="1" tooltips="1" '
            f'connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{self.page_w}" '
            f'pageHeight="{self.page_h}" math="0" shadow="0">\n'
            f'      <root>\n'
            f'        <mxCell id="0"/>\n'
            f'        <mxCell id="1" parent="0"/>\n'
            f'        {body}\n'
            f'      </root>\n'
            f'    </mxGraphModel>\n'
            f'  </diagram>\n')


def q(s):
    return '"' + escape(s, {'"': "&quot;"}) + '"'


def head(p, title, subtitle):
    p.text("t", f"<b>{title}</b>", 40, 30, size=28, w=1500)
    p.text("s", subtitle, 40, 74, size=14, bold=False, w=1500, color="#595959")
    return 140


pages = []

# ═══════════════════════════════════════════════════ A. 진입 · 설정
p = Page("za", "A. 진입 · 설정")
y0 = head(p, "A. 진입 · 설정",
          "앱을 열어 테스트 목록에 닿기까지. 목록은 나머지 모든 국면의 출발점이다.")
cx = [40, 400, 760, 1120]
a1 = p.box("a1", "앱 열기<br>GET /api/project", cx[0], y0 + 60, "gray")
a2 = p.box("a2", "열려 있는<br>프로젝트가 있나?", cx[1], y0 + 20, "yellow", h=160, shape="rhombus")
a3 = p.box("a3", "<b>프로젝트 준비</b>  ProjectSetup<br>만들기 · 열기 · 이름 변경 · 삭제<br>엑셀로 새 프로젝트 만들기", cx[2], y0 + 40)
a4 = p.box("a4", "<b>테스트 목록</b>  TestList<br>그룹 접기 · 검색 · 일괄 선택/삭제<br>활성 세션 배너 · 실행 · 편집 · 결과 보기<br><br>모든 국면의 출발점", cx[3], y0 + 20, "blue")
ry = y0 + 300
a5 = p.box("a5", "<b>가져오기 미리보기</b>  ImportPreview<br>확정 전에는 아무것도 만들어지지 않는다", cx[1], ry)
a6 = p.box("a6", "<b>AI 키 관리</b>  KeyManagement", cx[2], ry)
a7 = p.box("a7", "<b>비밀값</b>  SecretValues<br>테스트가 참조하는 값의 실제 내용", cx[3], ry)
p.edge("ae1", "a1", "a2")
p.edge("ae2", "a2", "a3", "아니오", exit_=(0.5, 1), entry=(0, 0.5))
p.edge("ae3", "a2", "a4", "예 · 주소가 가리키는 국면으로 복원", exit_=(0.5, 0), entry=(0.5, 0))
p.edge("ae4", "a3", "a4", "열기")
p.edge("ae5", "a4", "a3", "프로젝트 바꾸기", dashed=True, exit_=(0.5, 1), entry=(0.5, 1))
p.edge("ae6", "a4", "a5", "엑셀 가져오기", exit_=(0, 0.5), entry=(0.5, 0))
p.edge("ae7", "a4", "a6", "AI 키", exit_=(0, 0.5), entry=(0.5, 0))
p.edge("ae8", "a4", "a7", "비밀값", exit_=(0.5, 1), entry=(0.5, 0))
p.edge("ae9", "a5", "a4", "확정", dashed=True, color="#66D575", exit_=(0, 0.5), entry=(0, 0.5))
pages.append(p)

# ═══════════════════════════════════════════════════ B. 만들기
p = Page("zb", "B. 만들기", page_w=1900)
y0 = head(p, "B. 만들기",
          "목록에서 출발한다. <b>저장해도 화면을 떠나지 않는다</b> — 목록으로 가는 길은 「닫기」뿐이고 그때 세션이 버려진다.")
cx = [40, 400, 760, 1120, 1480]
b4 = p.box("b4", "<b>녹화</b>  recording<br>사람이 대상 앱을 조작하고<br>그 조작이 그대로 Step 이 된다", cx[3], y0)
my = y0 + 200
b1 = p.box("b1", "<b>테스트 목록</b><br>「새 테스트 만들기」", cx[0], my + 30, "blue")
b2 = p.box("b2", "<b>만들기</b>  composing<br>시작 주소 · 만드는 방법 고르기<br>녹화 / AI 지시문 / 초안에서 이어가기<br><br>세션도 저장된 테스트도 아직 없다", cx[1], my)
b3 = p.box("b3", "어떻게<br>만드나?", cx[2], my, "yellow", h=160, shape="rhombus")
b7 = p.box("b7", "<b>검토</b>  review<br>브라우저는 이미 닫혔다<br>기록 확인 · 수정 · 이름과 그룹 정하기<br><br>저장해도 이 화면에 그대로 있다", cx[4], my)
ay = my + 260
b5 = p.box("b5", "<b>AI 작성</b>  ai_authoring<br>AI 가 지시문대로 Step 을 만든다<br>도구 자취가 화면에 흐른다", cx[3], ay)
b6 = p.box("b6", "<b>사람이 직접 조작</b>  takeover<br>AI 가 막힌 자리를 사람이 이어받는다<br>채팅으로 답을 적어 AI 에게 돌려준다", cx[3], ay + 180, "orange")
p.edge("be1", "b1", "b2")
p.edge("be2", "b2", "b3")
p.edge("be3", "b3", "b4", "녹화", exit_=(0.5, 0), entry=(0, 0.5))
p.edge("be4", "b3", "b5", "AI 지시문", exit_=(0.5, 1), entry=(0, 0.5))
p.edge("be5", "b5", "b6", "막힘 · 사람 차례", color="#FF9E42", exit_=(0.5, 1), entry=(0.5, 0))
p.edge("be6", "b6", "b5", "답을 돌려준다", color="#FF9E42", exit_=(0, 0.5), entry=(0, 0.5))
p.edge("be7", "b4", "b7", "중지", exit_=(1, 0.5), entry=(0.5, 0))
p.edge("be8", "b5", "b7", "끝까지 갔다", exit_=(1, 0.5), entry=(0.5, 1))
p.edge("be9", "b7", "b1", "닫기 · 세션을 버린다", dashed=True, exit_=(0.5, 0), entry=(0.5, 0))
p.note("bn", "<b>저장은 화면을 옮기지 않는다.</b><br>세션 저장은 이름·그룹을 정해 테스트로 남길 뿐, 검토 화면에 그대로 머문다. 목록으로 가는 것은 「닫기」(discard) 다.<br><br>근거: SessionScreen.tsx 의 save() → resync(), leave() → discard() → onFinished()", cx[4], ay)
pages.append(p)

# ═══════════════════════════════════════════════════ C. 실행 · 결과
p = Page("zc", "C. 실행 · 결과", page_w=1900)
y0 = head(p, "C. 실행 · 결과",
          "통과·실패로 끝나면 <b>화면이 스스로 결과 국면으로 넘어간다</b> (autoShowResult). 중지로 끝난 세션만 실행 종료 자리에 남는다.")
cx = [40, 400, 760, 1120, 1480]
c1 = p.box("c1", "<b>테스트 목록</b><br>「실행」", cx[0], y0 + 40, "blue")
c2 = p.box("c2", "<b>실행 중</b>  running<br>실행 속도 · 일시정지 · 중지<br>편집 조작은 잠긴다 (해소: 일시정지)", cx[1], y0 + 20)
c4 = p.box("c4", "어떻게<br>끝났나?", cx[2], y0, "yellow", h=160, shape="rhombus")
c5 = p.box("c5", "<b>결과</b>  result<br>저장된 마지막 실행 기록<br>Step 별 통과/실패 · 산출물<br><br>세션은 버려지지 않고 살아 있다", cx[3], y0)
c7 = p.box("c7", "결과에서 「Step nn 고치기」<br><b>→ 편집 국면 (definition)</b>", cx[4], y0 + 20, "red")
ry = y0 + 280
c3 = p.box("c3", "<b>일시정지</b>  paused<br>세션이 살아 있는 채로 멈춘다<br>여기서만 편집과 저장을 받는다<br><br>저장해도 이 화면에 그대로 있다", cx[1], ry)
c6 = p.box("c6", "<b>실행 종료</b>  finished<br>결말을 보고 다시 실행하거나 저장한다<br>세션은 남아 있고 편집은 닫혔다", cx[3], ry + 20)
c8 = p.box("c8", "세션에서 「Step nn 고치기」<br><b>→ 브라우저를 열어 그 Step 직전에서<br>멈춘 새 세션</b> (일시정지 + 기록 켜짐)", cx[4], ry + 20, "red")
p.edge("ce1", "c1", "c2", "실행")
p.edge("ce2", "c2", "c3", "일시정지", exit_=(0.5, 1), entry=(0, 0.5))
p.edge("ce3", "c3", "c2", "계속하기", exit_=(1, 0.5), entry=(0.5, 1))
p.edge("ce4", "c2", "c4")
p.edge("ce5", "c4", "c5", "통과 · 실패 → 스스로 넘어간다", color="#3DADFF", exit_=(1, 0.5), entry=(0, 0.5))
p.edge("ce6", "c4", "c6", "중지 · 또는 편집에서 출발한 세션", exit_=(0.5, 1), entry=(0, 0.5))
p.edge("ce7", "c5", "c7", "", color="#FF7556", exit_=(1, 0.5), entry=(0, 0.5))
p.edge("ce8", "c6", "c8", "", color="#FF7556", exit_=(1, 0.5), entry=(0, 0.5))
p.edge("ce9", "c5", "c1", "뒤로", dashed=True, exit_=(0.5, 0), entry=(0.5, 0))
p.edge("ce10", "c6", "c1", "닫기 · 세션을 버린다", dashed=True, exit_=(0.5, 1), entry=(0.5, 1))
p.note("cn", "<b>같은 문구, 다른 목적지.</b><br>「Step nn 고치기」가 결과 화면에서는 편집으로, 세션 화면에서는 브라우저를 연 새 세션으로 간다.<br><br>근거: App.tsx 의 ResultView.onEditStep → definition / runner.onEditStep → openBrowserAt", cx[4], ry + 200)
pages.append(p)

# ═══════════════════════════════════════════════════ D. 편집
p = Page("zd", "D. 편집", page_w=1700)
y0 = head(p, "D. 편집",
          "저장해도 떠나지 않는다. 바깥으로 나가는 길이 넷인데 <b>그중 「실행」만 편집으로 돌아오지 않는다</b> — 세션에 returnToEdit 을 싣지 않기 때문이다.")
cx = [40, 400, 760, 1160]
by = y0 + 20
d2 = p.box("d2", "<b>「실행」</b>", cx[2], by, "red")
d3 = p.box("d3", "<b>「브라우저 열어 Step nn 에서 멈추기」</b><br>도착하면 기록이 켜진다", cx[2], by + 110)
d4 = p.box("d4", "<b>「AI 로 다시 만들기」</b> 구간 재녹화<br>mode=rerecord · 기록은 켜지 않는다", cx[2], by + 230)
d5 = p.box("d5", "<b>「지시문으로 더하기」</b><br>도착하면 그 지시문을 수행한다", cx[2], by + 350)
d0 = p.box("d0", "<b>편집으로 들어오는 길 셋</b><br>① 목록 행 메뉴 「편집」<br>② 결과 화면 「Step nn 고치기」<br>③ 주소(URL) 로 직접", cx[0], by + 140, "blue")
d1 = p.box("d1", "<b>편집</b>  definition<br>저장된 정의를 고친다<br>Step 값 · 순서 · 삭제 · 검증 추가<br><br>저장해도 이 화면에 그대로 있다<br>브라우저가 필요한 조작은 잠긴다", cx[1], by + 130)
d6 = p.box("d6", "실행이 끝나면<br><b>→ 결과 국면으로 튄다</b><br>편집으로 돌아오지 않는다", cx[3], by, "red")
d7 = p.box("d7", "세션이 끝나면<br><b>→ 편집으로 돌아온다</b><br>보던 Step 을 그대로 펼친 채", cx[3], by + 240, "green")
p.edge("de0", "d0", "d1")
for i, t in enumerate(["d2", "d3", "d4", "d5"]):
    p.edge(f"de{i+1}", "d1", t, "", exit_=(1, 0.5), entry=(0, 0.5))
p.edge("de5", "d2", "d6", "", color="#FF7556", exit_=(1, 0.5), entry=(0, 0.5))
for i, s in enumerate(["d3", "d4", "d5"]):
    p.edge(f"de{i+6}", s, "d7", "", color="#66D575", exit_=(1, 0.5), entry=(0, 0.5))
p.edge("de9", "d7", "d1", "되돌아온다", dashed=True, color="#66D575", exit_=(0.5, 1), entry=(0.5, 1))
p.note("dn", "<b>「실행」만 returnToEdit 을 싣지 않는다.</b><br>고치다 실행하면 고치던 화면을 잃는다. 나머지 셋(브라우저 열기 · 재녹화 · 지시문으로 더하기)은 편집으로 돌아온다.<br><br>근거: App.tsx 의 startRun / openBrowserAt / openRerecord", cx[3], by + 380)
pages.append(p)

# ═══════════════════════════════════════════════════ E. 공통 껍데기
p = Page("ze", "E. 공통 껍데기", page_w=2400, page_h=1100)
y0 = head(p, "E. 공통 껍데기 — 국면이 바뀌어도 이 구조는 바뀌지 않는다",
          "층의 구성 · 순서 · 개수는 국면에 따라 바뀌지 않는다. 바뀌는 것은 ② 국면 띠의 내용과 ③-b 작업 영역의 내용뿐이다. (1:1 축척)")
X, Y = 40, y0 + 20
HDR, BAR, BODY = 60, 74, 560
SW, STEPW = 1440, 460
LEFTW = SW - STEPW
p.box("e0", "", X, Y, "white", w=SW, h=HDR + BAR + BODY, shape="square")
p.box("e1", "① 헤더 60px   제품 표시 · 구분선 · 경로 · 국면 알약", X, Y, "gray", w=SW, h=HDR, shape="square")
p.box("e2", "② 국면 띠 74px   국면 표시 → 테스트 이름 → 결말 요약 → 주요 조작<br>(국면마다 내용이 바뀌는 유일한 가로 띠)", X, Y + HDR, "blue", w=SW, h=BAR, shape="square")
p.box("e3", "<b>③-a  대상 앱 영역</b><br>브라우저 미러 · 요소 집기 · 「브라우저가 열려 있지 않습니다」<br><br>창이 넓어지면 이 자리만 늘어난다", X, Y + HDR + BAR, "white", w=LEFTW, h=360, shape="square")
p.box("e4", "<b>③-b  국면 작업 영역</b>   국면이 요구하는 일이 여기에만 온다<br>지시문 입력 · AI 채팅 · 조작 팔레트 · 재녹화 띠 · 결말 요약", X, Y + HDR + BAR + 360, "note", w=LEFTW, h=BODY - 360, shape="square")
p.box("e5", "<b>③  Step 목록</b><br>460px 고정<br><br>번호 · 동작(type · locator · value)<br>소요 · 결과<br><br>칸의 구성은 네 국면에서 같다", X + LEFTW, Y + HDR + BAR, "white", w=STEPW, h=BODY, shape="square")
p.box("e6", "<b>Step 상세  640px</b><br>우측에서 겹친다<br>(가리지 않고 덮는다)", X + SW - 640, Y + HDR + BAR + 200, "violet", w=640, h=300, shape="square")
NX = X + SW + 80
p.text("en1", "<b>폭의 규칙</b>", NX, Y, size=20, w=700)
p.text("en2", "· Step 패널 460px 는 고정이다.<br>· 남는 폭은 ③-a 대상 앱만 가져간다.<br>· 1440px 보다 좁으면 재배치 없이 가로 스크롤.",
       NX, Y + 36, size=13, bold=False, w=700)
p.text("en3", "<b>세로의 규칙 (UC-100)</b>", NX, Y + 130, size=20, w=700)
p.text("en4", "한 국면에서 ③-a 와 ③-b 가<br>· 동시에 「남는 높이 전부」일 수 없고<br>· 동시에 「내용만큼」일 수도 없다.<br><br>앞을 어기면 화면이 주 작업을 말하지 못하고,<br>뒤를 어기면 남는 높이가 어디로도 가지 않는다.",
       NX, Y + 166, size=13, bold=False, w=700)
p.text("en5", "<b>국면마다 달라지는 것</b>", NX, Y + 320, size=20, w=700)
p.text("en6", "② 국면 띠의 표시와 주요 조작,<br>③-b 작업 영역의 내용,<br>그리고 잠긴 조작에 붙는 이유와 해소 방법.<br><br>그 밖은 여덟 국면에서 모두 같다.",
       NX, Y + 356, size=13, bold=False, w=700)
pages.append(p)

# ═══════════════════════════════════════════════════ F. 같은 말, 다른 곳
p = Page("zf", "F. 같은 말, 다른 곳", page_w=1700, page_h=900)
y0 = head(p, "F. 같은 말, 다른 곳",
          "같은 문구·같은 종류의 조작인데 출발한 화면에 따라 결과가 다른 자리들. 디자인 개선의 첫 표적이다.")
ROWS = [
    ("<b>문구 · 조작</b>", "<b>어느 화면에서</b>", "<b>실제로 일어나는 일</b>", "gray"),
    ("「Step nn 고치기」", "결과 국면 (result)", "편집 화면으로 간다", "red"),
    ("「Step nn 고치기」", "세션 화면 (실행 종료)", "브라우저를 열어 그 Step 직전에서 멈춘 새 세션", "red"),
    ("「실행」", "편집 국면", "끝나면 결과로 튄다 — 편집으로 안 돌아온다", "red"),
    ("「브라우저 열어 Step nn 에서 멈추기」", "편집 국면", "끝나면 편집으로 돌아온다", "green"),
    ("「저장」", "검토 · 일시정지 · 편집", "화면은 그대로. 아무 데도 가지 않는다", "white"),
    ("「닫기」", "세션 화면", "세션을 버리고 목록(또는 편집)으로", "white"),
    ("실행이 끝남", "목록에서 시작한 실행", "사람이 누르지 않아도 결과로 넘어간다", "blue"),
    ("실행이 끝남", "편집에서 연 세션", "넘어가지 않고 실행 종료 자리에 남는다", "blue"),
]
COLW = [420, 320, 620]
ry = y0
for i, (a, b, c, tone) in enumerate(ROWS):
    hh = max(card_h(a, COLW[0]), card_h(b, COLW[1]), card_h(c, COLW[2]), 46)
    x = 40
    for j, (val, w) in enumerate(zip((a, b, c), COLW)):
        style_tone = tone if i == 0 else ("white" if tone == "white" else tone)
        p.box(f"f{i}_{j}", val, x, ry, style_tone, w=w, h=hh, shape="square")
        x += w
    ry += hh
pages.append(p)

# ═══════════════════════════════════════════════════ G. 개선 논의
p = Page("zg", "G. 개선 논의", page_w=1700, page_h=1100)
y0 = head(p, "G. 개선 논의",
          "코드와 007 걷기 기록에서 읽은 사실에만 근거했다. 단정할 수 없는 것은 「확인 필요」로 적었다. 빈 자리는 팀이 채운다.")
ITEMS = [
    ("red", "같은 문구 「Step nn 고치기」가 두 곳으로 간다.<br><br>어느 쪽이 사용자가 기대하는 것인가. 하나로 모으거나, 문구를 갈라야 한다."),
    ("red", "편집의 「실행」만 편집으로 돌아오지 않는다.<br><br>고치다 실행하면 고치던 자리를 잃는다. returnToEdit 을 실으면 되는가."),
    ("red", "저장이 어느 화면도 떠나지 않는다.<br><br>규율로는 옳지만, 「다 됐다」를 사용자가 어떻게 아는가."),
    ("yellow", "실행이 끝나면 화면이 스스로 결과로 넘어간다.<br><br>보고 있던 마지막 화면을 잃는 셈이다. 되돌아갈 길이 있나. — 확인 필요"),
    ("yellow", "만들기 국면은 주소에 test 도 session 도 싣지 않는다.<br><br>새로 고치면 쓰던 지시문은 어디로 가나. — 확인 필요"),
    ("orange", "최소 폭 1440px. 그보다 좁으면 재배치 없이 가로 스크롤한다.<br><br>13인치 노트북에서 실제로 어떻게 보이는지 재 보자."),
    ("orange", "Step 패널 460px 고정, 남는 폭은 대상 앱만 가져간다.<br><br>좁은 화면에서는 Step 목록이 화면의 3분의 1을 먹는다."),
    ("blue", "잠긴 조작을 이유·해소 방법과 함께 남기는 규율은 좋다.<br><br>다만 검토 국면 실측에서 24자리 중 14개가 비활성이었다. 몇 개까지 견딜 만한가."),
    ("blue", "국면은 <b>열</b>인데 사용자가 부르는 이름은 넷이다 — 측정 · 실행 · 결과보기 · 편집.<br><br>알약 하나로 열을 말하는 것이 맞나."),
    ("yellow", "phase.ts 의 주석은 「여덟이다」인데 타입에는 열이 있다 (result · editing 이 나중에 붙었다).<br><br>주석이 낡았다. 고치자."),
    ("violet", "② 국면 띠에 「다음에 할 일」 한 줄을 두면, 국면 이름만으로 부족한 자리를 메울 수 있다."),
    ("violet", "③-b 작업 영역이 국면마다 완전히 달라진다.<br><br>제목 → 내용 → 주요 조작 같은 공통 문법을 두면 국면 전환의 낯섦이 줄어든다."),
    ("green", "브라우저가 없을 때 ③-a 가 「열려 있지 않습니다」 두 줄로 큰 자리를 차지한다.<br><br>그 자리를 무엇으로 쓸지 정하자."),
]
SW_, GAP = 380, 30
cols = 4
x0, ry = 40, y0
row_h = 0
for i, (tone, txt) in enumerate(ITEMS):
    col = i % cols
    if col == 0 and i > 0:
        ry += row_h + GAP
        row_h = 0
    hh = max(card_h(txt, SW_), 130)
    row_h = max(row_h, hh)
    p.box(f"g{i}", txt, x0 + col * (SW_ + GAP), ry, tone, w=SW_, h=hh)
ry += row_h + GAP
p.text("gend", "↓  여기부터 비워 둔다. 걷다 보인 것을 붙이자.", 40, ry + 10, size=14, bold=False, color="#595959")
pages.append(p)

# ═══════════════════════════════════════════════════ H. 뷰 구조
p = Page("zh", "H. 뷰 구조", page_w=2500, page_h=1400)
y0 = head(p, "H. 뷰 구조 — 무엇이 무엇을 그리나",
          "국면은 열이고 화면 컴포넌트는 하나다. 국면 어댑터 넷이 <b>WorkbenchModel</b> 을 만들어 넘기고, Workbench 는 그것만 받아 그린다 (소유와 표시의 분리).")

p.box("h_app", "<b>App.tsx</b> — 화면 전환의 전부<br>Screen 상태 하나 · setScreen 호출이 곧 전환<br>소유: 열린 프로젝트 · 오류 · pendingRun(실행 중복 방지) · 활성 세션 목록",
      40, y0, "blue", w=900, h=100, shape="square")

ay = y0 + 150
p.text("h_l1", "국면 어댑터 — Workbench 를 쓰는 넷. 사실을 모아 WorkbenchModel 로 바꾼다", 40, ay - 30, size=13, bold=False, w=1300, color="#595959")
ADAPTERS = [
    ("h_ad1", "<b>ComposeView</b><br>국면: composing"),
    ("h_ad2", "<b>SessionScreen</b><br>국면: recording · ai_authoring<br>takeover · running · paused<br>review · finished  (일곱)<br><br>구독·상태·명령을 소유하는<br>유일한 어댑터"),
    ("h_ad3", "<b>ResultView</b><br>국면: result"),
    ("h_ad4", "<b>EditView</b><br>국면: editing"),
]
ax = 40
for cid, label in ADAPTERS:
    p.box(cid, label, ax, ay, "white", w=300, h=150)
    ax += 330


wy = ay + 210
p.box("h_wb", "<b>Workbench</b>  —  표시만 한다. 데이터를 읽지 않고 명령을 만들지 않는다<br>① 헤더 60px   ② 국면 띠 74px   ③ 본문 (좌: 대상 앱 + 작업 영역 / 우: Step 목록 460px)",
      40, wy, "violet", w=1290, h=90, shape="square")

cy = wy + 140
p.text("h_l2", "Workbench 가 그리는 것", 40, cy - 30, size=13, bold=False, w=900, color="#595959")
CHILDREN = [
    ("h_c1", "<b>Chrome</b><br>Artboard · HeaderBar<br>Breadcrumb"),
    ("h_c2", "<b>PhaseBar</b><br>국면 표시 · 이름<br>결말 요약 · 주요 조작"),
    ("h_c3", "<b>NoticeStack</b><br>알림 (있을 때만)"),
    ("h_c4", "<b>TargetPane</b><br>③-a 대상 앱<br>미러 · 산출물 · 빈 자리"),
    ("h_c5", "<b>WorkArea</b><br>③-b 국면 작업 영역<br>국면이 바뀌면 여기가 바뀐다"),
    ("h_c6", "<b>StepList</b><br>③ 우측 460px<br>행 구조는 전 국면 동일"),
    ("h_c7", "<b>StepDetail</b><br>우측 640px 겹침<br>지목이 있을 때만"),
]
cxx = 40
for cid, label in CHILDREN:
    p.box(cid, label, cxx, cy, "white", w=170, h=120)
    cxx += 185

TX = 1420
p.text("h_l3", "판정을 소유하는 표 — 컴포넌트가 스스로 판단하지 않는다", TX, ay - 30, size=13, bold=False, w=900, color="#595959")
TABLES = [
    ("h_t1", "<b>lib/phase.ts</b><br>국면 판정의 유일한 지점. 열 국면.<br>AI 세션은 authoring_mode 로 가린다 (state 아님)"),
    ("h_t2", "<b>lib/capabilities.ts</b><br>국면 × 조작 권한표 (PHASE_TABLE)<br>+ 런타임 덮어쓰기 O1~O4 → CapabilityMap<br>「표가 정본이다」"),
    ("h_t3", "<b>lib/layout.ts</b><br>국면별 ③-a / ③-b 세로 배분<br>UC-100: 동시에 fill 도, 동시에 content 도 불가"),
    ("h_t4", "<b>lib/actions.ts · lib/wording.ts</b><br>조작 id 목록 · 표시 문구와 비활성 사유"),
]
ty = ay
for cid, label in TABLES:
    hh = card_h(label, 620)
    p.box(cid, label, TX, ty, "note", w=620, h=max(hh, 80), shape="square")
    ty += max(hh, 80) + 16

p.text("h_l4", "서버와 잇는 두 통로", TX, ty + 20, size=13, bold=False, w=900, color="#595959")
p.box("h_api", "<b>api/client.ts</b>  REST<br>프로젝트 · 테스트 정의 · 세션 명령 · 결과 · 초안 · 비밀값",
      TX, ty + 50, "green", w=620, h=70, shape="square")
p.box("h_ws", "<b>api/ws.ts</b>  WebSocket — 세션 이벤트 <b>32종</b><br>state_changed · step_added/updated/removed · step_started/finished/failed<br>run_finished · mirror_frame · ai_progress · ai_blocked · browser_prompt …<br><br><b>SessionScreen 만 구독한다.</b> 다른 어댑터는 REST 로만 읽는다",
      TX, ty + 135, "green", w=620, h=120, shape="square")

p.box("h_out", "<b>Workbench 를 쓰지 않는 화면 다섯</b>  —  TestList · ProjectSetup · ImportPreview · KeyManagement · SecretValues<br>껍데기 밖에 있다. 3층 구조도 국면 띠도 Step 패널도 없고, 잠긴 조작에 사유를 붙이는 규율도 닿지 않는다",
      40, cy + 160, "gray", w=1290, h=80, shape="square")

p.edge("he1", "h_app", "h_ad1", "", exit_=(0.2, 1), entry=(0.5, 0))
p.edge("he2", "h_app", "h_ad2", "", exit_=(0.4, 1), entry=(0.5, 0))
p.edge("he3", "h_app", "h_ad3", "", exit_=(0.6, 1), entry=(0.5, 0))
p.edge("he4", "h_app", "h_ad4", "", exit_=(0.8, 1), entry=(0.5, 0))
p.edge("he5", "h_app", "h_out", "", dashed=True, exit_=(0, 0.5), entry=(0, 0.5))
for i, cid in enumerate(["h_ad1", "h_ad2", "h_ad3", "h_ad4"]):
    p.edge(f"he{6+i}", cid, "h_wb", "WorkbenchModel" if i == 1 else "",
           color="#874FFF", exit_=(0.5, 1), entry=(0.15 + i * 0.23, 0))
for i, cid in enumerate([c[0] for c in CHILDREN]):
    p.edge(f"hw{i}", "h_wb", cid, "", color="#B3B3B3", exit_=(0.07 + i * 0.14, 1), entry=(0.5, 0))
p.edge("ht1", "h_t1", "h_ad2", "", dashed=True, color="#FFC943", exit_=(0, 0.5), entry=(1, 0.3))
p.edge("hws", "h_ws", "h_ad2", "", dashed=True, color="#66D575", exit_=(0, 0.5), entry=(1, 0.7))
pages.append(p)

# ═══════════════════════════════════════════════════ I. 데이터 흐름
p = Page("zi", "I. 데이터 흐름", page_w=2300, page_h=1000)
y0 = head(p, "I. 데이터 흐름 — 사실은 아래로, 명령은 위로",
          "표시 컴포넌트는 데이터를 읽지 않고 명령을 만들지 않는다. 그 경계가 무너진 것이 001 이 규명한 얽힘이었다.")

ROWY = y0 + 60
COL = [40, 430, 820, 1210, 1600]
i1 = p.box("i1", "<b>서버</b><br>backend / itb<br>정의 파일 · 결과 파일 · 세션 상태", COL[0], ROWY, "gray", w=330, h=110)
i2 = p.box("i2", "<b>api/client.ts</b> (REST)<br><b>api/ws.ts</b> (WebSocket · 32종)<br><br>ws 는 SessionScreen 만 구독", COL[1], ROWY, "green", w=330, h=110)
i3 = p.box("i3", "<b>국면 어댑터</b><br>받은 사실을 상태로 소유한다<br>ComposeView · SessionScreen<br>ResultView · EditView", COL[2], ROWY, "white", w=330, h=110)
i4 = p.box("i4", "<b>WorkbenchModel</b> 조립<br>phase · phaseBar · target · work<br>steps · detail · capabilities · notices", COL[3], ROWY, "violet", w=330, h=110)
i5 = p.box("i5", "<b>Workbench</b><br>받은 것만 그린다<br>부수효과 없음", COL[4], ROWY, "blue", w=330, h=110)

TY = ROWY + 190
p.text("i_l", "조립할 때 지나는 판정 — 어댑터가 아니라 표가 정한다", COL[2], TY - 30, size=13, bold=False, w=900, color="#595959")
t1 = p.box("i_t1", "<b>phase.ts</b><br>지금 어느 국면인가 (열 중 하나)", COL[2], TY, "note", w=330, h=70, shape="square")
t2 = p.box("i_t2", "<b>capabilities.ts</b><br>PHASE_TABLE + 덮어쓰기 O1~O4<br>→ 조작별 활성 / 비활성+사유 / 숨김", COL[2], TY + 90, "note", w=330, h=80, shape="square")
t3 = p.box("i_t3", "<b>layout.ts</b><br>③-a 와 ③-b 의 세로 배분", COL[2], TY + 190, "note", w=330, h=70, shape="square")
t4 = p.box("i_t4", "<b>wording.ts</b><br>국면 표시 문구 · 비활성 사유 문구", COL[2], TY + 280, "note", w=330, h=70, shape="square")

p.edge("ie1", "i1", "i2", "", color="#66D575")
p.edge("ie2", "i2", "i3", "", color="#66D575")
p.edge("ie3", "i3", "i4", "", color="#874FFF")
p.edge("ie4", "i4", "i5", "props 하나", color="#874FFF")
for i, t in enumerate(["i_t1", "i_t2", "i_t3", "i_t4"]):
    p.edge(f"it{i}", t, "i4", "", dashed=True, color="#FFC943", exit_=(1, 0.5), entry=(0.5, 1))

BY = TY + 390
p.box("i_back", "<b>사용자 조작</b>  →  Workbench 가 콜백을 부른다 (ActionHandlers · rowActions · phaseActions)<br>→ 어댑터가 명령을 만든다  →  api/client 가 서버로 보낸다  →  서버가 이벤트로 되돌린다",
      COL[0], BY, "orange", w=1930, h=80, shape="square")
p.edge("ie5", "i5", "i_back", "명령", color="#FF9E42", exit_=(0.5, 1), entry=(0.9, 0))
p.edge("ie6", "i_back", "i1", "", color="#FF9E42", exit_=(0.05, 0), entry=(0.5, 1))

p.note("i_n", "<b>왜 이 경계인가.</b><br>001 research R2 — 화면 선택이 세션 상태 조합에 매달려 있어, AI 가 실패하면 실패를 그리는 컴포넌트가 조건 뒤로 숨었다. 그래서 「AI 로 만들기 무반응」이 됐다.<br><br>지금은 error 와 blocked 를 국면 상태와 무관하게 그린다 — 값이 있으면 보인다 (FR-218f · FR-253).",
       COL[3] + 40, TY, w=640)
pages.append(p)

# ═══════════════════════════════════════════════════ J. 화면 구성 지도
# gen_drawio.py 의 "# ═══ 출력" 바로 앞에 끼워 넣는다.
p = Page("zj", "J. 화면 구성 지도", page_w=2050, page_h=1400)
y0 = head(p, "J. 화면 구성 지도 — 국면 열이 실제로는 배치 셋",
          "각 국면에서 ③-a 와 ③-b 에 무엇이 오고 높이를 어떻게 나누는지. 화면 낱장은 docs/design/008-visual-language/ 의 아트보드 18장에 있고, 여기 있는 것은 그 18장이 보여 주지 못하는 <b>비교</b>다.")

COLS = [("국면", 140), ("어댑터", 140), ("③-a 대상 앱 자리에 오는 것", 300),
        ("③-b 국면 작업 영역에 오는 것", 300), ("세로 배분 (③-a / ③-b)", 230), ("주 작업", 90)]
ROWS = [
    ("composing", "ComposeView", "빈 자리 — 아직 시작하지 않음", "만들기 폼 · 시작 주소 · 방법 2택 · 지시문", "88px 고정 / 남는 높이 전부", "③-b", "form"),
    ("recording", "SessionScreen", "미러 (살아 있는 브라우저)", "없음", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("ai_authoring", "SessionScreen", "미러", "AI 진행 자취 · 막힘 사유와 질문", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("takeover", "SessionScreen", "미러", "이어받기 안내 · 막힘 사유", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("running", "SessionScreen", "미러", "없음", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("paused", "SessionScreen", "미러", "검증 추가 · Step 삽입 폼 (열었을 때만)", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("review", "SessionScreen", "미러 — 마지막 프레임", "검증 추가 · Step 삽입 폼 (열었을 때만)", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("finished", "SessionScreen", "미러 — 마지막 프레임", "없음", "남는 높이 전부 / 내용만큼", "③-a", "mirror"),
    ("result", "ResultView", "산출물 (스크린샷 · 영상)<br>TRACE 는 빈 자리 — 미지원", "실패 사유 + 시도한 LOCATOR<br>(실패한 Step 이 있을 때만)", "남는 높이 전부 / 424px 고정", "③-a", "result"),
    ("editing", "EditView", "「브라우저 열어 Step nn 에서 멈추기」<br>버튼 하나만 담는 88px 띠", "편집 폼 · 테스트 이름 · 시작 주소 · 지시문 기록", "88px 고정 / 남는 높이 전부", "③-b", "form"),
]
TONE = {"mirror": "white", "form": "blue", "result": "green"}

ty = y0
x = 40
for name, w in COLS:
    p.box(f"j_h_{name[:3]}", f"<b>{name}</b>", x, ty, "gray", w=w, h=52, shape="square")
    x += w
ty += 52
for i, row in enumerate(ROWS):
    cells, tone = row[:6], TONE[row[6]]
    hh = max(max(card_h(c, w) for c, (_, w) in zip(cells, COLS)), 50)
    x = 40
    for j, (val, (_, w)) in enumerate(zip(cells, COLS)):
        t = tone if j in (0, 5) else "white"
        p.box(f"j{i}_{j}", val if j != 0 else f"<b>{val}</b>", x, ty, t, w=w, h=hh, shape="square")
        x += w
    ty += hh

# ---- 배치 셋 (축척 0.42)
S = 0.42
SW, HDR, BAR = int(1440 * S), int(60 * S), int(74 * S)
STEPW = int(460 * S)
LEFTW = SW - STEPW
SX = 1320


def shell(pid, sy, title, subtitle, th, wh, t_label, w_label, t_tone, w_tone):
    p.text(f"{pid}_t", f"<b>{title}</b>", SX, sy - 66, size=17, w=SW)
    p.text(f"{pid}_s", subtitle, SX, sy - 34, size=12, bold=False, w=SW, color="#595959")
    body = th + wh
    p.box(f"{pid}_o", "", SX, sy, "white", w=SW, h=HDR + BAR + body, shape="square")
    p.box(f"{pid}_h", "① 헤더 60", SX, sy, "gray", w=SW, h=HDR, shape="square")
    p.box(f"{pid}_b", "② 국면 띠 74 — 국면 표시 · 이름 · 결말 요약 · 주요 조작", SX, sy + HDR, "blue", w=SW, h=BAR, shape="square")
    p.box(f"{pid}_ta", t_label, SX, sy + HDR + BAR, t_tone, w=LEFTW, h=th, shape="square")
    p.box(f"{pid}_wa", w_label, SX, sy + HDR + BAR + th, w_tone, w=LEFTW, h=wh, shape="square")
    p.box(f"{pid}_sl", "③ Step 목록<br>460 고정", SX + LEFTW, sy + HDR + BAR, "white", w=STEPW, h=body, shape="square")
    return sy + HDR + BAR + body


sy = y0 + 76
sy = shell("js1", sy, "① 미러형 — 국면 일곱", "recording · ai_authoring · takeover · running · paused · review · finished",
           190, 50, "③-a 미러 — 남는 높이 전부", "③-b 내용만큼<br>(넷은 아예 비어 있다)", "white", "note") + 130
sy = shell("js2", sy, "② 폼형 — 국면 둘", "composing · editing — 대상 앱 자리가 88px 띠로 줄고 ③-b 가 주 작업이 된다",
           37, 203, "③-a 88px 고정", "③-b 남는 높이 전부 — 여기가 주 작업", "gray", "blue") + 130
sy = shell("js3", sy, "③ 결과형 — 국면 하나", "result — ③-b 만 424px 로 못 박혀 있다",
           62, 178, "③-a 산출물 — 남는 높이 전부", "③-b 424px 고정<br>실패가 없으면 이 자리가 없다", "white", "green")

p.note("j_n1", "<b>화면 낱장은 다시 그리지 않는다.</b><br>docs/design/008-visual-language/ 에 1440×900 아트보드 18장이 있고, 기계 대조(L1 값 · L2 소비)와 사람 대조(L3 구조) 절차가 붙어 있다. 여기서 또 그리면 진실이 둘이 된다.",
       40, ty + 40, w=520)
p.note("j_n2", "<b>여기서 보이는 것.</b><br>· 세션 일곱 국면은 ③-a 가 전부 미러로 같다. 국면 차이는 ③-b 와 국면 띠에만 나타난다.<br>· ③-b 가 비는 국면이 넷이다 (recording · running · finished, 폼을 안 연 paused · review).<br>· ③-a 가 88px 띠로 줄어드는 국면이 둘이다. 자리를 없애지 않고 줄인 것은 의도다 (FR-261).",
       600, ty + 40, w=520)
pages.append(p)

# ═══════════════════════════════════════════════════ K. 효율 점검
p = Page("zk", "K. 효율 점검", page_w=2300, page_h=1560)
y0 = head(p, "K. 효율 점검 — 구조는 옳고, 비효율은 두 국면과 작은 화면에 몰려 있다",
          "권한표(capabilities.ts)와 배분표(layout.ts)에서 직접 센 값. 2026-09-14 기준.")

# ---- 1) 국면별 죽은 자리
p.text("k_h1", "<b>① 화면에 남는 조작 자리 중 「못 누르는 것」</b>", 40, y0, size=20, w=900)
p.text("k_h1s", "자리에 남기되 잠근 것(keep)만 센다. 아예 그리지 않는 것(hide)과 해당 없음(–)은 뺐다.",
       40, y0 + 40, size=12, bold=False, w=900, color="#595959")

BARS = [
    ("composing", 19, 16), ("recording", 11, 1), ("ai_authoring", 10, 3),
    ("takeover", 14, 3), ("running", 8, 2), ("paused", 19, 2),
    ("review", 18, 3), ("finished", 12, 4), ("result", 7, 1), ("editing", 24, 20),
]
SLOT, RH, GAP = 17, 34, 8
by = y0 + 84
for i, (name, slots, dead) in enumerate(BARS):
    pct = round(dead / slots * 100)
    hot = pct >= 80
    p.box(f"k_ph{i}", f"<b>{name}</b>" if hot else name, 40, by, "red" if hot else "white",
          w=150, h=RH, shape="square")
    x = 200
    if dead:
        p.box(f"k_d{i}", f"{dead}", x, by, "red", w=dead * SLOT, h=RH, shape="square")
    live = slots - dead
    if live:
        p.box(f"k_l{i}", f"{live}", x + dead * SLOT, by, "green", w=live * SLOT, h=RH, shape="square")
    p.text(f"k_p{i}", f"{dead} / {slots} = <b>{pct}%</b>", 200 + 24 * SLOT + 20, by + 8, size=13,
           bold=False, w=180, color="#BF2E2E" if hot else "#1E1E1E")
    by += RH + GAP

p.note("k_n1", "<b>세션 일곱 국면은 9~33% 다. 만들기·편집만 4배 가까이 튄다.</b><br>세션이 없어 조작 대부분이 「전제가 덜 갖춰짐」으로 남기 때문이다.<br><br>사용자가 가장 먼저 만나는 화면(composing)이 가장 안 눌리는 화면이다.<br><br>2026-09-09 의 hide/keep 분리는 효과가 있었다 — 검토 국면이 24자리 중 14개 잠김에서 18자리 중 3개로 내려왔다. 그 수술이 이 둘에는 닿지 않았다.",
       40, by + 20, w=600)

# ---- 2) 가로 공간 배분
SX = 1080
S = 0.42
SW, STEPW = int(1440 * S), int(460 * S)
DETW, MIRROR_LEFT = int(640 * S), int(340 * S)
p.text("k_h2", "<b>② 가로 1440px 을 어떻게 나누나</b>", SX, y0, size=20, w=900)

ry = y0 + 46
p.text("k_s1", "평소", SX, ry, size=13, bold=False, w=600, color="#595959")
p.box("k_a1", "③-a 대상 앱  980px  (68%)<br>창이 넓어지면 이 자리만 늘어난다", SX, ry + 34, "white", w=SW - STEPW, h=90, shape="square")
p.box("k_a2", "③ Step 목록<br>460px 고정 (32%)", SX + SW - STEPW, ry + 34, "blue", w=STEPW, h=90, shape="square")

ry += 160
p.text("k_s2", "Step 상세를 열면", SX, ry, size=13, bold=False, w=600, color="#595959")
p.box("k_b1", "대상 앱<br><b>340px</b>", SX, ry + 34, "red", w=MIRROR_LEFT, h=90, shape="square")
p.box("k_b2", "Step 상세  640px 겹침", SX + MIRROR_LEFT, ry + 34, "violet", w=DETW, h=90, shape="square")
p.box("k_b3", "Step 목록<br>460px", SX + MIRROR_LEFT + DETW, ry + 34, "blue", w=STEPW, h=90, shape="square")
p.note("k_n2", "<b>동시에 필요한 둘이 공간을 서로 뺏는다.</b><br>상세를 여는 목적은 보통 locator 확인인데, 맞춰 볼 대상인 미러가 바로 그때 가장 좁아진다.<br><br>1440 − 460 − 640 = 340",
       SX, ry + 142, w=SW)

# ---- 3) 작은 화면
ry += 290
p.text("k_h3", "<b>③ 작은 화면에서는 두 방향으로 스크롤한다</b>", SX, ry, size=20, w=900)
p.text("k_s3", "minWidth 1440 · minHeight 900 · 재배치 없음 (Chrome.tsx 의 Artboard)", SX, ry + 38, size=12, bold=False, w=700, color="#595959")
AW, AH = int(1440 * 0.40), int(900 * 0.40)
VW, VH = int(1366 * 0.40), int(768 * 0.40)
ay2 = ry + 76
p.box("k_art", "아트보드 1440 × 900 — 절대 눌리지 않는다", SX, ay2, "white", w=AW, h=AH, shape="square")
p.box("k_view_ovl", "노트북 화면 1366 × 768", SX, ay2, "note", w=VW, h=VH, shape="square", dashed=True)
p.note("k_n3", "<b>가로 74px · 세로 132px 이 밖으로 나간다</b> (브라우저 크롬을 빼기 전).<br><br>더 아픈 것은 헤더다. position:fixed 가 아니라 흐름 안에 있어(grow-0 shrink-0 basis-header) 세로 스크롤에 딸려 올라간다. 국면 알약과 주요 조작이 화면 밖으로 나간다.<br><br>「층이 눌려 읽을 수 없는 것보다 스크롤이 낫다」는 의도된 판단이지만, 헤더까지 흘려보내는 것은 그 판단이 의도한 바가 아니다.",
       SX + AW + 30, ay2, w=520)

# ---- 4) 권하는 순서
fy = max(by + 320, ay2 + AH + 60)
p.text("k_h4", "<b>권하는 순서</b>", 40, fy, size=20, w=900)
FIX = [
    ("red", "<b>1. composing · editing 의 잠긴 조작을 다시 본다</b><br>표만 고치면 되고 효과가 가장 크다. composing 의 step.* 아홉 개는 Step 이 0개인 상태에서 「녹화를 시작하세요」를 아홉 번 반복한다. 팔레트 하나로 접는 편이 낫다."),
    ("yellow", "<b>2. 헤더 + 국면 띠 134px 을 sticky 로</b><br>재배치 없이 가장 싸게 회수된다. 지금은 세로 스크롤에 국면 표시가 함께 사라진다."),
    ("blue", "<b>3. 상세가 열릴 때 미러를 어떻게 할지 정한다</b><br>상세를 좁히든, 미러를 접든, 지금처럼 340px 로 두든 — 명시적으로 고르는 것이 낫다."),
]
fx = 40
for i, (tone, txt) in enumerate(FIX):
    p.box(f"k_f{i}", txt, fx, fy + 36, tone, w=660, h=max(card_h(txt, 660), 120))
    fx += 690

p.note("k_n4", "<b>확인 필요</b><br>· 1920 화면에서 Step 행의 동작 칸(type · locator · value)이 잘리는지는 재지 않았다. 460px 는 넓은 화면에서도 늘지 않는다.<br>· 이 점검은 코드에서 잰 값에 근거한다. 실제 조작으로 확인한 것이 아니다.",
       40, fy + 180, w=700)
pages.append(p)

# ═══════════════════════════════════════════════════ 출력
out = ['<mxfile host="app.diagrams.net" type="device">\n']
out += [pg.xml() for pg in pages]
out.append("</mxfile>\n")

import sys
path = sys.argv[1]
with open(path, "w", encoding="utf-8") as f:
    f.write("".join(out))
print(f"wrote {path} — {len(pages)} pages")
