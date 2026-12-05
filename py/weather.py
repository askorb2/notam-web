"""[Rev2] F1단계 — 패키지 WEATHER BRIEFING의 TAF를 읽고, 공항 역할별 시간 창(F0)에서 가장 나쁜 값을 뽑는다.

사용: python weather.py <패키지.pdf> [출력폴더]
  → <콜사인>_<출발>-<도착>_F1.json / .md (기장님 대조용: 적용한 TAF 원문 그룹 · 쪽)

규칙
- 기본·FM·BECMG(변화 구간은 바뀌기 전/후 둘 다 가능 → 둘 다 넣음)만 '적용'.
- TEMPO·PROB는 미적용(R2-4, R2-6) → '참고'로만 따로 보여 준다.
- 바람은 평균과 Gust 중 큰 값(FOM 5.13.2.4 방식).
- 최저치와의 비교는 하지 않는다(F3). 여기서는 '그 시각 가장 나쁜 운고·시정·바람'까지만.
"""
import json, os, re, sys
from datetime import datetime, timedelta

import pymupdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fuel_plan import read_f0  # noqa: E402

SM = 1609
CHANGE = re.compile(r'^(FM\d{6}|BECMG|TEMPO|PROB\d{2})$')


# ───────────────────────── TAF 모으기 (쪽 번호 포함)
def collect_tafs(doc):
    """[(icao, issue, [(token, page)...], raw_lines[(page,line)])] — 같은 TAF 반복은 하나로, 같은 공항은 가장 최근 발표만."""
    lines = []
    for p in range(doc.page_count):
        for l in doc[p].get_text().splitlines():
            lines.append((p + 1, l.rstrip()))
    out = {}
    i = 0
    while i < len(lines):
        p, l = lines[i]
        m = re.match(r'^TAF(?:\s+(?:AMD|COR))?\s+([A-Z]{4})\s+(\d{6})Z\s', l)
        if not m:
            i += 1
            continue
        raw = [(p, l)]
        j = i + 1
        while j < len(lines):
            pj, lj = lines[j]
            s = lj.strip()
            if not s or s.startswith('TAF ') or s.startswith('---') or re.match(r'^Page \d+$', s) or s.startswith('=== '):
                if re.match(r'^Page \d+$', s):          # 쪽 바뀜: 다음 쪽에서 이어질 수 있음
                    j += 1
                    continue
                break
            raw.append((pj, lj))
            j += 1
        icao, issue = m.group(1), m.group(2)
        if icao not in out or issue > out[icao]['issue']:
            out[icao] = {'icao': icao, 'issue': issue, 'raw': raw, 'amd': ' AMD ' in l}
        i = j
    return out


# ───────────────────────── 요소 해석
def parse_elems(tokens):
    e = {}
    clouds = []
    wx = []
    for t in tokens:
        if re.match(r'^(\d{3}|VRB)\d{2,3}(G\d{2,3})?(KT|MPS)$', t):
            m = re.match(r'^(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)$', t)
            k = 1.944 if m.group(4) == 'MPS' else 1
            spd = round(int(m.group(2)) * k)
            gst = round(int(m.group(3)) * k) if m.group(3) else None
            e['wind'] = {'dir': m.group(1), 'spd': spd, 'gust': gst, 'max': max(spd, gst or 0), 'raw': t}
        elif t == 'CAVOK':
            e['vis'] = 10000; e['vis_raw'] = t; e['ceiling'] = None; e['cloud_raw'] = 'CAVOK'
        elif re.match(r'^\d{4}$', t):
            e['vis'] = int(t); e['vis_raw'] = t
        elif re.match(r'^P?\d+(/\d+)?SM$', t) or re.match(r'^\d+\s\d/\dSM$', t):
            v = t.replace('SM', '').replace('P', '')
            val = eval(v) if '/' in v else int(v)   # noqa: S307 — 숫자/분수만 (정규식 통과)
            e['vis'] = 10000 if t.startswith('P6') else round(val * SM); e['vis_raw'] = t
        elif re.match(r'^(FEW|SCT|BKN|OVC|VV)(\d{3}|///)(CB|TCU)?$', t):
            clouds.append(t)
        elif t in ('NSC', 'SKC', 'NCD'):
            clouds.append(t)
        elif re.match(r'^[-+]?(VC)?(MI|BC|PR|DR|BL|SH|TS|FZ)?(DZ|RA|SN|SG|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PO|SQ|FC|SS|DS)+$', t) or t in ('TS', 'VCSH', 'VCTS', 'NSW'):
            wx.append(t)
    if clouds:
        ceil = None
        for c in clouds:
            m = re.match(r'^(BKN|OVC|VV)(\d{3})', c)
            if m:
                h = int(m.group(2)) * 100
                ceil = h if ceil is None else min(ceil, h)
        e['ceiling'] = ceil
        e['cloud_raw'] = ' '.join(clouds)
    if wx:
        e['wx'] = ' '.join(wx)
    return e


