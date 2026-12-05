"""[Rev2] FA — 노탐마다 '연료 영향: 결론 · 판단 근거 · 근거 위치'를 패키지 PDF에 표시 (R2-10·R2-11).

사용: python fa_mark.py <패키지.pdf> <Rev1 덤프.json> <Rev2 주석 전체본.pdf> [출력폴더]
  - Rev2 주석 전체본 = NOTAM_DUMP=<덤프> python notam_annotate.py <패키지> <임시.pdf> 가 만든 '<임시>_전체.pdf'
  → <콜사인>_<출발>-<도착>_Rev2연료.pdf (전체본 + 노탐마다 연료 배지·팝업 + 맨 끝 요약 쪽)
  → <콜사인>_<출발>-<도착>_FA.json / .md

판정 합치기 (연료영향_판정기준.md v1.0)
- ① 활주로·접근 (F2): 노탐 하나를 뺐을 때와 넣었을 때의 시설 수를 비교(한계 효과)
    교체 역할: 시설 2개 이상 → 1개 이하로 떨어지면 영향 있음, 같은 등급이면 영향 없음, 'GPS 필요'만 붙으면 조건부, Q6 경우면 추후 판단
    목적지·Refile 공항: 활주로 폐쇄 → 다른 활주로가 남고 NAR(분리 활주로 2개) 유지면 영향 없음(Q8·Q9), 1개만 남으면 조건부(Q10),
                       남은 활주로의 ILS U/S·CAT II/III 불가 = 착륙 최저치 상승 → 영향 있음(Q1). 이미 폐쇄된 끝의 ILS U/S는 영향 없음
    출발: 착륙 최저치 상승 → 조건부(Q5), 활주로 폐쇄 → 조건부(지상 대기)
- ②~⑤ (F4) 그대로. Rev1 비해당 → 영향 없음
- 한 노탐이 여러 경로에 걸리면 모두 적고 맨 위는 가장 높은 것: 영향 있음 > 추후 판단 > 조건부 영향 > 영향 없음
"""
import json, os, re, sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pymupdf                                      # noqa: E402
from fuel_plan import read_f0                       # noqa: E402
import extract_notams as X                          # noqa: E402
from runway_status import evaluate, full_bodies, body, read_f2   # noqa: E402
import f4_check as F4                               # noqa: E402

RANK = {'영향 있음': 3, '추후 판단': 2, '조건부 영향': 1, '영향 없음': 0}
COLOR = {'영향 있음': (0.85, 0.1, 0.1), '추후 판단': (0.5, 0.2, 0.7), '조건부 영향': (0.9, 0.5, 0.0), '영향 없음': (0.45, 0.45, 0.45)}
ALT_ROLES = {'목적지 교체', 'Refile 교체', '3% ERA', 'EDTO ERA', 'OFP 미지정 [ERA]'}
DEST_ROLES = {'목적지', 'Refile 공항'}


def tier(R):
    if 'facility' not in R:
        return None
    if '추후 확인' in R['facility']['verdict']:
        return 'Q6'
    c = R['facility']['count']
    return 2 if c >= 2 else c


def load_notams(pdf):
    ns = X.extract(pdf)
    fb = full_bodies(pdf)
    for n in ns:
        t = fb.get(n['nid'])
        if t and len(t) > len(body(n)) + 5:
            n['text'] = (n.get('valid') or '') + ' ' + n['nid'] + ' ' + t
    return ns


