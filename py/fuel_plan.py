"""[Rev2] F0단계 — OFP에서 연료·플랜 정보와 공항 역할별 시간 창 읽기.

사용: python fuel_plan.py <패키지.pdf> [출력폴더]
  → <콜사인>_<출발>-<도착>_F0.json  (프로그램용)
  → <콜사인>_<출발>-<도착>_F0.md    (기장님 대조용: 값 · 근거 위치(패키지 쪽·OFP 줄))

원칙(R2-3, R2-11): 값마다 '어디서 읽었는지'(패키지 쪽, OFP 원문 줄)를 같이 남긴다.
OFP 연료 단위는 100LBS (헤더 UNIT 칸으로 확인). 시간 창 규칙은 연료영향_판정기준.md 3절.
"""
import json, os, re, sys
from datetime import datetime, timedelta

import pymupdf

HOUR = timedelta(hours=1)
FUEL_ROWS = ['TRIP', 'ALTN', 'FINAL RES', 'CONT', 'REFILE RES', 'ETP RES', 'RQD TAKEOFF',
             'DISC', 'TANKERING', 'PLN TAKEOFF', 'TAXI', 'RAMP OUT', 'FOD']


class Src:
    """패키지 텍스트 + 쪽 번호 찾기 (근거 위치용)."""
    def __init__(self, doc):
        self.pages = [doc[p].get_text() for p in range(doc.page_count)]

    def find(self, pattern, flags=re.M, pages=None):
        """첫 일치 → (match, 쪽번호(1부터), 원문 줄)."""
        for i in (pages or range(len(self.pages))):
            m = re.search(pattern, self.pages[i], flags)
            if m:
                s = self.pages[i]
                a = s.rfind('\n', 0, m.start()) + 1
                b = s.find('\n', m.end()); b = len(s) if b < 0 else b
                return m, i + 1, ' / '.join(x.strip() for x in s[a:b].splitlines() if x.strip())
        return None, None, None

    def find_all(self, pattern, flags=re.M):
        out = []
        for i, s in enumerate(self.pages):
            for m in re.finditer(pattern, s, flags):
                out.append((m, i + 1))
        return out


def hm(s):
    """'05.23' 또는 '0523' → timedelta."""
    s = s.replace('.', '').zfill(4)
    return timedelta(hours=int(s[:2]), minutes=int(s[2:]))


def z(dt):
    return dt.strftime('%d/%H%MZ') if dt else '—'


