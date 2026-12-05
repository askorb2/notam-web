"""[Rev2] F2단계 — 공항 역할별 시간 창에서 '쓸 수 있는 활주로·계기접근'을 만든다.

사용: python runway_status.py <패키지.pdf> [출력폴더]
  → <콜사인>_<출발>-<도착>_F2.json / .md

재료
- 시간 창: F0 (fuel_plan.read_f0)
- 접근 목록: 공항접근/<ICAO>.json (공식 AIP, aip_build.py). 없으면 '출처 미확보'로 노탐만 나열
- 노탐: extract_notams.extract + D)행 스케줄(era_analysis.parse_schedule)

판정 규칙 (연료영향_판정기준.md ①, R2-15 회사 기준)
- 활주로 폐쇄 → 양쪽 끝 모두 사용 불가
- ILS·LOC U/S → 그 끝의 ILS 접근 제외 (IM·MM·OM만 U/S면 영향 없음)
- 'RWY a/b: ALL INSTR APCH PROC ... NOT AUTH' → 양쪽 끝 계기접근 모두 제외
- FAA IAP 'PROCEDURE NA' → 제외. 'NA EXCEPT ... GPS'면 'GPS 필요' 조건부로 남김. 'NA WHEN CONTROL TOWER CLOSED'면 관제탑 폐쇄 노탐 시간과 겹칠 때 제외
- CAT II/III NOT AUTH → 그 끝 CAT II/III만 제외 (CAT I은 남음)
- 최저치 변경(DA/MDA)·FICON·공시거리 변경 → 제외하지 않고 '참고'
- 교체 최저치 시설 수(FOM 4.1.3.9): 지상 항행시설 직진 접근이 남은 '활주로 끝' 수 + GPS 접근만 남은 끝이 있으면 1개(Note 2). 2개 이상이면 +200/800, 1개면 +400/1,600
  단, 남은 끝이 **같은 물리 활주로의 양쪽 끝뿐**이면 '추후 확인(Q6)'으로 표시하고 결정하지 않음
"""
import json, os, re, sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fuel_plan import read_f0            # noqa: E402
import extract_notams as X               # noqa: E402
import era_analysis as ERA               # noqa: E402