def dt_of(base, ddhh, mm='00'):
    """TAF의 DDHH(mm) → datetime (발표 월 기준, 월 넘김 처리)."""
    d, h = int(ddhh[:2]), int(ddhh[2:4])
    base = base.replace(hour=0, minute=0, second=0)
    t = base.replace(day=1) +timedelta(days=d - 1, hours=h, minutes=int(mm))
    if d < base.day - 15:                      # 다음 달로 넘어감
        nm = (base.replace(day=28) + timedelta(days=4)).replace(day=1)
        t = nm + timedelta(days=d - 1, hours=h, minutes=int(mm))
    return t


def build_timeline(taf, base):
    """TAF → 적용 구간 [(from, to, elems, kind, raw, page)] + 참고 [(from,to,elems,kind,raw,page)]."""
    toks = []
    for p, l in taf['raw']:
        for t in l.split():
            toks.append((t, p))
    # 헤더 건너뛰기: TAF [AMD] ICAO DDHHMMZ DDHH/DDHH
    k = 0
    while k < len(toks) and not re.match(r'^\d{4}/\d{4}$', toks[k][0]):
        k += 1
    vf, vt = toks[k][0].split('/')
    v_from, v_to = dt_of(base, vf), dt_of(base, vt)
    # 그룹 나누기
    groups = []
    cur = {'kind': 'BASE', 'toks': [], 'page': toks[k][1]}
    k += 1
    while k < len(toks):
        t, p = toks[k]
        if t.startswith('RMK'):
            break
        if CHANGE.match(t):
            groups.append(cur)
            cur = {'kind': t, 'toks': [], 'page': p}
            if t.startswith('PROB') and k + 1 < len(toks) and toks[k + 1][0] == 'TEMPO':
                cur['kind'] = t + ' TEMPO'; k += 1
        else:
            cur['toks'].append(t)
        k += 1
    groups.append(cur)

    applied, ref = [], []
    state = {}
    seg_start = v_from
    seg_raw, seg_page = None, None
    for g in groups:
        kind, tk = g['kind'], g['toks']
        per = next((x for x in tk if re.match(r'^\d{4}/\d{4}$', x)), None)
        el = parse_elems([x for x in tk if x != per and not re.match(r'^T[XN]', x)])
        raw = (g['kind'] + ' ' + ' '.join(tk)).strip() if kind != 'BASE' else 'BASE ' + ' '.join(tk)
        if kind == 'BASE':
            state = el; seg_raw, seg_page = raw, g['page']
        elif kind.startswith('FM'):
            t0 = dt_of(base, kind[2:6], kind[6:8])
            applied.append((seg_start, t0, dict(state), seg_raw, seg_page))
            state = el; seg_start = t0; seg_raw, seg_page = raw, g['page']
        elif kind == 'BECMG':
            a, b = per.split('/')
            t0, t1 = dt_of(base, a), dt_of(base, b)
            applied.append((seg_start, t0, dict(state), seg_raw, seg_page))
            new = dict(state); new.update(el)
            # 변화 구간: 전·후 둘 다 가능 → 두 상태를 모두 같은 구간에 올림
            applied.append((t0, t1, dict(state), seg_raw + ' (BECMG 진행 중 이전 값)', seg_page))
            applied.append((t0, t1, new, raw, g['page']))
            state = new; seg_start = t1; seg_raw, seg_page = raw + ' (이후 지속)', g['page']
        else:                                   # TEMPO / PROB — 미적용, 참고
            a, b = per.split('/')
            ref.append((dt_of(base, a), dt_of(base, b), el, raw, g['page']))
    applied.append((seg_start, v_to, dict(state), seg_raw, seg_page))
    return v_from, v_to, [x for x in applied if x[1] > x[0]], ref