def read_f0(path):
    doc = pymupdf.open(path)
    S = Src(doc)
    R = {'file': os.path.basename(path), 'evidence': {}}
    ev = R['evidence']

    def put(key, value, page, line):
        R[key] = value
        ev[key] = {'page': page, 'line': line}

    # ── 편·기체
    m, p, l = S.find(r'FLIGHT RELEASE\s+(\w+)\s+([A-Z]{4})/([A-Z]{4})')
    put('flight', {'callsign': m.group(1), 'dep': m.group(2), 'dest': m.group(3)}, p, l)
    ofp_page = p - 1
    m, p, l = S.find(r'^(78\d)\s+(HL\d{4})\s+\S+\s+(\S+)\s+(\S+).*?(\d+LBS)\s*$')
    actype = {'781': '787-10', '789': '787-9', '788': '787-8'}.get(m.group(1), m.group(1))
    put('aircraft', {'code': m.group(1), 'type': actype, 'reg': m.group(2), 'route_id': m.group(4)}, p, l)
    unit = int(m.group(5)[:-3])                      # 100LBS → 100
    put('unit_lbs', unit, p, l)
    m, p, l = S.find(r'CFP PLAN\s+(\d+)')
    put('plan_no', m.group(1), p, l)
    m, p, l = S.find(r'ATTN CAPT\.\s+(.*)$')
    put('attn', m.group(1).split() if m else [], p, l)

    # ── 연료 줄 (단위 lbs로 환산, 시간은 hh:mm)
    fuel = {}
    for row in FUEL_ROWS:
        if row == 'ALTN':
            pat = r'^\s*ALTN/([A-Z]{4})\s+(\d{4})\s+(\d{2}\.\d{2})'
        elif row == 'CONT':
            pat = r'^\s*(\d+) PCT CONT\s+(\d{4})\s+(\d{2}\.\d{2})'
        elif row == 'TAXI':
            pat = r'^\s*TAXI\s+(\d{4})()'
        else:
            pat = r'^\s*' + re.escape(row) + r'\s+(\d{4})\s+(\d{2}\.\d{2})'
        m, p, l = S.find(pat, pages=[ofp_page])
        if not m:
            continue
        g = m.groups()
        if row == 'ALTN':
            fuel['ALTN'] = {'airport': g[0], 'lbs': int(g[1]) * unit, 'time': g[2].replace('.', ':')}
        elif row == 'CONT':
            fuel['CONT'] = {'pct': int(g[0]), 'lbs': int(g[1]) * unit, 'time': g[2].replace('.', ':')}
        else:
            fuel[row] = {'lbs': int(g[0]) * unit}
            if g[1]:
                fuel[row]['time'] = g[1].replace('.', ':')
        ev['fuel.' + row] = {'page': p, 'line': l}
    R['fuel'] = fuel
    if 'FOD' in fuel and 'ALTN' in fuel and 'FINAL RES' in fuel:     # R2-8 목적지 여유 연료
        R['dest_margin_lbs'] = fuel['FOD']['lbs'] - fuel['ALTN']['lbs'] - fuel['FINAL RES']['lbs']

    # ── 중량 (5자리, ×unit)
    wt = {}
    for k in ['ZFW', 'MZFW', 'TOW', 'MTOW', 'LDW', 'MLDW', 'AGTOW', 'TCAP']:
        m, p, l = S.find(r'\b' + k + r'\s+(\d{5})\b', pages=[ofp_page])
        if m:
            wt[k] = int(m.group(1)) * unit
            ev['weight.' + k] = {'page': p, 'line': l}
    R['weights'] = wt

    # ── 시각: ETD/ETA + DOF
    m, p, l = S.find(r'ETD\s+([A-Z]{4})\s+(\d{4})Z\s+ETA\s+([A-Z]{4})\s+(\d{4})Z')
    etd_s, eta_s = m.group(2), m.group(4)
    ev['etd_eta'] = {'page': p, 'line': l}
    m2, p2, l2 = S.find(r'DOF/(\d{2})(\d{2})(\d{2})')
    yy, mm, dd = m2.groups()
    ev['dof'] = {'page': p2, 'line': l2}
    base = datetime(2000 + int(yy), int(mm), int(dd))
    etd = base + hm(etd_s)
    eta = base + hm(eta_s)
    if eta < etd:
        eta += timedelta(days=1)
    R['etd'], R['eta'] = etd.isoformat(), eta.isoformat()

    def at(hhmm):
        """그 비행 중의 UTC 시각(hhmm) → datetime (ETD 2시간 전보다 이르면 다음 날)."""
        t = base + hm(hhmm)
        while t < etd - 2 * HOUR:
            t += timedelta(days=1)
        return t

    # ── 목적지 교체: OFP 교체 비행시간 (창은 결정 19: 목적지 ETA+1h)
    m, p, l = S.find(r'ALTERNATE\s+-\s+1\s+([A-Z]{4})\s+\d+\s+\d+\s+(\d{4})\s+(\d{3})\s+\S+\s+(\d{2}\.\d{2})\s+(\d+)')
    if m:
        put('alternate', {'airport': m.group(1), 'dist': int(m.group(2)), 'fl': int(m.group(3)),
                          'time': m.group(4).replace('.', ':'), 'fuel_lbs': int(m.group(5))}, p, l)

    # ── 3% ERA (OFP 'CONTINGENCY ERA VALIDATION' 표, ETA는 UTC)
    m, p, l = S.find(r'3%\s+CONTINGENCY ERA VALIDATION\s*\n.*\n\s*([A-Z]{4})\s+\S+\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+\.\d{2})\s+(\d{4})')
    if m:
        put('era3', {'airport': m.group(1), 'cum_dist': int(m.group(2)), 'eta': at(m.group(7)).isoformat()}, p,
            ' '.join(l.split()) if l else l)

    # ── EDTO: 적용 시간, ERA SUITABLE 창, ETP
    m, p, l = S.find(r'(\d+) MIN EDTO APPLIED')
    if m:
        put('edto_min', int(m.group(1)), p, l)
    edto = []
    for m, p in S.find_all(r'^([A-Z]{4}) SUITABLE FROM (\d{4}) UTC / TO (\d{4}) UTC'):
        if any(e['airport'] == m.group(1) for e in edto):   # 패키지 뒤쪽(EDTO 차트 등) 중복
            continue
        a = at(m.group(2)); b = at(m.group(3))
        if b < a:
            b += timedelta(days=1)
        edto.append({'airport': m.group(1), 'from': a.isoformat(), 'to': b.isoformat(), 'page': p, 'line': m.group(0)})
    R['edto_era'] = edto
    m, p, l = S.find(r'MOST CRITICAL FUEL SCENARIO AT\s*:\s*(\S+)')
    if m:
        put('edto_critical', m.group(1), p, l)

    # ── Refile (REFILE FLT PLAN 표)
    m, p, l = S.find(r'REFILE FLT PLAN')
    if m:
        pg = S.pages[p - 1]
        rf = {}
        a = re.search(r'-\s*([A-Z]{4})\s+TO\s+([A-Z]{4})\s+-\s*(\S+)\s+TO\s+([A-Z]{4})', pg)
        rf['refile_airport'], rf['refile_point'] = a.group(2), a.group(3)
        t1 = re.search(r'[A-Z]{4}\s+TO\s+' + re.escape(rf['refile_point']) + r'\s+(\d{4})\s+(\d{2}\.\d{2})', pg)
        t2 = re.search(re.escape(rf['refile_point']) + r'\s+TO\s+' + rf['refile_airport'] + r'\s+(\d{4})\s+(\d{2}\.\d{2})', pg)
        alt = re.search(r'^\s*ALTN/([A-Z]{4})\s+(\d{4})\s+(\d{2}\.\d{2})', pg, re.M)   # 왼쪽 열 = Refile 교체 (오른쪽 열은 최종 목적지 교체)
        rf['refile_alternate'] = alt.group(1)
        rf['refile_alt_time'] = alt.group(3).replace('.', ':')
        rf['time_to_point'] = t1.group(2).replace('.', ':')
        rf['time_point_to_airport'] = t2.group(2).replace('.', ':')
        rf['refile_eta'] = (etd + hm(t1.group(2)) + hm(t2.group(2))).isoformat()
        rr = re.search(r'PLANNED R/F AT REFILE POINT\s+(\d+)', pg)
        rf['planned_rf_at_point_lbs'] = int(rr.group(1)) * unit if rr else None
        put('refile', rf, p, 'REFILE FLT PLAN (' + rf['refile_point'] + ' → ' + rf['refile_airport'] + ')')

    # ── DISPATCH RELEASE
    d = {}
    for key, pat in [('ccf', r'CCF\s*:\s*(\d+)\s*LBS'), ('tank', r'TANK\s*:\s*(\d+)\s*LBS'),
                     ('disc_reason', r'DISC FUEL DUE TO\s+(.+)$'),
                     ('stat', r'MEAN/\s*([+-]?\d+)LBS,\s*90% STAT/\s*([+-]?\d+)LBS,\s*99% STAT/\s*([+-]?\d+)LBS'),
                     ('rerelease', r'//\s*(OFP RE-RELEASED.*?)\s*//'),
                     ('mel', r'MEL / CDL ITEMS\s*\n\s*-\s*(.+)$'),
                     ('burn_adj', r'TRIP FUEL INCREASE FOR (\d+)LBS ADDITIONAL TAKE OFF WEIGHT\s*:\s*(\d+)\s*LBS')]:
        m, p, l = S.find(pat)
        if not m:
            continue
        if key == 'stat':
            d[key] = {'mean': int(m.group(1)), 'p90': int(m.group(2)), 'p99': int(m.group(3))}
        elif key == 'burn_adj':
            d[key] = {'per_lbs': int(m.group(1)), 'trip_increase': int(m.group(2))}
        elif key in ('ccf', 'tank'):
            d[key] = int(m.group(1))
        else:
            d[key] = m.group(1).strip()
        ev['dispatch.' + key] = {'page': p, 'line': l}
    R['dispatch'] = d

    # ── [ERA] 목록 (Rev1과 같은 방식) — OFP 미지정 공항 구분 (Q2)
    lst = sorted({c for c in re.findall(r'\[ERA\]\s*([A-Z]{4})/', '\n'.join(S.pages))})
    R['era_list'] = lst

    R['windows'] = windows(R)
    return R


