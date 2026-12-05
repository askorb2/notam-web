"""[Rev2] F3단계 — 기상 기준 검증 (경로 ①): F1 가장 나쁜 예보 × F2 쓸 수 있는 접근·시설 수 × 접근 최저치.

사용: python f3_check.py <패키지.pdf> [출력폴더]  → <콜사인>_<출발>-<도착>_F3.json / .md

기준 (근거만 표시, 연료 결론은 쓰지 않음 — R2-3)
- 착륙 최저치(목적지·Refile 공항·출발·EDTO ERA의 EEP 전): 쓸 수 있는 접근 중 가장 낮은 최저치 이상인가 (FOM 5.7.1, 5.13.5.2)
- 교체 최저치(목적지 교체·Refile 교체·3% ERA·EDTO ERA 출발 전): FOM 4.1.3.9 (4-11쪽)
    시설 2개: 서로 다른 활주로 끝 두 접근 중 높은 쪽 +200ft / +800m
    시설 1개: 가장 낮은 접근 +400ft / +1,600m
    GPS 기반 접근은 몇 개라도 1개(Note 2) → 두 접근 중 GPS는 최대 하나
- 최저치가 범위(자동 판독: 낮은 값~높은 값)면: 높은 값으로도 충족 → '충족', 낮은 값으로도 미달 → '미충족', 그 사이 → '차트로 확인'
- 운고 = BKN·OVC·VV 중 가장 낮은 것(없으면 무한). 시정은 예보 시정과 최저치(RVR 포함)를 그대로 비교(근사).
"""
import json, os, sys
from datetime import datetime
from itertools import combinations

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from runway_status import read_f2   # noqa: E402
from weather import read_f1         # noqa: E402

LANDING = {'목적지', 'Refile 공항', '출발'}
ALTERNATE = {'목적지 교체', 'Refile 교체', '3% ERA'}


def base(n):
    return n.upper().split(' (')[0].strip()


def usable_minima(R, M):
    """F2에서 남은 접근만, 최저치 붙여서."""
    ok = {}
    for e, E in R.get('ends', {}).items():
        for n in E['ground_ok'] + E['gps_ok']:
            ok[base(n)] = (e, n in E['ground_ok'])
    rows = []
    for a in M['approaches']:
        k = base(a['name'])
        if k in ok and a.get('h_ft') is not None:
            e, g = ok[k]
            rows.append({'name': a['name'], 'end': e, 'ground': g, 'h': a['h_ft'], 'vis': a.get('vis_m'),
                         'h_hi': a.get('h_high') or a['h_ft'], 'vis_hi': a.get('vis_high') or a.get('vis_m'),
                         'src': a['src']})
    return rows


def best_per_end(rows):
    by = {}
    for r in rows:
        if r['end'] not in by or r['h'] < by[r['end']]['h']:
            by[r['end']] = r
    return list(by.values())


def requirement(rows, nfac):
    """(필요 운고 낮은/높은, 필요 시정 낮은/높은, 사용 접근, 식)"""
    if not rows:
        return None
    if nfac is None:            # 착륙 최저치
        r = min(rows, key=lambda x: x['h'])
        return {'h': r['h'], 'h_hi': r['h_hi'], 'v': r['vis'], 'v_hi': r['vis_hi'], 'used': [r],
                'formula': f"착륙 최저치 = 가장 낮은 접근 {r['name']} H {r['h']}ft"}
    ends = best_per_end(rows)
    if nfac >= 2 and len(ends) >= 2:
        best = None
        for a, b in combinations(ends, 2):
            if not a['ground'] and not b['ground']:
                continue                                   # GPS 둘은 시설 1개
            hi = max(a['h'], b['h'])
            if best is None or hi < best[0]:
                best = (hi, a, b)
        if best:
            _, a, b = best
            return {'h': max(a['h'], b['h']) + 200, 'h_hi': max(a['h_hi'], b['h_hi']) + 200,
                    'v': (max(a['vis'] or 0, b['vis'] or 0) + 800) if a['vis'] and b['vis'] else None,
                    'v_hi': (max(a['vis_hi'] or 0, b['vis_hi'] or 0) + 800) if a['vis_hi'] and b['vis_hi'] else None,
                    'used': [a, b],
                    'formula': f"시설 2개: {a['name']}(H {a['h']}) · {b['name']}(H {b['h']}) 중 높은 쪽 +200ft / 시정 +800m"}
    r = min(ends, key=lambda x: x['h'])
    return {'h': r['h'] + 400, 'h_hi': r['h_hi'] + 400, 'v': (r['vis'] + 1600) if r['vis'] else None,
            'v_hi': (r['vis_hi'] + 1600) if r['vis_hi'] else None, 'used': [r],
            'formula': f"시설 1개: {r['name']}(H {r['h']}) +400ft / 시정 +1,600m"}


