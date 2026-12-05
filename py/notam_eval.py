# -*- coding: utf-8 -*-
"""
노탐 3단계 평가 (B787 기준)
  ① 유효시간  : 유효기간 + D)행 스케줄을, '그 노탐이 우리에게 의미 있는 시각'(통과/출발/도착)과 비교
  ② 경로 일치 : airway(해당 FIR 구간)·waypoint·공항 역할 + 적용 조건(VIA 경유지, 목적지, 방향, 고도)
  ③ 기종      : B787 = ICAO code letter E, 접근 CAT D, 기종명 B787/B78X
  → 종합: 주의(빨간 박스) / 참고 / 비해당
"""
import re
from datetime import datetime, timedelta
from math import atan2, degrees, radians, sin, cos
import era_analysis as ERA

ACFT = dict(type='B787', code='E', cat='D', wingspan_m=60.1)
MON = ERA.MON
PASS_MIN = 30          # 항로 통과시각 ± 분
AP_HOURS = 1           # 공항 관련 시각 ± 시간
ERA_AS_ROUTE = True    # 결정 9: ERA 공항도 출발·목적지·교체와 같은 무게 ('주의' 가능)
KAL_STANDS = {'RKSI': (208, 290)}   # 결정 16: 대한항공 주기장 범위 (그 밖은 영향 없음)
# 회사 주석의 비적용 문구 (형광펜 사이트 규칙 참고, 2026-11-29)
NONAPPL_RE = re.compile(r'\bNO\s+(?:COMPANY|KOREAN\s+AIR|KAL|KE)(?:\s+(?:RTE|ROUTE|FLT|FLIGHT)S?)?\s*(?:INCLUDED|AFFECTED)?\b|'
                        r'\bNOT\s+(?:APPLICABLE|VALID|AFFECTED)\s+(?:TO|FOR)\s+(?:KAL|KE|KOREAN\s+AIR|COMPANY)\b|'
                        r'\b(?:KAL|KE)\s+(?:ROUTE|RTE|FLIGHT|FLT)S?\s+NOT\s+(?:AFFECTED|APPLICABLE)\b')
FIRWIDE_RE = re.compile(r'\b(?:GPS|GNSS|RAIM|JAMMING|SPOOFING)\b|\b(?:ENTIRE|WHOLE|ALL OF)\s+(?:THE\s+)?[A-Z ]{3,20}FIR\b')

def parse_valid(valid):
    m = re.match(r'(\d{2})([A-Z]{3})(\d{2}) (\d{2}):(\d{2}) - (UFN|(\d{2})([A-Z]{3})(\d{2}) (\d{2}):(\d{2}))', valid)
    vs = datetime(2000+int(m.group(3)), MON[m.group(2)], int(m.group(1)), int(m.group(4)), int(m.group(5)))
    ve = None if m.group(6) == 'UFN' else datetime(2000+int(m.group(9)), MON[m.group(8)],
                                                  int(m.group(7)), int(m.group(10)), int(m.group(11)))
    return vs, ve

def _hm(t): return t.strftime('%H:%MZ')

def _course(a, b):
    y = sin(radians(b[2]-a[2])) * cos(radians(b[1]))
    x = cos(radians(a[1]))*sin(radians(b[1])) - sin(radians(a[1]))*cos(radians(b[1]))*cos(radians(b[2]-a[2]))
    return (degrees(atan2(y, x)) + 360) % 360