def path1(F0, f2, notams):
    """① 경로: nid → [(결론, 판단 근거, 근거 위치)]"""
    out = {}
    for R in f2:
        if 'ends' not in R:
            continue
        a, b = datetime.fromisoformat(R['from']), datetime.fromisoformat(R['to'])
        from datapath import data_file
        db = json.load(open(data_file('공항접근', R['airport']), encoding='utf-8'))
        t_full = tier(R)
        for n in R['notams']:
            if not n['active']:
                continue
            effs = [x for x in n['effects'] if x['kind'] != 'note']
            nid, role = n['nid'], R['role']
            win = f"{role} {R['airport']} 창 {a:%d/%H%MZ}~{b:%d/%H%MZ}"
            mins = [x for x in n['effects'] if x['kind'] == 'note' and '최저치 변경' in x['why']]
            if not effs and mins:                     # 판정기준 ①: OCA/H·DA·MDA 상향
                closed = {e for e, E in R['ends'].items() if E['closed']}
                ends = {e for x in mins for e in x['ends']}
                nb = n['body'].upper()
                ends |= {m.group(1).zfill(2) + m.group(2) for m in re.finditer(r'RWY\s*(\d{1,2})([LRC]?)\b', nb)}   # 'RWY 7L' 같은 한 자리
                ils_left = all(any('ILS' in g.upper() for g in R['ends'][e]['ground_ok']) for e in ends if e in R['ends'])
                if ends and ends <= closed:
                    lvl, why = '영향 없음', f"{win}: 접근 최저치 변경이지만 해당 활주로가 폐쇄 중"
                elif 'LPV' in nb and not re.search(r'LNAV|VNAV|\bLOC\b|\bILS\b|\bRNP 0', nb):
                    lvl, why = '영향 없음', f"{win}: LPV 최저치만 변경 — B787은 LPV 미사용 (판정기준 3절 2)"
                elif role in DEST_ROLES and ends and ils_left and not re.search(r'\bILS\b|\bLOC\b', nb):
                    lvl, why = '영향 없음', f"{win}: RNAV·RNP 최저치 변경이지만 같은 활주로에 더 낮은 ILS가 남아 착륙 최저치는 그대로"
                elif role in DEST_ROLES:
                    lvl, why = '영향 있음', f"{win}: 접근 최저치 변경(상향 가능) → 목적지 착륙 최저치 상승 (Q1)"
                else:
                    lvl, why = '조건부 영향', f"{win}: 접근 최저치 변경(상향 가능) → 여유가 줄어듦, 예보와 대조 (F3)"
                out.setdefault(nid, []).append(('①', lvl, why, f"노탐 {nid} (p.{n['page']}) · {R['window_where']} · 판정기준 ① OCA/H·DA·MDA 상향 · F3 결과"))
                continue
            if not effs:
                continue
            why_n = '; '.join(x['why'] for x in effs)
            where = f"노탐 {nid} (p.{n['page']}) · {R['window_where']} · F2 결과 · {R['source']['기관'].split('(')[0].strip()} 접근 목록"
            kinds = {x['kind'] for x in effs}
            if role in ALT_ROLES:
                R0 = evaluate(R['airport'], role, a, b, [m for m in notams if m['nid'] != nid], db)
                t0 = tier(R0)
                if kinds <= {'app_cond'} and all((x.get('cond') or '') == 'GPS 필요' for x in effs):
                    lvl, why = '조건부 영향', f"{win}: {why_n} → 접근은 남지만 GPS가 있어야 함 (GPS 노탐·RAIM과 함께, Note 2)"
                elif kinds <= {'app_cond', 'twr_closed'}:
                    lvl, why = '영향 없음', f"{win}: {why_n} → 조건이 창과 겹치지 않음"
                elif t_full == 'Q6':
                    lvl, why = '추후 판단', f"{win}: {why_n} → 남은 끝이 같은 활주로 양쪽뿐 (Q6, 차트 확인)"
                elif t0 != t_full and (t_full in (0, 1)):
                    lvl, why = '영향 있음', f"{win}: {why_n} → 교체 최저치 시설 {t0 if t0 != 2 else '2개 이상'} → {t_full}개 (+200/800 → +400/1,600)"
                else:
                    lvl, why = '영향 없음', f"{win}: {why_n} → 시설 수 등급 그대로({R['facility']['count']}개, {R['facility']['verdict']})"
                ref = 'FOM 4.1.3.9 (4-11쪽)' + (' · 5.13.2.4 (5-61쪽)' if role == 'EDTO ERA' else '')
            elif role in DEST_ROLES:
                closed_ends = {e for e, E in R['ends'].items() if E['closed']}
                phys = R['facility']['physical_runways']
                if 'rwy_closed' in kinds or ('app_out' in kinds and any(x.get('match') == 'ALL' for x in effs)):
                    if not R['usable_ends']:
                        lvl, why = '영향 있음', f"{win}: {why_n} → 쓸 수 있는 활주로 없음"
                    elif len(phys) == 1:
                        lvl, why = '조건부 영향', f"{win}: {why_n} → 활주로 1개({phys[0]})만 남음 → 지연·홀딩 (Q10)"
                    else:
                        lvl, why = '영향 없음', f"{win}: {why_n} → 다른 활주로({', '.join(phys)}) 접근 가능, NAR 조건 유지 (Q8·Q9)"
                    ref = 'FOM 5.7.2.2 (5-34쪽) · Q8·Q9·Q10'
                else:
                    ends = {e for x in effs for e in x['ends']}
                    if ends and ends <= closed_ends:
                        lvl, why = '영향 없음', f"{win}: {why_n} → 해당 활주로가 이미 폐쇄되어 따로 영향 없음"
                    elif kinds <= {'app_cond'}:
                        lvl, why = '조건부 영향', f"{win}: {why_n} → 조건부 사용"
                    else:
                        lvl, why = '영향 있음', f"{win}: {why_n} → 목적지 착륙 최저치 상승 (Q1)"
                    ref = 'FOM 5.7.1 (5-32쪽) · Q1'
            else:                                                  # 출발
                lvl, why = '조건부 영향', f"{win}: {why_n} → 출발 공항 (착륙 최저치 상승·출발 활주로 감소)"
                ref = 'FOM 5.7.3.2 (5-37쪽) · Q5'
            out.setdefault(nid, []).append(('①', lvl, why, f"{where} · {ref}"))
    return out