def windows(R):
    """공항 역할별 시간 창 (판정기준 3절)."""
    f = R['flight']
    etd, eta = datetime.fromisoformat(R['etd']), datetime.fromisoformat(R['eta'])
    W = []

    def add(role, apt, a, b, rule, where):
        W.append({'role': role, 'airport': apt, 'from': a.isoformat(), 'to': b.isoformat(),
                  'rule': rule, 'where': where})

    ev = R['evidence']
    add('출발', f['dep'], etd, etd, 'ETD (Rev1 기준 EOBT~이륙)', f"OFP p.{ev['etd_eta']['page']} ETD")
    add('목적지', f['dest'], eta - HOUR, eta + HOUR, 'ETA ±1h (FOM 5.7.1, 5.7.2.2)',
        f"OFP p.{ev['etd_eta']['page']} ETA")
    altn = R['fuel'].get('ALTN', {}).get('airport')
    if altn:
        c = eta + HOUR
        add('목적지 교체', altn, c - HOUR, c + HOUR, '목적지 ETA+1h ±1h (결정 19, FOM 5.7.1)',
            f"OFP p.{ev['fuel.ALTN']['page']} ALTN/{altn}")
    rf = R.get('refile')
    if rf:
        c = datetime.fromisoformat(rf['refile_eta'])
        add('Refile 공항', rf['refile_airport'], c - HOUR, c + HOUR,
            f"Refile ETA = ETD + {rf['time_to_point']} + {rf['time_point_to_airport']}, ±1h (FOM 5.7.2.2)",
            f"OFP p.{ev['refile']['page']} REFILE FLT PLAN")
        c2 = c + HOUR
        add('Refile 교체', rf['refile_alternate'], c2 - HOUR, c2 + HOUR, 'Refile ETA+1h ±1h (결정 19 준용)',
            f"OFP p.{ev['refile']['page']} REFILE FLT PLAN ALTN/{rf['refile_alternate']}")
    for e in R['edto_era']:
        add('EDTO ERA', e['airport'], datetime.fromisoformat(e['from']), datetime.fromisoformat(e['to']),
            'SUITABLE FROM~TO (FOM 5.13.1.5)', f"OFP p.{e['page']} {e['line']}")
    e3 = R.get('era3')
    cont = R['fuel'].get('CONT', {}).get('pct')
    if e3 and cont == 3:
        c = datetime.fromisoformat(e3['eta'])
        add('3% ERA', e3['airport'], c - HOUR, c + HOUR, '3% ERA 도착 ±1h (FOM 5.6)',
            f"OFP p.{ev['era3']['page']} 3% CONTINGENCY ERA VALIDATION")
    named = {w['airport'] for w in W}
    for a in R['era_list']:
        if a not in named:
            W.append({'role': 'OFP 미지정 [ERA]', 'airport': a, 'from': None, 'to': None,
                      'rule': 'Rev1 기준 · 최대 조건부 영향 (Q2)', 'where': '패키지 [ERA] 목록'})
    return W


