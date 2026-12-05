"""[Rev2] F4단계 — 경로 ②항로 ③지연 ④성능 ⑤회항 근거 목록.

사용: python f4_check.py <패키지.pdf> <Rev1 판정 덤프.json> [출력폴더]
  덤프 만들기: NOTAM_DUMP=<덤프.json> python notam_annotate.py <패키지.pdf> <임시출력.pdf>
  → <콜사인>_<출발>-<도착>_F4.json / .md

규칙 (연료영향_판정기준.md 4절 ②~⑤ · 3절)
- Rev1 '비해당'(시간·항로·기종) → 영향 없음 (여기 목록에서 뺌)
- 공항 노탐의 시간은 공항 역할별 시간 창(F0)으로 다시 본다 (D)행 포함)
- 항로 노탐의 시간·경로는 Rev1 판정을 근거로 쓴다
- 연료 결론·권장량은 쓰지 않는다 (R2-3). 결론은 영향 있음 / 조건부 영향 / 영향 없음 + 판단 근거 + 근거 위치
"""
import json, os, re, sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fuel_plan import read_f0                       # noqa: E402
from runway_status import active_intervals, full_bodies, read_f2, classify as rw_classify   # noqa: E402

AREA = re.compile(r'DANGER AREA|RESTRICTED AREA|PROHIBITED AREA|\b(?:MIL(?:ITARY)?\s+(?:EXER|EXERCISE|ACT|FLT|FLIGHT)|FIRING|GUN|ROCKET|MISSILE|'
                  r'LAUNCH|SPACE ?(?:CRAFT|VEHICLE|DEBRIS)|RE-?ENTRY|DEBRIS|UAS|UAV|DRONE|AIRSPACE RESERVATION|TEMPO RESERVED|TRA\b|TSA\b|'
                  r'NAVAL|AIR REFUEL|AERIAL REFUEL)')
RTE_CLS = re.compile(r'\b(?:ATS RTE|RTE|AWY|ROUTE|SEGMENT|TRACK)\b[^.]{0,120}?\b(?:CLSD|NOT AVBL|UNAVBL|NOT AUTH|SUSPENDED)\b')
ALT_LIM = re.compile(r'\bFL\s?\d{3}\b[^.]{0,80}?\b(?:NOT AVBL|UNAVBL|CLSD|NOT AUTH|RESERVED|NOT BE AVBL|PROHIBITED)\b|'
                     r'\b(?:NOT AVBL|UNAVBL|CLSD|RESERVED)\b[^.]{0,40}?\bFL\s?\d{3}')
FLOW = re.compile(r'\bFLOW\b|\bMIT\b|MILES IN TRAIL|\bEDCT\b|\bSLOT\b|\bMINIMUM\b[^.]{0,30}\b(?:INTERVAL|SPACING|SEPARATION)|'
                  r'\b(?:INTERVAL|SPACING)\b[^.]{0,30}\b\d+\s*(?:MIN|NM)\b|\bDELAY|\bATFM\b|GROUND STOP|\bHOLDING\b(?!\s+(?:PSN|POSITION))')
STAR = re.compile(r'\bSTAR\b|ARRIVAL PROCEDURE|\bARR\b[^.]{0,20}\b(?:CHANGED|SUSPENDED|NOT AVBL)')
PERF = re.compile(r'\b(?:TORA|TODA|ASDA|LDA)\b|\bDTHR\b|DISPLACED THR|THR DISPLACED|\bOBST\b|OBSTACLE|\bMOBILE CRANES?\b|\bCRANES? OPR|'
                  r'FICON|RWY[^.]{0,40}(?:SHORTENED|REDUCED)')
BIRD = re.compile(r'\bBIRD')
TKOF_ONLY = re.compile(r'\b(?:TORA|TODA|ASDA|ODP|TAKEOFF MINIMUMS|DEPARTURE PROCEDURE|TKOF)\b')
GNSS = re.compile(r'\bGPS\b|\bGNSS\b|\bRAIM\b|JAMMING|SPOOFING|INTERFERENCE')
TRACK = re.compile(r'PACOTS|\bTDM TRK\b|NAT TRACK|FLEX ROUTE')
LOWAWY = re.compile(r'\b[VT]\d{2,3}\b[^.]{0,120}(?:MEA|MOCA|NA EXCEPT|VORTAC)')
CDR_AV = re.compile(r'CONDITIONAL ROUTE[^.]{0,40}\bAVBL\b|\bCDR\d?\b[^.]{0,20}\bAVBL\b')
RFF = re.compile(r'\bRFF|RFFS|FIRE ?FIGHTING|RESCUE AND FIRE|\bFIRE CAT|AD CAT')
AD_HR = re.compile(r'\bAD CLSD\b|\bAD (?:HR|HOURS)\b|HR OF OPS|OPR HR|OPS HR|\bTWR CLSD\b|SVC TWR CLSD|\bCUSTOMS\b[^.]{0,30}NOT AVBL|\bPPR\b|CURFEW')
TWY_SIGN = re.compile(r'\bTWY\b[^.]{0,40}\bHLDG\b|HLDG PSN')