def merge(F0, f2, rows4, dump, notams):
    V = {}
    for nid, lst in path1(F0, f2, notams).items():
        V.setdefault(nid, []).extend(lst)
    for r in rows4:
        if r['cat'] in ('①',) or r['nid'].startswith('(F2)'):
            continue
        cat = '기타' if r['cat'] == '기타' else r['cat']
        V.setdefault(r['nid'], []).append((cat, r['level'], r['why'], f"노탐 {r['nid']} (p.{r['page']}) · {r['ref']}"))
    res = {}
    for n in dump['notams']:
        nid = n['nid']
        lst = V.get(nid, [])
        if not lst:
            lv = F4.rev1_level(n.get('eval'))
            why = (n.get('eval') or ['—'])[-1].replace('▶ 평가: ', '')
            lst = [('—', '영향 없음', f"Rev1 {lv}: {why}" if lv == '비해당' else f"Rev1 {lv} — 연료 경로 ①~⑤에 해당하는 내용 없음",
                    f"노탐 {nid} (p.{n['page']}) · 판정기준 3절")]
        top = max(lst, key=lambda x: RANK[x[1]])
        res[nid] = {'page': n['page'], 'level': top[1], 'paths': [x[0] for x in lst if x[1] == top[1]],
                    'items': [{'path': p, 'level': l, 'why': w, 'where': wh} for p, l, w, wh in lst]}
    return res