def to_md(R):
    f, fu, ev = R['flight'], R['fuel'], R['evidence']
    t = lambda s: z(datetime.fromisoformat(s)) if s else '—'
    L = [f"# [Rev2] F0 읽기 결과 — {f['callsign']} {f['dep']}→{f['dest']}",
         '',
         f"> 원본: `{R['file']}` · 생성 {datetime.now():%Y-%m-%d %H:%M} · 기장님 대조용 (값 · 근거 위치)",
         f"> 연료 단위: OFP `{R['unit_lbs']}LBS` → 아래는 lbs로 환산",
         '',
         '## 1. 편·기체',
         '| 항목 | 값 | 근거 위치 |', '|---|---|---|',
         f"| 편명·구간 | {f['callsign']} {f['dep']}→{f['dest']} | p.{ev['flight']['page']} `{ev['flight']['line']}` |",
         f"| 기종·등록부호 | {R['aircraft']['type']} ({R['aircraft']['code']}) · {R['aircraft']['reg']} | p.{ev['aircraft']['page']} `{ev['aircraft']['line']}` |",
         f"| CFP 플랜 번호 | {R['plan_no']} | p.{ev['plan_no']['page']} |",
         f"| ATTN CAPT. 표시 | {' '.join(R['attn']) or '—'} | p.{ev['attn']['page']} `{ev['attn']['line']}` |",
         f"| ETD / ETA | {t(R['etd'])} / {t(R['eta'])} | p.{ev['etd_eta']['page']} `{ev['etd_eta']['line']}` · DOF p.{ev['dof']['page']} |",
         '',
         '## 2. 연료',
         '| 항목 | lbs | 시간 | 근거 위치 |', '|---|---:|---|---|']
    for row in FUEL_ROWS:
        if row not in fu:
            continue
        v = fu[row]
        name = {'ALTN': f"ALTN/{v.get('airport', '')}", 'CONT': f"{v.get('pct', '')} PCT CONT"}.get(row, row)
        e = ev['fuel.' + row]
        L.append(f"| {name} | {v['lbs']:,} | {v.get('time', '')} | p.{e['page']} `{e['line']}` |")
    if 'dest_margin_lbs' in R:
        L.append(f"| **목적지 여유 연료** (FOD−ALTN−FINAL RES, R2-8) | **{R['dest_margin_lbs']:,}** | | 계산 |")
    L += ['', '## 3. 중량', '| 항목 | lbs | 한계 | 근거 위치 |', '|---|---:|---:|---|']
    w = R['weights']
    for k, lim in [('ZFW', 'MZFW'), ('TOW', 'MTOW'), ('LDW', 'MLDW')]:
        if k in w:
            L.append(f"| {k} | {w[k]:,} | {w.get(lim, 0):,} ({lim}) | p.{ev['weight.' + k]['page']} |")
    L += ['', '## 4. 교체·Refile·EDTO·3% ERA', '| 항목 | 값 | 근거 위치 |', '|---|---|---|']
    if 'alternate' in R:
        a = R['alternate']
        L.append(f"| 목적지 교체 | {a['airport']} · {a['dist']}NM · FL{a['fl']} · {a['time']} · {a['fuel_lbs']:,}lbs | p.{ev['alternate']['page']} `{ev['alternate']['line']}` |")
    if 'era3' in R:
        e3 = R['era3']
        L.append(f"| 3% ERA | {e3['airport']} · 도착 {t(e3['eta'])} (누적 {e3['cum_dist']}NM) | p.{ev['era3']['page']} `{ev['era3']['line']}` |")
    if 'edto_min' in R:
        L.append(f"| EDTO | {R['edto_min']}분 적용 · 가장 연료가 많이 드는 지점 {R.get('edto_critical', '—')} | p.{ev['edto_min']['page']} `{ev['edto_min']['line']}` |")
    for e in R['edto_era']:
        L.append(f"| EDTO ERA {e['airport']} | {t(e['from'])} ~ {t(e['to'])} | p.{e['page']} `{e['line']}` |")
    if 'refile' in R:
        r = R['refile']
        L.append(f"| Refile | 지점 {r['refile_point']} → {r['refile_airport']} (교체 {r['refile_alternate']}, {r['refile_alt_time']}) · "
                 f"ETA {t(r['refile_eta'])} = ETD+{r['time_to_point']}+{r['time_point_to_airport']} · 지점 계획 잔량 {r['planned_rf_at_point_lbs']:,}lbs | p.{ev['refile']['page']} REFILE FLT PLAN |")
    L += ['', '## 5. DISPATCH RELEASE', '| 항목 | 값 | 근거 위치 |', '|---|---|---|']
    d = R['dispatch']
    lab = {'ccf': 'CCF (DISC에 포함)', 'tank': 'TANK', 'disc_reason': 'DISC 사유', 'stat': '노선 연료 통계(실제−계획)',
           'rerelease': 'OFP 재발행', 'mel': 'MEL/CDL', 'burn_adj': '이륙중량 증가 시 TRIP 증가'}
    for k, v in d.items():
        if k == 'stat':
            v = f"평균 {v['mean']:+,} / 90% {v['p90']:+,} / 99% {v['p99']:+,} lbs"
        elif k == 'burn_adj':
            v = f"{v['per_lbs']:,}lbs당 {v['trip_increase']:,}lbs"
        elif k in ('ccf', 'tank'):
            v = f"{v:,} lbs"
        e = ev['dispatch.' + k]
        L.append(f"| {lab[k]} | {v} | p.{e['page']} `{e['line']}` |")
    L += ['', '## 6. 공항 역할별 시간 창 (판정기준 3절)', '| 역할 | 공항 | 시간 창 (UTC) | 규칙 | 근거 위치 |', '|---|---|---|---|---|']
    for w in R['windows']:
        span = f"{t(w['from'])} ~ {t(w['to'])}" if w['from'] else '—'
        L.append(f"| {w['role']} | {w['airport']} | {span} | {w['rule']} | {w['where']} |")
    return '\n'.join(L) + '\n'


def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(__file__))
    R = read_f0(src)
    f = R['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}_F0"
    with open(os.path.join(out, name + '.json'), 'w', encoding='utf-8') as fp:
        json.dump(R, fp, ensure_ascii=False, indent=1)
    with open(os.path.join(out, name + '.md'), 'w', encoding='utf-8') as fp:
        fp.write(to_md(R))
    print(os.path.join(out, name + '.md'))


if __name__ == '__main__':
    main()