def worst(segs, a, b):
    """시간 창 [a,b]와 겹치는 구간들 중 가장 나쁜 운고·시정·바람 + 그 원문."""
    hit = [s for s in segs if s[0] < b and s[1] > a]
    W = {'ceiling': None, 'vis': None, 'wind': None, 'groups': []}
    for s0, s1, el, raw, page in hit:
        W['groups'].append({'from': s0.isoformat(), 'to': s1.isoformat(), 'raw': raw, 'page': page})
        c = el.get('ceiling')
        if c is not None and (W['ceiling'] is None or c < W['ceiling']['ft']):
            W['ceiling'] = {'ft': c, 'raw': el.get('cloud_raw'), 'group': raw}
        v = el.get('vis')
        if v is not None and (W['vis'] is None or v < W['vis']['m']):
            W['vis'] = {'m': v, 'raw': el.get('vis_raw'), 'wx': el.get('wx'), 'group': raw}
        w = el.get('wind')
        if w and (W['wind'] is None or w['max'] > W['wind']['max']):
            W['wind'] = dict(w, group=raw)
    return W


def read_f1(path):
    F0 = read_f0(path)
    doc = pymupdf.open(path)
    tafs = collect_tafs(doc)
    etd = datetime.fromisoformat(F0['etd'])
    res = []
    for w in F0['windows']:
        apt = w['airport']
        row = {'role': w['role'], 'airport': apt, 'from': w['from'], 'to': w['to'], 'window_where': w['where']}
        t = tafs.get(apt)
        if not t:
            row['note'] = '패키지에 TAF 없음'
            res.append(row); continue
        base = etd.replace(hour=0, minute=0)
        iss = dt_of(base, t['issue'][:4], t['issue'][4:6])
        vf, vt, segs, ref = build_timeline(t, iss)
        row['taf'] = {'issue': iss.isoformat(), 'valid': [vf.isoformat(), vt.isoformat()], 'amd': t['amd'],
                      'page': t['raw'][0][0], 'raw': [l for _, l in t['raw']]}
        if not w['from']:                      # OFP 미지정 [ERA] — 시간 창 없음 → 비행 시간 전체
            a, b = etd, datetime.fromisoformat(F0['eta']) + timedelta(hours=2)
            row['note'] = '시간 창 없음 → ETD~ETA+2h 전체로 봄'
        else:
            a, b = datetime.fromisoformat(w['from']), datetime.fromisoformat(w['to'])
            if a == b:                         # 출발: 한 시점 → ±1h로 넓혀 봄
                a, b = a - timedelta(hours=1), b + timedelta(hours=1)
                row['note'] = '출발은 ETD ±1h로 봄'
        if a < vf or b > vt:
            row['out_of_valid'] = True
        row['used'] = [a.isoformat(), b.isoformat()]
        row['worst'] = worst(segs, a, b)
        row['ref'] = [{'from': r0.isoformat(), 'to': r1.isoformat(), 'raw': raw, 'page': p,
                       'vis': el.get('vis'), 'ceiling': el.get('ceiling'),
                       'wind': el.get('wind', {}).get('max')}
                      for r0, r1, el, raw, p in ref if r0 < b and r1 > a]
        res.append(row)
    return F0, res