def mark_pdf(src_full, pdf, res, out_pdf, F0):
    import notam_annotate as NA
    import pkg_mark as PM
    orig = pymupdf.open(pdf)
    blocks = NA.notam_blocks(orig)
    doc = pymupdf.open(src_full)
    n = 0
    for nid, (pno, rect, _t) in blocks.items():
        if nid not in res or pno >= doc.page_count:
            continue
        r = res[nid]
        page = doc[pno]
        lab = '연료 ' + r['level'].replace(' 영향', '').replace('영향 ', '')
        PM.badge(page, rect.x1 + 12, rect.y0 + 15, lab, COLOR[r['level']], NA.ktext)
        lines = [f"【연료 영향】 {r['level']}  ({'·'.join(r['paths'])})", '']
        for it in sorted(r['items'], key=lambda x: -RANK[x['level']]):
            lines += [f"[{it['path']}] 결론: {it['level']}", f"  판단 근거: {it['why']}", f"  근거 위치: {it['where']}", '']
        a = page.add_text_annot(pymupdf.Point(rect.x1 - 12, rect.y0 + 16), '\n'.join(lines), icon='Comment')
        a.set_colors(stroke=COLOR[r['level']]); a.set_info(title=f'연료 영향 {nid}'); a.update()
        n += 1
    # 맨 끝 요약 쪽
    f = F0['flight']
    pg = doc.new_page(width=842, height=1190)
    NA.ktext(pg, (40, 50), f"[Rev2] 연료 영향 요약 — {f['callsign']} {f['dep']}→{f['dest']}", 15, (0.1, 0.2, 0.5))
    NA.ktext(pg, (40, 70), '결론 · 경로 · 노탐(쪽) · 판단 근거 한 줄. 상세는 노탐 옆 말풍선. 근거만 표시, 연료량 권장 없음(R2-3)', 9, (0.3, 0.3, 0.3))
    y = 96
    order = sorted(res.items(), key=lambda kv: (-RANK[kv[1]['level']], kv[0]))
    for nid, r in order:
        if r['level'] == '영향 없음':
            continue
        it = max(r['items'], key=lambda x: RANK[x['level']])
        txt = f"{r['level']:<6} {'·'.join(r['paths'])}  {nid} (p.{r['page']})  {it['why'][:95]}"
        if y > 1160:
            pg = doc.new_page(width=842, height=1190); y = 50
        NA.ktext(pg, (40, y), txt, 8.5, COLOR[r['level']]); y += 15
    cnt = {k: sum(1 for r in res.values() if r['level'] == k) for k in RANK}
    NA.ktext(pg, (40, y + 12), '집계: ' + ' / '.join(f'{k} {v}' for k, v in cnt.items()), 9, (0, 0, 0))
    toc = doc.get_toc()
    toc.insert(0, [1, '연료 영향 요약 (Rev2)', doc.page_count - (1 if y < 1160 else 2) + 1])
    try:
        doc.set_toc(toc)
    except Exception:
        pass
    doc.save(out_pdf, garbage=3, deflate=True)
    return n


def to_md(F0, res):
    f = F0['flight']
    L = [f"# [Rev2] FA 노탐별 연료 영향 — {f['callsign']} {f['dep']}→{f['dest']}", '',
         f"> 생성 {datetime.now():%Y-%m-%d %H:%M} · 결론 · 판단 근거 · 근거 위치 (R2-11)", '',
         '| 결론 | 개수 |', '|---|---:|']
    for k in RANK:
        L.append(f"| {k} | {sum(1 for r in res.values() if r['level'] == k)} |")
    L += ['', '| 노탐 (쪽) | 결론 | 경로 | 판단 근거 | 근거 위치 |', '|---|---|---|---|---|']
    for nid, r in sorted(res.items(), key=lambda kv: (-RANK[kv[1]['level']], kv[0])):
        if r['level'] == '영향 없음':
            continue
        for it in [x for x in r['items'] if x['level'] == r['level']]:
            L.append(f"| {nid} (p.{r['page']}) | **{r['level']}** | {it['path']} | {it['why'][:220]} | {it['where'][:200]} |")
    return '\n'.join(L) + '\n'


def main():
    pdf, dump, full = sys.argv[1], sys.argv[2], sys.argv[3]
    out = sys.argv[4] if len(sys.argv) > 4 else HERE
    F0 = read_f0(pdf)
    _, f2 = read_f2(pdf)
    _, rows4 = F4.run(pdf, dump)
    D = json.load(open(dump, encoding='utf-8'))
    res = merge(F0, f2, rows4, D, load_notams(pdf))
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}"
    json.dump(res, open(os.path.join(out, name + '_FA.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(os.path.join(out, name + '_FA.md'), 'w', encoding='utf-8').write(to_md(F0, res))
    n = mark_pdf(full, pdf, res, os.path.join(out, name + '_Rev2연료.pdf'), F0)
    print(name, '표시', n, {k: sum(1 for r in res.values() if r['level'] == k) for k in RANK})


if __name__ == '__main__':
    main()