def verdict(req, wx):
    ceil = wx['ceiling']['ft'] if wx.get('ceiling') else 99999
    vis = wx['vis']['m'] if wx.get('vis') else None
    if vis is None:
        return '예보 시정 없음'

    def ok(h, v):
        return ceil >= h and (v is None or vis >= v)
    if ok(req['h_hi'], req['v_hi'] or req['v']):
        res = '충족'
    elif not ok(req['h'], req['v']):
        res = '미충족'
    else:
        res = '차트로 확인 (최저치 범위 안)'
    if req['v'] is None:
        res += ' · 시정 최저치 자료 없음(운고만 비교)'
    return res


def check(R, W, M):
    role = R['role']
    out = {'role': role, 'airport': R['airport'], 'from': R['from'], 'to': R['to']}
    if not M or 'ends' not in R:
        out['result'] = '최저치 또는 접근 목록 자료 없음'
        return out
    if 'worst' not in W:
        out['result'] = '예보(TAF) 없음'
        return out
    rows = usable_minima(R, M)
    wx = W['worst']
    out['wx'] = {'ceiling': wx['ceiling'], 'vis': wx['vis']}
    out['facility'] = R['facility']
    checks = []
    fac = R['facility']['count']
    q6 = '추후 확인' in R['facility']['verdict']
    kinds = []
    if role in LANDING:
        kinds.append(('착륙 최저치', None, 'FOM 5.7.1 (5-32쪽)'))
    if role in ALTERNATE:
        if q6:
            kinds += [('교체 최저치 (Q6: 시설 2개로 보면)', 2, 'FOM 4.1.3.9 (4-11쪽)'),
                      ('교체 최저치 (Q6: 시설 1개로 보면)', 1, 'FOM 4.1.3.9 (4-11쪽)')]
        else:
            kinds.append(('교체 최저치', fac, 'FOM 4.1.3.9 (4-11쪽)'))
    if role == 'EDTO ERA':
        n = 1 if q6 else fac
        kinds += [('EDTO ERA 출발 전 (교체 최저치)', n, 'FOM 5.13.2.4 (5-61쪽) · 4.1.3.9'),
                  ('EDTO ERA EEP 전 (착륙 최저치)', None, 'FOM 5.13.5.2 (5-65쪽)')]
    for label, n, ref in kinds:
        req = requirement(rows, n)
        if not req:
            checks.append({'label': label, 'result': '쓸 수 있는 접근의 최저치 자료 없음', 'ref': ref})
            continue
        checks.append({'label': label, 'ref': ref, 'formula': req['formula'],
                       'need_ceiling': [req['h'], req['h_hi']], 'need_vis': [req['v'], req['v_hi']],
                       'used': [{'name': u['name'], 'h': u['h'], 'h_hi': u['h_hi'], 'vis': u['vis'], 'src': u['src']} for u in req['used']],
                       'result': verdict(req, wx)})
    out['checks'] = checks
    return out


def run(pdf):
    F0, f2 = read_f2(pdf)
    _, f1 = read_f1(pdf)
    W = {(w['role'], w['airport']): w for w in f1}
    res = []
    for R in f2:
        from datapath import data_file
        p = data_file('공항최저치', R['airport'])
        M = json.load(open(p, encoding='utf-8')) if p else None
        res.append(check(R, W.get((R['role'], R['airport']), {}), M))
    return F0, res


