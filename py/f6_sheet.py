"""[Rev2] F6 — '연료 판단 근거' 한 장 (브리핑 순서: 기상 → 노탐 → 플랜), 결론 칸은 비움.

사용: python f6_sheet.py <패키지.pdf> <표시결과/편_노탐_전체.pdf> [출력폴더]  (같은 폴더 <편>_표시.json 사용)
  - FA 결과 PDF = fa_mark.py가 만든 <편>_Rev2연료.pdf (같은 폴더의 <편>_FA.json도 읽음)
  → <편>_Rev2연료판단.pdf (맨 앞에 근거 장 + FA 전체본), <편>_F6.md
원칙: 근거만, 연료 권장량 없음(R2-3). 기장이 '추가 ○○lb'(500/1,000 단위)를 직접 적음(결정 27·29).
"""
import json, os, sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pymupdf                       # noqa: E402
from fuel_plan import read_f0        # noqa: E402
from weather import read_f1          # noqa: E402
import f3_check as F3                # noqa: E402
import f5_fuel as F5                 # noqa: E402

W, H = 842, 1190
RED, ORG, PUR, GRY, BLU, BLK = (0.8, 0.1, 0.1), (0.85, 0.45, 0), (0.5, 0.2, 0.7), (0.4, 0.4, 0.4), (0.1, 0.2, 0.5), (0, 0, 0)
LCOL = {'영향 있음': RED, '추후 판단': PUR, '조건부 영향': ORG}
PATHS = [('①', '교체·목적지 기상 기준 (활주로·접근·최저치)'), ('②', '항로·고도'), ('③', '지연·홀딩'),
         ('④', '이착륙 성능 (EFB 확인)'), ('⑤', '회항 (ERA·EDTO·Refile)')]


SC = 1.3          # 글자 배율 (기장님 2026-12-02: 글자가 너무 작음)


class Sheet:
    def __init__(self, doc, title):
        self.doc, self.title, self.pages, self.links, self.anchors = doc, title, [], [], {}
        self._new()

    def _new(self):
        self.pg = self.doc.new_page(pno=len(self.pages), width=W, height=H)
        self.pages.append(self.pg)
        self.y = 40
        self.t(self.title + (f'  (계속 {len(self.pages)})' if len(self.pages) > 1 else ''), 14, BLU, x=36, scale=False)
        self.y += 6

    def anchor(self, key):
        self.anchors[key] = (len(self.pages) - 1, self.y)

    def t(self, s, size=8.5, color=BLK, x=40, dy=None, link=None, scale=True, link_text=False):
        size = size * SC if scale else size
        if self.y > H - 40:
            self._new()
        s = s.replace('−', '-')                  # 맑은 고딕 임베드에 U+2212 없음
        self.pg.insert_text((x, self.y), s, fontsize=size, fontfile=KFONT, fontname='malgun', color=color)
        if link:                                  # 누르면 원문(노탐·기상)으로 — 저장할 때 쪽 번호를 찾아 붙임
            x1 = x + pymupdf.Font(fontfile=KFONT).text_length(s, fontsize=size) + 2 if link_text else W - 36
            self.links.append((len(self.pages) - 1, pymupdf.Rect(x - 2, self.y - size, x1, self.y + 3), link))
        self.y += (dy * SC if dy else dy) if dy is not None else size + 4.5

    def head(self, s):
        self.y += 6
        if self.y > H - 80:
            self._new()
        self.y += 4
        self.pg.draw_line((36, self.y - 15), (W - 36, self.y - 15), color=BLU, width=0.8)
        self.t(s, 11, BLU, x=36)

    def box(self, h, label):
        if self.y + h > H - 30:
            self._new()
        r = pymupdf.Rect(36, self.y, W - 36, self.y + h)
        self.pg.draw_rect(r, color=BLK, width=1)
        self.pg.insert_text((42, self.y + 14), label, fontsize=9, fontfile=KFONT, fontname='malgun', color=BLK)
        self.y += h + 8


def z(s):
    return datetime.fromisoformat(s).strftime('%d/%H%MZ') if s else '—'