def to_md(F0, res):
    f = F0['flight']
    z = lambda s: datetime.fromisoformat(s).strftime('%d/%H%MZ') if s else '—'
    L = [f"# [Rev2] F1 기상 읽기 — {f['callsign']} {f['dep']}→{f['dest']}", '',
         f"> 원본: `{F0['file']}` · 생성 {datetime.now():%Y-%m-%d %H:%M}",
         '> 적용 = 기본·FM·BECMG(진행 중엔 전·후 둘 다). **TEMPO·PROB는 미적용**(R2-4·R2-6) → 참고 칸에만.',
         '> 운고 = 가장 낮은 BKN·OVC·VV. 바람 = 평균과 Gust 중 큰 값. 최저치 비교는 F3에서.',
         '> 패키지에는 METAR가 없음(TAF만). 출발 전 최신 기상은 별도 확인(패키지 ATTENTION 문구).', '',
         '## 1. 요약', '',
         '| 역할 | 공항 | 시간 창 | 가장 나쁜 운고 | 가장 나쁜 시정 | 최대 바람 | 참고(미적용 TEMPO·PROB) | 근거 위치 |',
         '|---|---|---|---|---|---|---|---|']
    note_star = True
    for r in res:
        if 'worst' not in r:
            L.append(f"| {r['role']} | {r['airport']} | {z(r['from'])}~{z(r['to'])} | — | — | — | — | {r.get('note','')} |")
            continue
        w = r['worst']
        c = f"{w['ceiling']['ft']:,}ft ({w['ceiling']['raw']})" if w['ceiling'] else '없음 (BKN 이상 구름 없음)'
        v = f"{w['vis']['m']:,}m ({w['vis']['raw']}{' ' + w['vis']['wx'] if w['vis'].get('wx') else ''})" if w['vis'] else '—'
        wd = f"{w['wind']['max']}kt ({w['wind']['raw']})" if w['wind'] else '—'
        rf = '<br>'.join(f"{x['raw']}" for x in r['ref']) or '—'
        span = f"{z(r['used'][0])}~{z(r['used'][1])}" + ('' if r['from'] and r['from'] != r['to'] else ' *')
        flag = ' ⚠TAF 범위 밖 포함' if r.get('out_of_valid') else ''
        t = r['taf']
        L.append(f"| {r['role']} | {r['airport']} | {span}{flag} | {c} | {v} | {wd} | {rf} | "
                 f"TAF{' AMD' if t['amd'] else ''} {z(t['issue'])} p.{t['page']} |")
    L += ['', '\* 출발은 ETD ±1h, OFP 미지정 [ERA]는 시간 창이 없어 ETD~ETA+2h 전체로 봄.']
    L += ['', '## 2. 공항별 근거 (적용한 TAF 그룹)', '']
    for r in res:
        if 'worst' not in r:
            continue
        t = r['taf']
        L.append(f"### {r['role']} {r['airport']}  ·  창 {z(r['used'][0])}~{z(r['used'][1])}" + (f"  ({r['note']})" if r.get('note') else ''))
        L.append(f"- 시간 창 근거: {r['window_where']}")
        L.append(f"- TAF: 발표 {z(t['issue'])}, 유효 {z(t['valid'][0])}~{z(t['valid'][1])}, 패키지 p.{t['page']}")
        L.append('- 창과 겹치는 적용 그룹:')
        for g in r['worst']['groups']:
            L.append(f"  - {z(g['from'])}~{z(g['to'])} `{g['raw']}` (p.{g['page']})")
        if r['ref']:
            L.append('- 참고(미적용):')
            for x in r['ref']:
                L.append(f"  - {z(x['from'])}~{z(x['to'])} `{x['raw']}` (p.{x['page']})")
        L.append('')
    return '\n'.join(L)


def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(__file__))
    F0, res = read_f1(src)
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}_F1"
    with open(os.path.join(out, name + '.json'), 'w', encoding='utf-8') as fp:
        json.dump(res, fp, ensure_ascii=False, indent=1)
    with open(os.path.join(out, name + '.md'), 'w', encoding='utf-8') as fp:
        fp.write(to_md(F0, res))
    print(os.path.join(out, name + '.md'))


if __name__ == '__main__':
    main()