def rng(a, b, unit):
    if a is None:
        return '—'
    return f"{a:,}{unit}" if a == b or b is None else f"{a:,}~{b:,}{unit}"


def to_md(F0, res):
    f = F0['flight']
    z = lambda s: datetime.fromisoformat(s).strftime('%d/%H%MZ')
    L = [f"# [Rev2] F3 기상 기준 검증 — {f['callsign']} {f['dep']}→{f['dest']}", '',
         f"> 원본 `{F0['file']}` · 생성 {datetime.now():%Y-%m-%d %H:%M} · 예보 = F1(TEMPO·PROB 미적용), 접근·시설 수 = F2, 최저치 = `공항최저치/`",
         '> 최저치 범위(낮은~높은)는 FAA 차트 자동 판독의 불확실성(LPV·선회 값이 섞일 수 있음). 높은 값으로도 충족이면 **충족**.',
         '> 연료 결론은 쓰지 않음(R2-3). 이 표는 "전제가 성립하는가"의 근거.', '',
         '## 1. 요약', '', '| 역할 | 공항 | 시간 창 | 예보 가장 나쁜 운고 / 시정 | 확인 항목 | 필요 운고 / 시정 | 결과 |', '|---|---|---|---|---|---|---|']
    for r in res:
        if 'checks' not in r:
            L.append(f"| {r['role']} | {r['airport']} | {z(r['from'])}~{z(r['to'])} | — | — | — | {r['result']} |")
            continue
        w = r['wx']
        wxs = f"{(str(w['ceiling']['ft']) + 'ft') if w['ceiling'] else '없음'} / {w['vis']['m']:,}m" if w.get('vis') else '—'
        for i, c in enumerate(r['checks']):
            need = f"{rng(*c['need_ceiling'], 'ft')} / {rng(*c['need_vis'], 'm')}" if 'need_ceiling' in c else '—'
            L.append(f"| {r['role'] if i == 0 else ''} | {r['airport'] if i == 0 else ''} | {z(r['from']) + '~' + z(r['to']) if i == 0 else ''} | "
                     f"{wxs if i == 0 else ''} | {c['label']} | {need} | **{c['result']}** |")
    L += ['', '## 2. 근거', '']
    for r in res:
        if 'checks' not in r:
            continue
        L.append(f"### {r['role']} {r['airport']} · {z(r['from'])}~{z(r['to'])}")
        w = r['wx']
        if w.get('ceiling'):
            L.append(f"- 예보 운고: {w['ceiling']['ft']:,}ft (`{w['ceiling']['group']}`)")
        else:
            L.append('- 예보 운고: BKN 이상 구름 없음')
        if w.get('vis'):
            L.append(f"- 예보 시정: {w['vis']['m']:,}m (`{w['vis']['group']}`)")
        L.append(f"- 시설 수(F2): {r['facility']['count']} → {r['facility']['verdict']}")
        for c in r['checks']:
            L.append(f"- **{c['label']}** — {c['result']}  (근거: {c['ref']})")
            if 'formula' in c:
                L.append(f"  - 계산: {c['formula']} → 필요 운고 {rng(*c['need_ceiling'], 'ft')}, 시정 {rng(*c['need_vis'], 'm')}")
                for u in c['used']:
                    L.append(f"  - 접근 {u['name']}: H {rng(u['h'], u['h_hi'], 'ft')}, 시정 {u['vis'] or '?'}m — 출처 {u['src']}")
        L.append('')
    return '\n'.join(L)


def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else HERE
    F0, res = run(src)
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}_F3"
    json.dump(res, open(os.path.join(out, name + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    open(os.path.join(out, name + '.md'), 'w', encoding='utf-8').write(to_md(F0, res))
    print(os.path.join(out, name + '.md'))


if __name__ == '__main__':
    main()