def _dir(c): return ['NB', 'EB', 'SB', 'WB'][int(((c + 45) % 360) // 90)]

def body(text):
    """E)항 중심 본문 (회사 COMMENT 제외)"""
    t = re.sub(r'\s+', ' ', text)
    t = re.sub(r'\b[A-Z]{4} [A-Z]{1,4}\d{1,4}/\d{2}\b', ' ', t)   # 노탐 번호 제거
    t = re.sub(r'\bNOTAM [A-Z]\d{4}/\d{2}\b', ' ', t)
    return re.split(r'COMMENT\)', t)[0]

# ───────────────────────────────── ③ 기종
TYPE_RE = re.compile(r'\b(A2[0-9]{2}|A3[0-9]{2}|B7[0-9]{2}|B7[0-9]X|B78X|BOEING)(?![0-9])(?!/\d{2}\b)(?:-[0-9A-Z/]+)?')

def eval_aircraft(text):
    t = body(text)
    is787 = lambda s: s.startswith('B78') or s == 'BOEING'
    # code letter
    upto = re.search(r'UP TO CODE ([A-F])', t)
    if upto:
        if upto.group(1) < ACFT['code']:
            return 'hit', f'CODE {upto.group(1)} 이하만 사용 가능 → B787(CODE E)은 사용 불가 (제한 해당)'
        return 'hit', f'CODE {upto.group(1)} 이하 사용 가능 → B787(CODE E) 포함'
    codes = re.findall(r'CODE (?:LETTER )?([A-F])\b', t)
    if codes:
        if ACFT['code'] in codes:
            return 'hit', f'CODE {"/".join(codes)} 명시 → B787(CODE E) 해당'
        return 'miss', f'CODE {"/".join(sorted(set(codes)))} 항공기 대상 → B787(CODE E) 비해당'
    cats = re.findall(r'\bCAT(?:EGORY)? ([A-D](?:/[A-D])*)\b', t)
    if cats:
        cs = '/'.join(cats)
        return ('hit', f'접근 CAT {cs} → B787(CAT D) 해당') if ACFT['cat'] in cs else \
               ('miss', f'접근 CAT {cs} 대상 → B787(CAT D) 비해당')
    types = [m.group(0) for m in TYPE_RE.finditer(t)]
    if types:
        lst = ', '.join(dict.fromkeys(types))
        if any(is787(x) for x in types):
            return 'hit', f'기종 명시({lst}) → B787 포함'
        if 'ONLY' in t:
            return 'hit', f'{lst} 만 허용 → B787은 불가 (제한 해당)'
        return 'miss', f'타 기종 대상({lst}) → B787 비해당'
    return 'hit', '기종 제한 없음 → 전 기종(B787 포함) 적용'

# ───────────────────────────────── ② 경로
def eval_route(nid, text, ctx):
    """반환: (상태 'hit'|'cond'|'miss', 설명, 관련 시각 창 [(s,e)], 일치 토큰)"""
    issuer = nid.split()[0]
    t = body(text)
    flat = re.sub(r'\s+', ' ', text)
    cm = re.search(r'\b(?:COMMENT|REMARKS?|RMK)\b\s*\)?\s*:?', flat)
    if cm and NONAPPL_RE.search(flat[cm.end():]):           # 회사 주석: 우리 회사 항로 해당 없음
        return 'miss', '회사 주석에 회사 항로 해당 없음(' + NONAPPL_RE.search(flat[cm.end():]).group(0) + ')', [], [], ''
    if re.search(r'\bEXC(?:EPT)?\s+(?:SKED|SCHEDULED)\b', flat):  # 정기편 제외
        return 'miss', '정기편 제외(EXC SKED) — 우리 편은 정기편', [], [], ''
    rng = KAL_STANDS.get(issuer)
    if rng and re.search(r'\b(?:STAND|STANDS|SPOT|SPOTS)\b', flat):
        nums = [int(n) for s in re.findall(r'\b(?:STAND|STANDS|SPOT|SPOTS)\b(?:\s+NR)?([\s\d,\-ANDLR]{1,60})', flat)
                for n in re.findall(r'\b(\d{3})', s)]
        if nums and all(not (rng[0] <= n <= rng[1]) for n in nums):
            return 'miss', f'주기장 {", ".join(map(str, nums))}번 — 대한항공 주기장({rng[0]}~{rng[1]}번) 밖', [], [], ''
    route_t = ctx['route_t']
    names = [r[0] for r in route_t]
    eto = {r[0]: r[3] for r in route_t}
    roles = ctx['roles']
    if issuer in roles:                                   # 공항 노탐
        role, when = roles[issuer]
        h = timedelta(hours=AP_HOURS)
        if when is None:                              # 좌표 모르는 ERA 공항 → 운항창 전체
            return 'era', f'ERA 공항 {issuer} 노탐 (회항 시에만 관련)', [], [], '운항창 전체(공항 좌표 미등록)'
        if role == 'ERA' and not ERA_AS_ROUTE:
            return 'era', f'ERA 공항 {issuer} 노탐 (회항 시에만 관련)', [(when - h, when + h)], [], f'최근접 통과 {_hm(when)} ±{AP_HOURS}h'
        return 'hit', f'{role} 공항 {issuer} 노탐', [(when - h, when + h)], [], f'{role} 시각 {_hm(when)} ±{AP_HOURS}h'
    if issuer not in ctx['route_firs']:
        return 'miss', f'{issuer}: 우리 항로가 지나지 않는 FIR/공항', [], [], ''
    awys, fx = ERA.route_match(nid, text, ctx['segs'], ctx['rfixes'], exclude=ctx['airports'])
    if not (awys or fx):
        fw = ctx.get('fir_wins', {}).get(issuer)
        if fw and FIRWIDE_RE.search(t) and not re.search(r'\d{4,6}[NS]\s*\d{5,7}[EW]|\bAREA\b|AIP SUP', t):
            return 'hit', f'{issuer} FIR 전체 대상 노탐 (우리 항로가 이 FIR을 지남)', [fw], [], f'{issuer} FIR 통과 {_hm(fw[0])}~{_hm(fw[1])}'
        return 'miss', f'{issuer} FIR 노탐이지만 우리 airway·waypoint 언급 없음', [], [], ''
    # 관련 시각 창: 일치 fix 통과시각, airway 구간 진입~이탈
    m = timedelta(minutes=PASS_MIN); wins, where = [], []
    for f in fx:
        if f in eto: wins.append((eto[f] - m, eto[f] + m)); where.append(f'{f} {_hm(eto[f])}')
    for a in awys:
        x, y = re.match(r'.*\((\w+)–(\w+)\)', a).groups()
        if x in eto and y in eto:
            wins.append((eto[x] - m, eto[y] + m)); where.append(f'{a} {_hm(eto[x])}~{_hm(eto[y])}')
    toks = [a.split('(')[0] for a in awys] + fx
    desc = '일치: ' + ', '.join(awys + fx)
    # 적용 조건 점검
    conds = []
    for v in re.findall(r'VIA ([A-Z]{3,5})\b', t):
        if v not in ctx['rfixes'] and v not in toks:
            conds.append(f'{v} 경유 항공기 대상 (우리 항로에 {v} 없음)')
    for ap in re.findall(r'(?<!EXC )(?<!EXCEPT )(?<!EXC FOR )(?:ACFT FOR|FOR|LANDING|LDG) ([A-Z]{4})\b', t):
        if ap.startswith(('RK', 'RJ', 'RC', 'VH', 'VT', 'VV', 'ZJ', 'VL')) and ap != ctx['dest'] and ap not in ('RKRR',):
            conds.append(f'{ap} 행 항공기 대상 (우리 목적지 {ctx["dest"]})')
    dm = re.search(r'\b(NB|SB|EB|WB)\b', t)
    if dm and fx + [a.split('(')[1].split('–')[0] for a in awys]:
        ref = (fx or [awys[0].split('(')[1].split('–')[0]])[0]
        if ref in names:
            i = names.index(ref); a, b = route_t[max(0, i-1)], route_t[min(len(route_t)-1, i+1)]
            ours = _dir(_course(a, b))
            if ours != dm.group(1):
                conds.append(f'{dm.group(1)} 대상 (우리는 {ref}에서 {ours})')
    for fl in re.findall(r'FL(\d{3}) NOT AVBL', t):
        if ctx['cruise'] and int(fl) != ctx['cruise']:
            conds.append(f'FL{fl} 사용 불가 (우리 순항 FL{ctx["cruise"]})')
    if conds:
        return 'cond', desc + ' — 단, 적용 조건 불일치: ' + '; '.join(conds), wins, toks, ', '.join(where)
    return 'hit', desc, wins, toks, ', '.join(where)

# ───────────────────────────────── ① 시간
LAST_AT_REF = []      # [Rev2] 마지막 eval_time의 '관련 시각과 겹친 활성 구간'

def eval_time(text, valid, wins, ctx):
    LAST_AT_REF.clear()
    vs, ve = parse_valid(valid)
    win = ctx['win']
    day0 = (win[0] - timedelta(days=1)).replace(hour=0, minute=0)
    day1 = (win[1] + timedelta(days=1)).replace(hour=0, minute=0)
    sched, dtxt = ERA.parse_schedule(text, vs, ve, day0, day1)
    w0, w1 = win[0] - timedelta(hours=1), win[1] + timedelta(hours=1)
    in_flight = [(s, e) for s, e in sched if s < w1 and e > w0]
    ref = wins or [(w0, w1)]
    at_ref = [(s, e) for s, e in sched if any(s < b and e > a for a, b in ref)]
    def fmt(iv):
        return ', '.join(f'{s:%d}일 {_hm(s)}–{e:%d}일 {_hm(e)}' if e.year < 2099 else f'{s:%d}일 {_hm(s)}–UFN' for s, e in iv[:3])
    sch = f'D) {dtxt}' if dtxt else f'유효 {valid}'
    LAST_AT_REF[:] = [(max(s, min(a for a, _ in ref)), min(e, max(b for _, b in ref))) for s, e in at_ref]
    if at_ref:
        return 'hit', f'{sch} → 관련 시각에 활성 ({fmt(at_ref)})'
    if in_flight:
        return 'miss', f'{sch} → 운항 중 활성 구간은 있으나 관련 시각엔 비활성'
    return 'miss', f'{sch} → 운항시간대({_hm(win[0])}~{_hm(win[1])}) 비활성'

# ───────────────────────────────── 종합
def evaluate(nid, text, valid, ctx):
    r_st, r_desc, wins, toks, r_when = eval_route(nid, text, ctx)
    t_st, t_desc = eval_time(text, valid, wins, ctx)
    a_st, a_desc = eval_aircraft(text)
    if a_st == 'miss':
        level, concl = 'none', '비해당 — 기종 조건이 B787과 맞지 않음'
    elif r_st == 'miss':
        level, concl = 'none', '비해당 — 우리 경로와 무관' + (' (시간대는 해당)' if t_st == 'hit' else '')
    elif r_st == 'era':
        level, concl = 'info', '참고 — ERA 공항 노탐, 회항 시 확인' + (' (시간대 해당)' if t_st == 'hit' else ' (시간대 아님)')
    elif r_st == 'cond':
        level, concl = 'info', '참고 — 항로는 일치하나 적용 조건(경유지/목적지/방향/고도)이 우리와 다름' + \
                               (' (시간대는 해당)' if t_st == 'hit' else ' (시간대도 아님)')
    elif t_st == 'hit':
        level, concl = 'warn', '주의 — 운항시간에 해당되고 경로도 일치. 주의 깊게 볼 것'
    else:
        level, concl = 'info', '참고 — 운항시간대는 아니지만 항로(' + (', '.join(toks) or '공항') + ')는 일치'
    mark = {'hit': '○', 'cond': '△', 'era': '△', 'miss': '×'}
    lines = [f'① 시간 {mark[t_st]} {t_desc}' + (f'  [기준: {r_when}]' if r_when else ''),
             f'② 경로 {mark[r_st]} {r_desc}',
             f'③ 기종 {mark[a_st]} {a_desc}',
             f'▶ 평가: {concl}']
    return dict(level=level, conclusion=concl, lines=lines, toks=toks,
                t_st=t_st, r_st=r_st, a_st=a_st, r_desc=r_desc, r_when=r_when, t_desc=t_desc,
                at_ref=list(LAST_AT_REF), wins=wins)