MON = {m: i for i, m in enumerate('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split(), 1)}
VALID = re.compile(r'(\d{2})([A-Z]{3})(\d{2})\s+(\d{2}):(\d{2})\s*-\s*(UFN|PERM|(\d{2})([A-Z]{3})(\d{2})\s+(\d{2}):(\d{2}))')
RWYEND = r'(\d{2}[LRC]?)'


def norm(r):
    m = re.match(r'(\d{1,2})([LRC]?)', r)
    return m.group(1).zfill(2) + m.group(2)


def opposite(e):
    n, s = int(e[:2]), e[2:]
    o = (n + 18 - 1) % 36 + 1
    return f'{o:02d}' + {'L': 'R', 'R': 'L', 'C': 'C', '': ''}[s]


def active_intervals(n, a, b):
    """노탐이 [a,b] 안에서 실제로 살아 있는 구간 목록."""
    m = VALID.search(n.get('valid') or '')
    if not m:
        return [(a, b)], '유효기간 불명 → 보수적으로 활성'
    g = m.groups()
    vs = datetime(2000 + int(g[2]), MON[g[1]], int(g[0]), int(g[3]), int(g[4]))
    ve = None if g[5] in ('UFN', 'PERM') else datetime(2000 + int(g[8]), MON[g[7]], int(g[6]), int(g[9]), int(g[10]))
    day0 = (a - timedelta(days=1)).replace(hour=0, minute=0)
    day1 = (b + timedelta(days=1)).replace(hour=0, minute=0)
    sched, dtxt = ERA.parse_schedule(n['text'], vs, ve, day0, day1)
    hit = [(max(x, a), min(y, b)) for x, y in sched if x < b and y > a]
    return hit, dtxt


def body(n):
    t = re.sub(r'\s+', ' ', n['text'])
    i = t.find('E)')
    return t[i + 2:].strip() if i >= 0 else t


def proc_names(e):
    """FAA IAP 노탐 본문의 절차 이름들 (예: 'ILS OR LOC RWY 16R', 'ILS RWY 34 (SA CAT I AND II)')."""
    e = re.sub(r'^.*?(?:IAP|SPECIAL)\s+[^.]*?,\s*[A-Z]{2}\.\s*', '', e)
    return [p.strip() for p in re.findall(r'((?:ILS|LOC|RNAV|VOR|NDB|TACAN|GLS|LDA|SDF|S-ILS)[^.,]*?RWY\s*\d{1,2}[LRC]?[^.,]*?)(?:,\s*AMDT|\s*\.\.\.)', e)]


def classify(n):
    """노탐 → [효과 dict]. kind: rwy_closed / app_out / ils_out / cat23_out / app_cond / twr_closed / note"""
    e = body(n)
    out = []
    for a, b in re.findall(r'RWY\s*' + RWYEND + r'\s*/\s*' + RWYEND + r'\s+CLSD(?!\s+(?:BTN|BETWEEN|FM|FROM))', e):
        out.append({'kind': 'rwy_closed', 'ends': [norm(a), norm(b)], 'why': f'RWY {a}/{b} 폐쇄'})
    for a, b in re.findall(r'RWY\s*' + RWYEND + r'\s*/\s*' + RWYEND + r'\s*:\s*ALL INSTR APCH PROC[^.]*?NOT AUTH', e):
        out.append({'kind': 'app_out', 'ends': [norm(a), norm(b)], 'match': 'ALL', 'why': f'RWY {a}/{b} 모든 계기접근 불가'})
    for typ, r, extra in re.findall(r'\b(ILS|LOC|LLZ|GP|GS)\s+RWY\s*' + RWYEND + r'\s+((?:IM|MM|OM|DME|INNER MARKER)\s+)?U/S', e):
        if extra:
            out.append({'kind': 'note', 'ends': [norm(r)], 'why': f'{typ} RWY {r} {extra.strip()} U/S (시설 수 영향 없음)'})
        elif typ in ('GP', 'GS'):
            out.append({'kind': 'note', 'ends': [norm(r)], 'why': f'RWY {r} G/S U/S → LOC 남음, 최저치 상승'})
        else:
            out.append({'kind': 'ils_out', 'ends': [norm(r)], 'why': f'{typ} RWY {r} U/S'})
    if re.search(r'CAT II AND III APCH RWY\s*' + RWYEND + r'\s+NOT AUTH', e):
        r = re.search(r'CAT II AND III APCH RWY\s*' + RWYEND, e).group(1)
        out.append({'kind': 'cat23_out', 'ends': [norm(r)], 'why': f'RWY {r} CAT II/III 불가'})
    if re.search(r'\bIAP\b', e) and 'PROCEDURE NA' in e:
        names = proc_names(e)
        cond = None
        if re.search(r'NA EXCEPT FOR (?:ACFT|AIRCRAFT) EQUIPPED WITH SUITABLE RNAV SYSTEM WITH GPS', e):
            cond = 'GPS 필요'
        elif re.search(r'NA WHEN (?:THE )?(?:CONTROL )?TOWER (?:IS )?CLOSED|NA DURING NON-TOWER', e):
            cond = '관제탑 폐쇄 시 NA'
        for p in names:
            r = re.search(r'RWY\s*(\d{1,2}[LRC]?)', p)
            if r:
                out.append({'kind': 'app_cond' if cond else 'app_out', 'ends': [norm(r.group(1))], 'match': p,
                            'cond': cond, 'why': f'{p}: ' + (cond or 'NA')})
    if re.search(r'\bTWR CLSD\b|SVC TWR CLSD', e):
        out.append({'kind': 'twr_closed', 'ends': [], 'why': '관제탑 운영 중단'})
    if not out:
        if re.search(r'FICON', e):
            r = re.search(r'RWY\s*' + RWYEND, e)
            out.append({'kind': 'note', 'ends': [norm(r.group(1))] if r else [], 'why': 'FICON(노면 상태) → ④ 성능 참고'})
        elif re.search(r'\b(DA|MDA|OCA|OCH)\b', e) and re.search(r'RWY', e):
            out.append({'kind': 'note', 'ends': [norm(x) for x in re.findall(r'RWY\s*' + RWYEND, e)][:4], 'why': '접근 최저치 변경 → 참고'})
        elif re.search(r'\b(VOR|VORTAC|DVOR)\b.*U/S', e):
            out.append({'kind': 'note', 'ends': [], 'why': 'VOR 계열 U/S → VOR 접근·GPS 필요 조건 확인'})
    return out


def cat23_only(name):
    """CAT II/III 전용 차트인가. FAA는 '(CAT II - III)'처럼 따로 발행, 태국 'ILS or LOC z RWY 01 CAT II'는 CAT I·LOC 포함 차트라 아님."""
    return bool(re.search(r'\(\s*CAT II|CAT II OR III', name.upper()))     # Jeppesen 'ILS Y CAT II or III Rwy 08L'도 전용


def same_proc(name, match):
    """노탐 절차 이름과 AIP 절차 이름이 같은 절차인지 (대략: 종류 + 활주로 + Y/Z)."""
    a, b = name.upper(), match.upper()
    ra, rb = re.search(r'RWY\s*(\d{1,2}[LRC]?)', a), re.search(r'RWY\s*(\d{1,2}[LRC]?)', b)
    if not (ra and rb) or norm(ra.group(1)) != norm(rb.group(1)):
        return False
    ta = 'ILS' if 'ILS' in a or 'LOC' in a else a.split()[0]
    tb = 'ILS' if 'ILS' in b or 'LOC' in b else b.split()[0]
    if ta != tb:
        return False
    ya = re.search(r'\b([XYZ])\b', a.split('RWY')[0]); yb = re.search(r'\b([XYZ])\b', b.split('RWY')[0])
    if (ya.group(1) if ya else '') != (yb.group(1) if yb else ''):
        return False
    return chart_kind(a) == chart_kind(b)


def chart_kind(n):
    """같은 활주로 ILS라도 기본(ILS OR LOC) / SA CAT / CAT II-III 차트는 서로 다른 절차."""
    n = n.upper()
    if 'SA CAT' in n:
        return 'SA'
    if re.search(r'\(\s*CAT II', n):
        return 'C23'
    return ''


def full_bodies(pdf):
    """노탐 번호 → 페이지를 넘어가는 본문까지 이어 붙인 전문. (extract_notams는 한 쪽 블록만 읽음)"""
    import pymupdf
    doc = pymupdf.open(pdf)
    lines = []
    for p in range(doc.page_count):
        for l in doc[p].get_text().splitlines():
            if re.match(r'^\s*(Page \d+|Page - \d+ of\s+\d+)\s*$', l) or l.startswith('=== '):
                continue
            lines.append(l)
    full = '\n'.join(lines)
    start = re.compile(r'^([A-Z]{4} (?:[A-Z]{1,4}\d+|[A-Z]\d{4})/\d{2})\s*$', re.M)
    stop = re.compile(r'\n(?:\d+\.\s+)?(?:◼[^\n]*)?\d{2}[A-Z]{3}\d{2} \d{2}:\d{2} - |\n\[[A-Z% ]+\]|\n-{5,}|\n\s*◼')   # ◼ = 다음 노탐 분류 제목
    out = {}
    for m in start.finditer(full):
        s = m.end()
        e = stop.search(full, s)
        txt = full[s:e.start() if e else s + 3000]
        if 'E)' in txt[:60] or 'D)' in txt[:60] or 'C)' in txt[:60]:
            out.setdefault(m.group(1), ' '.join(txt.split()))
    return out


def evaluate(apt, role, a, b, notams, db):
    rel, eff = [], []
    twr = []
    for n in notams:
        if n['airport'] != apt:
            continue
        effs = classify(n)
        if not effs:
            continue
        hit, dtxt = active_intervals(n, a, b)
        rel.append({'nid': n['nid'], 'page': n['page'], 'valid': n['valid'], 'body': body(n)[:300],
                    'active': [(x.isoformat(), y.isoformat()) for x, y in hit], 'effects': effs, 'dline': dtxt})
        if hit:
            for f in effs:
                eff.append((f, n['nid'], hit))
                if f['kind'] == 'twr_closed':
                    twr += hit
    R = {'airport': apt, 'role': role, 'from': a.isoformat(), 'to': b.isoformat(), 'notams': rel}
    if not db:
        R['db'] = None
        return R
    R['source'] = db['source']
    ends = {}
    for e, v in db['by_runway_end'].items():
        ends[e] = {'closed': [], 'ground': [{'name': x, 'out': [], 'cond': []} for x in v['ground']],
                   'gps': [{'name': x, 'out': [], 'cond': []} for x in v['gps']], 'notes': []}
    for f, nid, hit in eff:
        for e in f['ends']:
            if e not in ends:
                continue
            E = ends[e]
            if f['kind'] == 'rwy_closed':
                E['closed'].append(nid)
            elif f['kind'] == 'app_out' and f.get('match') == 'ALL':
                for p in E['ground'] + E['gps']:
                    p['out'].append(nid)
            elif f['kind'] == 'ils_out':
                for p in E['ground']:
                    if 'ILS' in p['name'].upper() or 'LOC' in p['name'].upper():
                        p['out'].append(nid)
            elif f['kind'] == 'cat23_out':
                for p in E['ground']:
                    if cat23_only(p['name']):
                        p['out'].append(nid)
                E['notes'].append(f"{nid}: CAT II/III 불가 (CAT I 남음)")
            elif f['kind'] in ('app_out', 'app_cond'):
                for p in E['ground'] + E['gps']:
                    if same_proc(p['name'], f['match']):
                        if f['kind'] == 'app_out':
                            p['out'].append(nid)
                        elif f['cond'] == '관제탑 폐쇄 시 NA':
                            if any(x < y2 and y > x2 for x, y in hit for x2, y2 in twr):
                                p['out'].append(nid + '(관제탑 폐쇄와 겹침)')
                            else:
                                p['cond'].append(nid + ': 관제탑 폐쇄 시 NA — 창 안 관제탑 폐쇄 없음')
                        else:
                            p['cond'].append(f"{nid}: {f['cond']}")
            elif f['kind'] == 'note':
                E['notes'].append(f"{nid}: {f['why']}")
    for E in ends.values():                 # 같은 노탐이 여러 번 걸린 것 정리
        for p in E['ground'] + E['gps']:
            p['out'] = list(dict.fromkeys(p['out'])); p['cond'] = list(dict.fromkeys(p['cond']))
        E['notes'] = list(dict.fromkeys(E['notes']))
    # 남은 접근·시설 수
    ground_ends, gps_ends = [], []
    for e, E in ends.items():
        usable = not E['closed']
        E['ground_ok'] = [p['name'] for p in E['ground'] if usable and not p['out'] and not cat23_only(p['name'])]
        E['gps_ok'] = [p['name'] for p in E['gps'] if usable and not p['out']]
        if E['ground_ok']:
            ground_ends.append(e)
        elif E['gps_ok']:
            gps_ends.append(e)
    fac = len(ground_ends) + (1 if gps_ends else 0)
    usable_ends = ground_ends + gps_ends
    phys = {tuple(sorted([e, opposite(e)])) for e in usable_ends}
    R['ends'] = ends
    R['usable_ends'] = usable_ends
    R['facility'] = {'ground_ends': ground_ends, 'gps_only_ends': gps_ends, 'count': fac,
                     'physical_runways': ['/'.join(p) for p in sorted(phys)],
                     # 지상 접근이 남았어도 'GPS 필요' 조건이 붙은 끝 → Note 2(목적지·교체 중 한 곳은 지상 시설 기준) 확인용
                     'ground_needs_gps': [e for e in ground_ends
                                          if all(any('GPS 필요' in c for c in p['cond'])
                                                 for p in ends[e]['ground'] if p['name'] in ends[e]['ground_ok'])]}
    if fac >= 2 and len(phys) == 1:
        R['facility']['verdict'] = '추후 확인 (Q6과 같은 경우) — 남은 끝이 같은 물리 활주로의 양쪽뿐'
    elif fac >= 2:
        R['facility']['verdict'] = '2개 시설 기준 (+200ft / +800m)'
    elif fac == 1:
        R['facility']['verdict'] = '1개 시설 기준 (+400ft / +1,600m)'
    else:
        R['facility']['verdict'] = '쓸 수 있는 계기접근 없음'
    R['restrictions'] = db.get('restrictions', [])
    return R


def read_f2(pdf):
    F0 = read_f0(pdf)
    notams = X.extract(pdf)
    fb = full_bodies(pdf)
    for n in notams:                       # 페이지를 넘어가는 노탐 본문 보충
        t = fb.get(n['nid'])
        if t and len(t) > len(body(n)) + 5:
            n['text'] = (n.get('valid') or '') + ' ' + n['nid'] + ' ' + t
    out = []
    for w in F0['windows']:
        if not w['from']:
            continue
        a, b = datetime.fromisoformat(w['from']), datetime.fromisoformat(w['to'])
        if a == b:
            a, b = a - timedelta(hours=1), b + timedelta(hours=1)
        from datapath import data_file
        p = data_file('공항접근', w['airport'])
        db = json.load(open(p, encoding='utf-8')) if p else None
        R = evaluate(w['airport'], w['role'], a, b, notams, db)
        R['window_where'] = w['where']
        out.append(R)
    return F0, out


def to_md(F0, res):
    f = F0['flight']
    z = lambda s: datetime.fromisoformat(s).strftime('%d/%H%MZ')
    L = [f"# [Rev2] F2 쓸 수 있는 활주로·접근 — {f['callsign']} {f['dep']}→{f['dest']}", '',
         f"> 원본 `{F0['file']}` · 생성 {datetime.now():%Y-%m-%d %H:%M} · 접근 목록 = 공식 AIP(`공항접근/`), 교체 최저치 = 회사 기준 FOM 4.1.3.9 (R2-15)",
         '> 시설 수 = 지상 항행시설 직진 접근이 남은 활주로 끝 수 + GPS 접근만 남은 끝이 있으면 1 (Note 2·3). CAT II/III 차트는 시설 수에서 뺌(CAT I 기준).',
         '> Jeppesen "FOR FILING AS ALTERNATE" NA는 반영 안 됨(기장님 결정: 회사 기준 우선).', '',
         '## 1. 요약', '', '| 역할 | 공항 | 시간 창 | 쓸 수 있는 활주로 끝 | 교체 최저치 시설 수 | 시간 창 안 영향 노탐 |', '|---|---|---|---|---|---|']
    for R in res:
        act = [n for n in R['notams'] if n['active'] and any(x['kind'] != 'note' for x in n['effects'])]
        nl = ', '.join(n['nid'].split()[1] for n in act) or '—'
        if R.get('db') is None and 'ends' not in R:
            L.append(f"| {R['role']} | {R['airport']} | {z(R['from'])}~{z(R['to'])} | (접근 목록 출처 미확보) | — | {nl} |")
            continue
        fc = R['facility']
        L.append(f"| {R['role']} | {R['airport']} | {z(R['from'])}~{z(R['to'])} | {' '.join(R['usable_ends']) or '없음'} | "
                 f"{fc['count']} → {fc['verdict']} | {nl} |")
    L += ['', '## 2. 공항별 근거', '']
    for R in res:
        L.append(f"### {R['role']} {R['airport']} · {z(R['from'])}~{z(R['to'])}")
        L.append(f"- 시간 창 근거: {R['window_where']}")
        if 'source' in R:
            s = R['source']
            L.append(f"- 접근 목록: {s['기관']} · AIRAC {s['AIRAC']} · {s['URL']}")
            L += ['', '| 활주로 끝 | 상태 | 지상 항행시설 접근 (남음) | GPS 접근 (남음) | 노탐 영향 |', '|---|---|---|---|---|']
            for e, E in R['ends'].items():
                st = '폐쇄 (' + ', '.join(E['closed']) + ')' if E['closed'] else '사용 가능'
                outs = [f"{p['name']} ✗ {', '.join(p['out'])}" for p in E['ground'] + E['gps'] if p['out']]
                conds = [f"{p['name']} △ {'; '.join(p['cond'])}" for p in E['ground'] + E['gps'] if p['cond']]
                L.append(f"| {e} | {st} | {'<br>'.join(E['ground_ok']) or '—'} | {'<br>'.join(E['gps_ok']) or '—'} | "
                         f"{'<br>'.join(outs + conds + E['notes']) or '—'} |")
            fc = R['facility']
            L.append('')
            L.append(f"- **교체 최저치 시설 수**: 지상 접근 남은 끝 {fc['ground_ends'] or '없음'} + GPS만 남은 끝 {fc['gps_only_ends'] or '없음'} → **{fc['count']}개 → {fc['verdict']}** (FOM 4.1.3.9 Note 2·3, 4-11쪽)")
            if fc.get('ground_needs_gps'):
                L.append(f"- ⚠ 지상 접근이 남은 끝 중 {fc['ground_needs_gps']}는 노탐상 **GPS 필요** 조건 → GPS 노탐·RAIM과 함께 볼 것 (FOM 4.1.3.9 Note 2, S6.10.2.2)")
            for r in R.get('restrictions', []):
                L.append(f"- AIP 사용 제한 ({r['src']}): {r['text'][:600]}")
        else:
            L.append('- 접근 목록: **출처 미확보** (이 나라 AIP 아직 연결 안 함) → 노탐만 나열')
        if R['notams']:
            L.append('- 관련 노탐 (근거 위치 = 패키지 쪽):')
            for n in R['notams']:
                on = '**창 안 활성** ' + ', '.join(f"{z(x)}~{z(y)}" for x, y in n['active']) if n['active'] else '창 밖'
                ef = '; '.join(x['why'] for x in n['effects'])
                L.append(f"  - {n['nid']} (p.{n['page']}) {on} — {ef}  `{n['body'][:140]}`")
        L.append('')
    return '\n'.join(L)


def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else HERE
    F0, res = read_f2(src)
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}_F2"
    with open(os.path.join(out, name + '.json'), 'w', encoding='utf-8') as fp:
        json.dump(res, fp, ensure_ascii=False, indent=1, default=str)
    with open(os.path.join(out, name + '.md'), 'w', encoding='utf-8') as fp:
        fp.write(to_md(F0, res))
    print(os.path.join(out, name + '.md'))


if __name__ == '__main__':
    main()