def find_target(doc, n_front, link):
    """링크 대상 (쪽, y) — 노탐 번호 / 'TAF <ICAO>' 를 본문에서 찾음"""
    kind, key = link
    pats = [key] if kind == 'nid' else [f'TAF {key}', f'METAR {key}', key]
    start = n_front
    if kind == 'wx':
        for i in range(n_front, doc.page_count):
            if 'WEATHER BRIEFING' in doc[i].get_text():
                start = i
                break
        else:
            return None
    for pat in pats:
        for i in range(start, doc.page_count):
            rs = doc[i].search_for(pat)
            if rs:
                return i, rs[0].y0
    return None


def add_links(doc, n_front, links, anchors=None):
    cache = {}
    for pi, r, link in links:
        if link not in cache:
            cache[link] = (anchors or {}).get(link) if link[0] == 'crit' else find_target(doc, n_front, link)
        t = cache[link]
        if t:
            doc[pi].insert_link({'kind': pymupdf.LINK_GOTO, 'from': r, 'page': t[0], 'to': pymupdf.Point(0, max(0, t[1] - 30))})


ROLE_SHORT = {'출발': '출발', '목적지': '목적지', '목적지 교체': '교체', 'Refile 공항': 'Refile', 'Refile 교체': 'Refile 교체',
              'EDTO ERA': 'EDTO 회항', '3% ERA': '3% 회항', 'OFP 미지정 [ERA]': 'ERA'}
LV_ORDER = {'영향 있음': 0, '추후 판단': 1, '조건부 영향': 2}


def wx_word(x):
    c = f"운고 {x['ceiling']['ft']:,}ft" if x['ceiling'] else '낮은 구름 없음'
    v = f"시정 {x['vis']['m'] / 1000:g}km" if x['vis'] and x['vis']['m'] < 9999 else '시정 10km 이상'
    return f"{c} · {v}"