FIRE_NEED = {'출발': (9, 7), '목적지': (9, 7), '목적지 교체': (7, 6), 'Refile 공항': (9, 7), 'Refile 교체': (7, 6),
             '3% ERA': (7, 6), 'EDTO ERA': (4, 4), 'OFP 미지정 [ERA]': (4, 4)}


def ebody(t):
    t = ' '.join(t.split())
    i = t.find('E)')
    return t[i + 2:].strip() if i >= 0 else t


def rev1_level(ev):
    last = ev[-1] if ev else ''
    return '주의' if '주의' in last else '참고' if '참고' in last else '비해당' if '비해당' in last else '?'


def run(pdf, dump):
    F0 = read_f0(pdf)
    _, f2 = read_f2(pdf)
    D = json.load(open(dump, encoding='utf-8'))
    fb = full_bodies(pdf)
    roles = {}
    for w in F0['windows']:
        roles.setdefault(w['airport'], []).append(w)
    f2map = {(r['airport'], r['role']): r for r in f2}
    etd, eta = datetime.fromisoformat(F0['etd']), datetime.fromisoformat(F0['eta'])
    rows = []
    for n in D['notams']:
        lv = rev1_level(n.get('eval'))
        if lv == '비해당':
            continue
        nid = n['nid']
        apt = nid.split()[0]
        text = fb.get(nid) or n['text']
        e = ebody(text)
        base = {'nid': nid, 'page': n['page'], 'rev1': lv, 'rev1_lines': n.get('eval') or [], 'body': e[:260]}
        found = []
        if apt in roles:                                        # ── 공항 노탐: 역할 창으로 다시
            for w in roles[apt]:
                if w['from']:
                    a, b = datetime.fromisoformat(w['from']), datetime.fromisoformat(w['to'])
                    if a == b:
                        a, b = a - timedelta(hours=1), b + timedelta(hours=1)
                else:
                    a, b = etd, eta + timedelta(hours=2)
                hit, _ = active_intervals({'valid': _valid_of(text, n), 'text': text}, a, b)
                if not hit:
                    continue
                when = ', '.join(f'{x:%d/%H%MZ}~{y:%d/%H%MZ}' for x, y in hit)
                role = w['role']
                wh = f"{role} 창 {a:%d/%H%MZ}~{b:%d/%H%MZ}에 활성 {when} (근거: {w['where']})"
                if PERF.search(e) and not BIRD.search(e) and role in ('출발', '목적지', '목적지 교체', 'Refile 공항', 'Refile 교체', 'EDTO ERA', '3% ERA') \
                        and not (role != '출발' and TKOF_ONLY.search(e) and not re.search(r'\bLDA\b|FICON|APCH|APPROACH', e)):
                    note = ' (공시거리 정정 공지 — 실제 값이 줄었는지 확인)' if 'AMEND PUBLICATIONS' in e and re.search(r'\bLDA\b', e) else ''
                    found.append(('④', '조건부 영향', f'{wh} → 이착륙 거리·장애물·노면 → EFB 성능 확인 필요{note}', '판정기준 ④'))
                if FLOW.search(e) and not TWY_SIGN.search(e):
                    found.append(('③', '조건부 영향', f'{wh} → 흐름 통제·간격·지연', '판정기준 ③'))
                if STAR.search(e) and role in ('목적지', 'Refile 공항'):
                    found.append(('③', '조건부 영향', f'{wh} → STAR·도착 절차 변경 (우리 STAR인지 확인)', '판정기준 ③'))
                if RFF.search(e):
                    m = re.search(r'CAT(?:EGORY)?\s*(\d{1,2})\b', e)
                    need, tmp = FIRE_NEED.get(role, (7, 6))
                    if m:
                        c = int(m.group(1))
                        lvl = '영향 없음' if c >= tmp else '영향 있음'
                        found.append(('⑤', lvl, f'{wh} → 소방등급 {c} (필요 {need}, 72시간 이내 일시 하향 시 {tmp})', 'FOM S5.5 (S5-43쪽)'))
                    else:
                        found.append(('⑤', '조건부 영향', f'{wh} → 소방 관련 (등급 못 읽음, 원문 확인)', 'FOM S5.5 (S5-43쪽)'))
                if AD_HR.search(e) and role not in ('출발',):
                    lvl = '영향 있음' if role in ('EDTO ERA', '3% ERA', '목적지 교체', 'Refile 교체', 'Refile 공항', '목적지') else '조건부 영향'
                    if role == 'OFP 미지정 [ERA]':
                        lvl = '조건부 영향'
                    found.append(('⑤', lvl, f'{wh} → 공항 운영·서비스 중단 (창과 겹침)', 'FOM 5.13.2.4 (5-61쪽) · 5.7.3'))
        else:                                                   # ── 항로·FIR 노탐: Rev1 판정 근거
            r1 = ' / '.join(x for x in (n.get('eval') or [])[:2])
            if TRACK.search(e):
                found.append(('②', '영향 없음', f'트랙(PACOTS·TDM) 정의 공지 — 계획 항로의 전제 자료. 우리 트랙 폐쇄·변경이 아니면 영향 없음. {r1}', '판정기준 ②'))
            elif LOWAWY.search(e):
                found.append(('②', '영향 없음', f'저고도 V·T 항로(MEA·MOCA·VOR 조건) — B787 순항 항로와 무관. {r1}', '판정기준 ②'))
            elif CDR_AV.search(e) and not re.search(r'NOT AVBL|UNAVBL', e):
                found.append(('②', '영향 없음', f'조건부 항로 사용 가능 공지(폐쇄 아님). {r1}', '판정기준 ② CDR'))
            elif GNSS.search(e):
                # 기장님 지식 (2026-12-02): FIR GPS 신호 불안정 노탐은 항로 변경과 무관.
                # GPS가 불안정하면 GPWS(TAWS) 오경보 → Escape Maneuver를 해야 할 위험 때문에 나오는 안내 → 연료 영향 없음, 안전 주의.
                found.append(('②', '영향 없음', f'【안전】 GPS 신호 불안정 시 GPWS(TAWS) 오경보 → Escape Maneuver 위험 안내. 항로 변경과 무관 → 연료 영향 없음. Rev1 {lv}. {r1}',
                              '판정기준 ② (GNSS 간섭 FIR 노탐)'))
            elif RTE_CLS.search(e) or AREA.search(e) or ALT_LIM.search(e):
                if lv == '주의':
                    lvl = '영향 있음'
                    why = 'Rev1: 운항 시간·우리 항로 일치 → 관통·고도 확인 전제로 영향 있음 후보'
                else:
                    lvl = '조건부 영향' if '조건' not in (n.get('eval') or [''])[-1] else '영향 없음'
                    why = 'Rev1 참고: ' + ((n.get('eval') or [''])[-1].replace('▶ 평가: ', ''))
                kind = '항로 폐쇄' if RTE_CLS.search(e) else '고도 제한' if ALT_LIM.search(e) else '구역(위험·제한·군 등)'
                found.append(('②', lvl, f'{kind} — {why}. {r1}', '판정기준 ② · 지식베이스(OPADD 좌우 10NM)'))
            if FLOW.search(e) and not TWY_SIGN.search(e):
                lvl = '조건부 영향' if lv == '주의' else '영향 없음'
                found.append(('③', lvl, f'흐름 통제·간격 — Rev1 {lv}. {r1}', '판정기준 ③'))
        if apt in roles:                                        # ① 활주로·접근 노탐은 F2·F3에서 판정했음을 표시
            effs = [x for x in rw_classify({'text': text}) if x['kind'] != 'note']
            if effs:
                found.append(('①', '①에서 판정', 'F2(쓸 수 있는 활주로·접근)·F3(기상 기준)에서 판정: ' + '; '.join(x['why'] for x in effs),
                              'F2·F3 결과 · FOM 4.1.3.9'))
        if not found and lv == '주의':                         # 조용히 빠지지 않게
            found.append(('기타', '영향 없음', 'Rev1 주의(시간·경로 해당)이지만 연료 경로 ②~⑤ 키워드에 걸리지 않음 → 원문 확인 권장 '
                                              '(공항 노탐이면 ① 활주로·접근은 F2에서 따로 봄)', '판정기준 3절'))
        for cat, lvl, why, ref in found:
            rows.append(dict(base, cat=cat, level=lvl, why=why, ref=ref))
    # F2에서 나온 것: 목적지 단일 활주로(③), ERA에 쓸 활주로 없음(⑤)
    for r in f2:
        if 'ends' not in r:
            continue
        if r['role'] in ('목적지', 'Refile 공항') and len({tuple(sorted([e, e])) for e in r['usable_ends']}) and \
                len(r['facility']['physical_runways']) == 1:
            rows.append(dict(nid=f"(F2) {r['airport']}", page=None, rev1='-', rev1_lines=[], body='', cat='③', level='조건부 영향',
                             why=f"{r['role']} 창에 쓸 수 있는 활주로가 1개({r['facility']['physical_runways'][0]})뿐 → 지연·홀딩 (Q10)", ref='Q10 · F2 결과'))
        if r['role'] in ('EDTO ERA', '3% ERA', 'OFP 미지정 [ERA]') and not r['usable_ends']:
            rows.append(dict(nid=f"(F2) {r['airport']}", page=None, rev1='-', rev1_lines=[], body='', cat='⑤', level='영향 있음',
                             why=f"{r['role']} 창에 쓸 수 있는 계기접근 활주로 없음", ref='FOM 5.13.2.4 · F2 결과'))
    return F0, rows