def build(pdf, view_pdf, out):
    """view_pdf = 표시결과/<편>_노탐_전체.pdf (같은 폴더 <편>_표시.json 사용)"""
    global KFONT
    import notam_annotate as NA
    KFONT = NA.KFONT
    F0 = read_f0(pdf)
    _, f1 = read_f1(pdf)
    _, f3 = F3.run(pdf)
    _, f5 = F5.run(pdf)
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}"
    V = json.load(open(os.path.join(os.path.dirname(view_pdf), name + '_표시.json'), encoding='utf-8'))
    doc = pymupdf.open()
    S = Sheet(doc, f"연료 판단 근거 — {f['callsign']} {f['dep']}→{f['dest']}  ·  {F0['aircraft']['type']}  ·  "
                   f"출발 {z(F0['etd'])} 도착 {z(F0['eta'])}")
    S.t('근거만 표시하고 연료량은 권하지 않음 · 예보의 TEMPO·PROB는 판단에서 뺌 · 자세한 내용은 뒤 노탐의 말풍선', 7.5, GRY)
    md = [f"# 연료 판단 근거 — {f['callsign']} {f['dep']}→{f['dest']}", '']

    # 1) 날씨
    S.head('1. 날씨 — 각 공항을 쓸 시간대의 가장 나쁜 예보')
    S.t('예보를 누르면 TAF 원문으로, "기준 충족"을 누르면 어떤 기준과 비교했는지(4절)로 갑니다', 7.5, GRY)
    crit = []
    md += ['## 1. 날씨', '']
    f3m = {(r['role'], r['airport']): r for r in f3}
    seen = set()
    for w in f1:
        if w['role'] == 'OFP 미지정 [ERA]' or (w['role'], w['airport']) in seen:
            continue
        seen.add((w['role'], w['airport']))
        role = ROLE_SHORT.get(w['role'], w['role'])
        if 'worst' not in w:
            S.t(f"{role} {w['airport']}  —  예보 없음", 9, ORG, link=('wx', w['airport'])); md.append(f"- {role} {w['airport']} — 예보 없음"); continue
        r3 = f3m.get((w['role'], w['airport']), {})
        res = [c_['result'].split(' ·')[0] for c_ in r3.get('checks', [])] or [r3.get('result', '—')]
        if any('미충족' in x for x in res):
            ok, col = '기준 못 미침', RED
        elif any('확인' in x or '자료 없음' in x for x in res):
            ok, col = '자료 없음 — 차트 확인', ORG
        else:
            ok, col = '기준 충족', BLK
        tempo = '   (TEMPO 있음 — 판단에서 뺌)' if w.get('ref') else ''
        S.t(role, 9, col, x=44, dy=0); S.t(w['airport'], 9, col, x=140, dy=0)
        S.t(wx_word(w['worst']), 9, col, x=200, dy=0, link=('wx', w['airport']), link_text=True)
        S.t(f"→  {ok}", 9, col, x=455, dy=0, link=('crit', w['role'] + w['airport']), link_text=True)
        S.t(tempo.strip(), 7.5, GRY, x=600)
        crit.append((w, r3, role, ok))
        md.append(f"- {role} {w['airport']} — {wx_word(w['worst'])} → {ok}{tempo}")

    # 2) 노탐
    S.head('2. 노탐 — 연료나 성능에 영향이 있을 수 있는 것 (줄을 누르면 원문으로)')
    md += ['', '## 2. 노탐', '']
    hit = [i for i in V if i['f']]
    roles = {}
    for w in f1:
        roles.setdefault(w['airport'], ROLE_SHORT.get(w['role'], w['role']))
    groups = {}
    for i in hit:
        apt = i['nid'].split()[0]
        key = f"{roles[apt]} {apt}" if apt in roles else '항로'
        groups.setdefault(key, []).append(i)
    if not hit:
        S.t('   해당 노탐 없음', 9, GRY)
    for key, lst in groups.items():
        lst.sort(key=lambda i: (LV_ORDER.get(i['level'], 9), i['page']))
        S.t(f"{key}  —  {len(lst)}건", 9.5, BLU, x=40)
        md.append(f"### {key} — {len(lst)}건")
        for i in lst:
            fuel = i['fuel'].split(' — ', 1)
            S.t(f"[{i['cat']}] {i['summary'][:58]}", 8.5, LCOL.get(i['level'], BLK), x=48, link=('nid', i['nid']))
            S.t(f"→ {fuel[0]}" + (f": {fuel[1][:62]}" if len(fuel) > 1 else ''), 7.5, GRY, x=66, link=('nid', i['nid']))
            md.append(f"- [{i['cat']}] {i['summary']} → {i['fuel']} (p.{i['page']})")
    S.t(f"   노탐 {len(V)}건 중 표시 {sum(1 for i in V if i['marked'])}건, 그중 빨간 박스(시간·경로·연료 모두 해당) "
        f"{sum(1 for i in V if i['t'] and i['r'] and i['f'])}건", 8, GRY)

    # 3) 플랜
    S.head('3. 연료 플랜 — 목적지에 도착했을 때 쓸 수 있는 여유')
    fu = F0['fuel']
    S.t(f"목적지 여유 연료  {f5['margin']:,} lb   (도착 연료 {f5['parts']['FOD']:,} − 교체 연료 {f5['parts']['ALTN']:,} − 최종 예비 {f5['parts']['FINAL RES']:,})", 9.5)
    if f5['combos']:
        S.t('   = ' + '   /   '.join(f"복행 {c['ga']}회 + 홀딩 약 {c['hold_min']}분" for c in f5['combos'][:3]), 9.5, BLU)
        S.t(f"   (복행 1회 {f5['ga']:,}lb, 30분 홀딩 {f5['hold30']:,}lb 기준)", 7.5, GRY)
    else:
        S.t(f"   ({f5['hold_src']})", 7.5, GRY)
    st = f5['stat'] or {}
    S.t(f"이미 실린 것:  CONT {fu['CONT']['pct']}% {fu['CONT']['lbs']:,} · DISC {f5['disc'] or 0:,}"
        + (f" (CCF {f5['ccf']:,} 포함)" if f5['ccf'] else '') + f" · TANKERING {f5['tank'] or 0:,}", 9)
    S.t(f"이 노선 과거 실적(실제 − 계획):  10번 중 1번은 {st.get('p90', 0):+,}lb 이상,  100번 중 1번은 {st.get('p99', 0):+,}lb 이상", 9)
    if F0['dispatch'].get('rerelease'):
        S.t(f"※ {F0['dispatch']['rerelease']}", 8, ORG)
    md += ['', '## 3. 연료 플랜', '', f"- 목적지 여유 연료 {f5['margin']:,}lb = " + ' / '.join(f"복행 {c['ga']}회+홀딩 약 {c['hold_min']}분" for c in f5['combos'][:3]),
           f"- CONT {fu['CONT']['pct']}% {fu['CONT']['lbs']:,} · DISC {f5['disc'] or 0:,} · TANK {f5['tank'] or 0:,}",
           f"- 과거 실적 90% {st.get('p90', 0):+,} / 99% {st.get('p99', 0):+,} lb"]

    # 4) 날씨 판단 기준 (1절 '기준 충족'에서 링크)
    S.head('4. 날씨 판단 기준 — 공항마다 어떤 최저치와 비교했나')
    S.t('출발·목적지·Refile 공항 = 착륙 최저치 (FOM 5.7.1, 5-32쪽)  ·  교체 = 교체 최저치 (FOM 4.1.3.9, 4-11쪽): '
        '시설 2개면 높은 쪽 +200ft/+800m, 1개면 +400ft/+1,600m', 7.5, GRY)
    S.t('EDTO 회항 = 출발 전·EEP 전 두 번 확인 (FOM 5.13)  ·  예보는 그 공항을 쓸 시간대의 가장 나쁜 값 (TEMPO·PROB 제외)', 7.5, GRY)
    md += ['', '## 4. 날씨 판단 기준', '']

    def rng(v, unit):
        if not v or v[0] is None:
            return '자료 없음'
        lo, hi = v
        return f"{lo:,}{unit}" if lo == hi or hi is None else f"{lo:,}~{hi:,}{unit} (차트 값 범위)"
    for w, r3, role, ok in crit:
        S.y += 4
        S.anchor(('crit', w['role'] + w['airport']))
        S.t(f"{role} {w['airport']}  →  {ok}", 9.5, BLU, x=40)
        fac = r3.get('facility')
        if fac:
            S.t(f"시설: {fac['verdict']}  (지상 시설 접근 활주로 끝 {', '.join(fac['ground_ends']) or '없음'}"
                + (f", GPS 단독 {', '.join(fac['gps_only_ends'])}" if fac.get('gps_only_ends') else '') + ')', 7.8, BLK, x=56)
        x = w['worst']
        S.t(f"예보(가장 나쁨): {wx_word(x)}   — {(x.get('ceiling') or x.get('vis') or {}).get('group', '')[:60]}", 7.8, BLK, x=56)
        if not r3.get('checks'):
            S.t(f"기준: {r3.get('result', '자료 없음')}", 7.8, ORG, x=56)
        for c in r3.get('checks', []):
            S.t(f"[{c['label']}]  {c['ref']}", 7.8, BLK, x=56)
            S.t(c['formula'][:110], 7.5, GRY, x=70)
            S.t(f"필요: 운고 {rng(c.get('need_ceiling'), 'ft')} · 시정 {rng(c.get('need_vis'), 'm')}   →  {c['result']}", 7.8,
                RED if '미충족' in c['result'] else BLK, x=70)
            for u in c.get('used', [])[:2]:
                S.t(f"차트: {u['src'][:105]}", 6.8, GRY, x=70)
        md.append(f"- {role} {w['airport']} → {ok}: " + ' / '.join(f"{c['label']} {c['formula']} → {c['result']}" for c in r3.get('checks', [])))

    n_front = len(S.pages)
    front = pymupdf.open('pdf', doc.tobytes())
    outs = []
    for srcp, suf in ((view_pdf, '_연료판단_전체.pdf'), (view_pdf.replace('_전체.pdf', '.pdf'), '_연료판단_노탐만.pdf')):
        if not os.path.exists(srcp):
            continue
        src = pymupdf.open(srcp)
        d2 = pymupdf.open()
        d2.insert_pdf(front)
        d2.insert_pdf(src)
        add_links(d2, n_front, S.links, S.anchors)
        toc = [[1, '연료 판단 근거', 1]] + [[lv, t, p + n_front] for lv, t, p in src.get_toc()]
        try:
            d2.set_toc(toc)
        except Exception:
            pass
        outp = os.path.join(out, name + suf)
        d2.save(outp, garbage=3, deflate=True)
        outs.append(outp)
    open(os.path.join(out, name + '_F6.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    return outs, n_front


if __name__ == '__main__':
    pdf, fa = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else HERE
    print(*build(pdf, fa, out))