def _valid_of(text, n):
    m = re.search(r'\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2}\s*-\s*(?:UFN|PERM|\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2})', n['text'])
    return m.group(0) if m else ''


ORDER = {'영향 있음': 0, '조건부 영향': 1, '①에서 판정': 2, '영향 없음': 3}
NAMES = {'①': '① 교체·목적지 기상 기준 (F2·F3에서 판정한 노탐 — 위치 안내)', '②': '② 항로·고도', '③': '③ 지연·홀딩', '④': '④ 이착륙 성능 (EFB 확인 목록)', '⑤': '⑤ 회항 (ERA·EDTO·3% ERA·Refile)', '기타': '기타 — Rev1 주의지만 연료 경로에 안 걸린 노탐 (원문 확인용)'}


def to_md(F0, rows):
    f = F0['flight']
    L = [f"# [Rev2] F4 항로·지연·성능·회항 근거 — {f['callsign']} {f['dep']}→{f['dest']}", '',
         f"> 원본 `{F0['file']}` · 생성 {datetime.now():%Y-%m-%d %H:%M} · Rev1 '비해당'은 영향 없음으로 목록에서 뺌",
         '> 공항 노탐은 공항 역할별 시간 창(F0)으로 다시 봤고, 항로 노탐은 Rev1 시간·항로 판정을 근거로 씀. 연료량은 쓰지 않음(R2-3).', '',
         '## 요약', '', '| 경로 | 영향 있음 | 조건부 영향 | 영향 없음 |', '|---|---:|---:|---:|']
    for c in NAMES:
        rs = [r for r in rows if r['cat'] == c]
        L.append(f"| {NAMES[c]} | {sum(r['level'] == '영향 있음' for r in rs)} | {sum(r['level'] == '조건부 영향' for r in rs)} | {sum(r['level'] == '영향 없음' for r in rs)} |")
    for c, nm in NAMES.items():
        rs = sorted([r for r in rows if r['cat'] == c], key=lambda r: (ORDER[r['level']], r['nid']))
        L += ['', f'## {nm}', '']
        if not rs:
            L.append('- 해당 노탐 없음'); continue
        L += ['| 노탐 (근거 위치) | 결론 | 판단 근거 | 기준 | 본문 |', '|---|---|---|---|---|']
        for r in rs:
            loc = f"{r['nid']}" + (f" (p.{r['page']})" if r['page'] else '')
            L.append(f"| {loc} | **{r['level']}** | {r['why']} | {r['ref']} | `{r['body'][:120]}` |")
    return '\n'.join(L) + '\n'


def main():
    pdf, dump = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else HERE
    F0, rows = run(pdf, dump)
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}_F4"
    json.dump(rows, open(os.path.join(out, name + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    open(os.path.join(out, name + '.md'), 'w', encoding='utf-8').write(to_md(F0, rows))
    print(os.path.join(out, name + '.md'), len(rows))


if __name__ == '__main__':
    main()
