# -*- coding: utf-8 -*-
"""
경로(ERA/항로) 노탐 분석기
--------------------------
노탐 하나에 대해 자동으로 판정한다.
  · 어디인가   : 좌표(다각형/원/점) 파싱
  · 언제 활성  : D)행 일일 스케줄 → 실제 활성 구간(UTC)
  · 우리와 관계: OFP navlog(통과 예정시각 포함)와 최근접 거리 / 그때의 시각 비교
  · 결론       : 해당 / 비해당(위치 무관·시간 무관)
그리고 확대·축소 가능한 Leaflet 지도(HTML)와 노탐별 캡처(PNG)를 만든다.
"""
import re, json, os, subprocess, urllib.parse
from datetime import datetime, timedelta
from math import cos, radians, hypot

MON = {'JAN':1,'FEB':2,'MAR':3,'APR':4,'MAY':5,'JUN':6,
       'JUL':7,'AUG':8,'SEP':9,'OCT':10,'NOV':11,'DEC':12}

GEO_MARGIN_NM  = 10     # 경로에서 이 거리 안이면 '위치상 해당'
PASS_MARGIN_MIN = 30    # 최근접 통과시각 ± 이 시간 안에 활성이면 '시간상 해당'
EDGE = [r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Google\Chrome\Application\chrome.exe']

# ───────────────────────────────── 항로 + 통과 예정시각 (navlog ACTM)
def parse_route_timed(doc, dep, dep_ap, dep_ll, arr, arr_ap, arr_ll):
    """navlog → [(name, lat, lon, ETO datetime)]  (출발·도착 공항 포함)"""
    lat_re = re.compile(r'([NS])(\d{2})\s+(\d{2}\.\d)')
    wp_re  = re.compile(r'^((?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,5})\s+([EW])(\d{2,3})\s+(\d{2}\.\d)')   # 39E60 포함 (v2.5)
    tm_re  = re.compile(r'(\d{2})\.(\d{2})\s+\d{4}/')
    out = [(dep_ap, dep_ll[0], dep_ll[1], dep)]
    for pno in range(1, min(8, doc.page_count)):
        L = doc[pno].get_text().splitlines()
        for i, l in enumerate(L):
            m = wp_re.match(l.strip())
            if not m: continue
            name, ew, lod, lom = m.groups()
            lat = None
            for cand in (l, L[i-1] if i > 0 else ''):
                lm = lat_re.search(cand)
                if lm:
                    ns, lad, lam = lm.groups()
                    lat = (int(lad) + float(lam)/60) * (1 if ns == 'N' else -1); break
            if lat is None or name == 'FIR': continue
            lon = (int(lod) + float(lom)/60) * (1 if ew == 'E' else -1)
            tm = tm_re.search(l)
            eto = dep + timedelta(hours=int(tm.group(1)), minutes=int(tm.group(2))) if tm else None
            if out[-1][0] != name:
                out.append((name, round(lat, 4), round(lon, 4), eto))
    out.append((arr_ap, arr_ll[0], arr_ll[1], arr))
    # 시각 누락분 보간
    for i, (n, la, lo, t) in enumerate(out):
        if t is None:
            prev = next(x[3] for x in reversed(out[:i]) if x[3])
            nxt  = next(x[3] for x in out[i+1:] if x[3])
            out[i] = (n, la, lo, prev + (nxt - prev) / 2)
    return out

# ───────────────────────────────── 좌표 / 지오메트리
C_FULL  = re.compile(r'(\d{2})(\d{2})(\d{2})?([NS])\s?(\d{3})(\d{2})(\d{2})?([EW])')
C_SHORT = re.compile(r'([NS])(\d{2})(\d{2})\s+([EW])(\d{3})(\d{2})')

def _dec(d, m, s=None): return int(d) + int(m)/60 + (int(s)/3600 if s else 0)

def coords_in(text):
    pts = []
    for m in C_FULL.finditer(text):
        la = _dec(m.group(1), m.group(2), m.group(3)) * (1 if m.group(4) == 'N' else -1)
        lo = _dec(m.group(5), m.group(6), m.group(7)) * (1 if m.group(8) == 'E' else -1)
        pts.append((round(la, 5), round(lo, 5)))
    for m in C_SHORT.finditer(text):
        la = _dec(m.group(2), m.group(3)) * (1 if m.group(1) == 'N' else -1)
        lo = _dec(m.group(5), m.group(6)) * (1 if m.group(4) == 'E' else -1)
        pts.append((round(la, 5), round(lo, 5)))
    return pts

def parse_geometry(text):
    t = re.sub(r'\s+', ' ', text)
    cm = re.search(r'RADIUS (\d+(?:\.\d+)?) ?NM CENT(?:ER|ERED|RED) (?:ON|AT) (\d{4,6}[NS] ?\d{5,7}[EW])', t)
    if cm:
        c = coords_in(cm.group(2))
        if c: return dict(kind='circle', center=c[0], radius_nm=float(cm.group(1)))
    pts = coords_in(t)
    if len(pts) >= 3:
        if pts[-1] == pts[0]: pts = pts[:-1]
        # 'PSN/점 + 다각형' 형태(화산 등) → 점은 별도 보관
        return dict(kind='polygon', pts=pts[1:] if len(pts) >= 4 and 'PSN/' in t else pts,
                    psn=pts[0] if 'PSN/' in t else None)
    if pts: return dict(kind='point', pts=pts)
    return None

def parse_alt(text):
    t = re.sub(r'\s+', ' ', text)
    f = re.search(r'F\) ?([A-Z0-9]+(?: ?FT)?(?: AMSL| AGL)?)', t)
    g = re.search(r'G\) ?([A-Z0-9]+(?: ?FT)?(?: AMSL| AGL)?)', t)
    return (f.group(1) if f else None, g.group(1) if g else None)

# ───────────────────────────────── D)행 일일 스케줄
def parse_schedule(text, vs, ve, day0, day1):
    """[(start,end)] — 날짜 day0~day1 범위 안의 실제 활성 구간. D)행 없으면 유효기간 전체."""
    t = re.sub(r'\s+', ' ', text)
    m = re.search(r'(?<![A-Z0-9(])D\) ?(.*?)(?= E\)|$)', t)
    if not m:
        return [(vs, ve or datetime(2099, 1, 1))], None
    dtxt = m.group(1).strip()
    groups = parse_d_groups(dtxt, vs)
    if not groups:                                   # 못 읽는 표기(SR-SS 등) → 유효기간 전체로 보수적 판정
        return [(vs, ve or datetime(2099, 1, 1))], dtxt
    out = []
    d = day0
    while d <= day1:
        for g in groups:
            md, wd = (d.month, d.day), d.weekday()
            if g['days'] and md not in g['days']: continue
            if g['wdays'] and wd not in g['wdays']: continue
            if md in g['xdays'] or wd in g['xwdays']: continue
            for tm in (g['times'] or ['0000-2359']):
                h1, m1, h2, m2 = int(tm[:2]), int(tm[2:4]), int(tm[5:7]), int(tm[7:9])
                s = d.replace(hour=h1, minute=m1)
                e = d.replace(hour=h2, minute=m2)
                if e <= s: e += timedelta(days=1)
                s, e = max(s, vs), min(e, ve) if ve else e
                if s < e: out.append((s, e))
        d += timedelta(days=1)
    return sorted(set(out)), dtxt

WDAY = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4, 'SAT': 5, 'SUN': 6}
_D_TOK = re.compile(r'\d{4}[-/]\d{4}'                                   # 시간 1330-2100, 2300/1500
                    r'|\d{1,2}-(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC) ?\d{1,2}'  # 월 걸친 범위 30-DEC 04
                    r'|(?:MON|TUE|WED|THU|FRI|SAT|SUN)-(?:MON|TUE|WED|THU|FRI|SAT|SUN)'     # 요일 범위 MON-FRI
                    r'|\d{1,2}-\d{1,2}|[A-Z]+|\d{1,2}')

def _span(y, m1, d1, m2, d2):
    """(m1,d1)~(m2,d2) 날짜 목록 (연말 넘김 포함)"""
    a = datetime(y, m1, d1); b = datetime(y + (1 if m2 < m1 else 0), m2, d2)
    out = []
    while a <= b: out.append((a.month, a.day)); a += timedelta(days=1)
    return out

def parse_d_groups(dtxt, vs):
    """D)행 → [{days, wdays, xdays, xwdays, times}]
    지원: 날짜·범위(17-19), 월 이름(NOV 17), 월 걸친 범위(30-DEC 04), 요일(MON TUE, MON-FRI, EVERY MON),
          제외(EXC SUN / EXC 25), DLY/DAILY, 'ON', 'AND', 'UTC', 쉼표"""
    t = dtxt.upper().replace(',', ' ').replace('H24', '0000-2359')
    t = re.sub(r'(?<![\d/-])\d{4}(?![\d/-])', ' ', t)          # 연도(2026) 등 홀로 선 4자리 숫자 제거
    toks = _D_TOK.findall(t)
    is_time = lambda x: re.fullmatch(r'\d{4}[-/]\d{4}', x)
    new = lambda: dict(days=set(), wdays=set(), xdays=set(), xwdays=set(), times=[])
    groups, g, month, exc, seen_time = [], new(), vs.month, False, False
    def start_if_needed():
        nonlocal g, seen_time, exc
        if seen_time:                                 # 시간 다음에 날짜/요일 → 새 묶음
            groups.append(g); g = new(); seen_time = False; exc = False
    for i, tk in enumerate(toks):
        is_wd = tk in WDAY or (re.fullmatch(r'([A-Z]{3})-([A-Z]{3})', tk) and tk[:3] in WDAY)
        if is_wd and seen_time and not any(is_time(x) for x in toks[i + 1:]):
            seen_time = False                         # '1830-2130 ON MON TUE FRI': 뒤에 온 요일 = 앞 시간의 요일
        if tk in WDAY and not seen_time:
            g['xwdays' if exc else 'wdays'].add(WDAY[tk]); continue
        if tk in MON:
            month = MON[tk]; continue
        if tk in ('EXC', 'EXCEPT'):
            if seen_time and not any(is_time(x) for x in toks[i + 1:]):
                seen_time = False                     # '0000-0600 EXC 25': 뒤의 제외 = 앞 묶음의 제외
            exc = True; continue
        if re.fullmatch(r'\d{4}[-/]\d{4}', tk):
            g['times'].append(tk); seen_time = True; exc = False; continue
        mm = re.fullmatch(r'(\d{1,2})-([A-Z]{3}) ?(\d{1,2})', tk)
        if mm:
            start_if_needed()
            m2 = MON[mm.group(2)]
            g['xdays' if exc else 'days'].update(_span(vs.year, month, int(mm.group(1)), m2, int(mm.group(3))))
            month = m2; continue
        mw = re.fullmatch(r'([A-Z]{3})-([A-Z]{3})', tk)
        if mw and mw.group(1) in WDAY:
            start_if_needed()
            a, b = WDAY[mw.group(1)], WDAY[mw.group(2)]
            g['xwdays' if exc else 'wdays'].update(range(a, b + 1) if a <= b else [*range(a, 7), *range(0, b + 1)])
            continue
        if tk in WDAY:
            start_if_needed()
            g['xwdays' if exc else 'wdays'].add(WDAY[tk]); continue
        md = re.fullmatch(r'(\d{1,2})(?:-(\d{1,2}))?', tk)
        if md:
            start_if_needed()
            a, b = int(md.group(1)), int(md.group(2) or md.group(1))
            if not 1 <= a <= 31 or not 1 <= b <= 31: continue
            g['xdays' if exc else 'days'].update((month, d) for d in range(a, b + 1))
    groups.append(g)
    # 시간 없는 묶음 = 그 날짜/요일 종일. 날짜·요일·시간이 하나도 없으면 [] (못 읽음)
    return [x for x in groups if x['times'] or x['days'] or x['wdays']]

# ───────────────────────────────── 거리 계산 (NM, 국지 평면 근사)
def _xy(p, lat0, lon0):
    return ((p[1] - lon0) * 60 * cos(radians(lat0)), (p[0] - lat0) * 60)

def _seg_dist(p, a, b):
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    L = dx*dx + dy*dy
    u = 0 if L == 0 else max(0, min(1, ((px-ax)*dx + (py-ay)*dy) / L))
    return hypot(px - (ax + u*dx), py - (ay + u*dy))

def _inside(p, poly):
    x, y = p; c = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[i-1]
        if (y1 > y) != (y2 > y) and x < (x2-x1)*(y-y1)/(y2-y1) + x1: c = not c
    return c

def area_center(g):
    if g['kind'] == 'circle': return g['center']
    pts = g['pts']; return (sum(p[0] for p in pts)/len(pts), sum(p[1] for p in pts)/len(pts))

def dist_to_area(p, g):
    lat0, lon0 = area_center(g)
    q = _xy(p, lat0, lon0)
    if g['kind'] == 'circle':
        return max(0.0, hypot(*q) - g['radius_nm'])
    poly = [_xy(x, lat0, lon0) for x in g['pts']]
    if len(poly) >= 3 and _inside(q, poly): return 0.0
    if len(poly) == 1: return hypot(q[0]-poly[0][0], q[1]-poly[0][1])
    return min(_seg_dist(q, poly[i-1], poly[i]) for i in range(len(poly)))

def nearest_on_area(p, g):
    """경로 위 점 p에서 가장 가까운 구역 경계(또는 내부) 위의 점 (lat, lon)"""
    lat0, lon0 = area_center(g); k = cos(radians(lat0))
    q = _xy(p, lat0, lon0)
    def back(x, y): return (lat0 + y/60, lon0 + x/(60*k))
    if g['kind'] == 'circle':
        d = hypot(*q); r = g['radius_nm']
        return p if d <= r else back(q[0]*r/d, q[1]*r/d)
    poly = [_xy(x, lat0, lon0) for x in g['pts']]
    if len(poly) >= 3 and _inside(q, poly): return p
    best = None
    for a, b in ([(poly[0], poly[0])] if len(poly) == 1 else zip(poly, poly[1:] + poly[:1])):
        dx, dy = b[0]-a[0], b[1]-a[1]; L = dx*dx + dy*dy
        u = 0 if L == 0 else max(0, min(1, ((q[0]-a[0])*dx + (q[1]-a[1])*dy) / L))
        c = (a[0]+u*dx, a[1]+u*dy); d = hypot(q[0]-c[0], q[1]-c[1])
        if best is None or d < best[0]: best = (d, c)
    return back(*best[1])

def closest_approach(route, g, steps=40):
    """경로를 촘촘히 샘플링 → (거리NM, 그때 시각, 위치, 가장 가까운 WPT)"""
    best = None
    for (n1, la1, lo1, t1), (n2, la2, lo2, t2) in zip(route, route[1:]):
        for k in range(steps + 1):
            f = k / steps
            p = (la1 + (la2-la1)*f, lo1 + (lo2-lo1)*f)
            d = dist_to_area(p, g)
            if best is None or d < best[0]:
                best = (d, t1 + (t2-t1)*f, p, n1 if f < 0.5 else n2)
    return best

# ───────────────────────────────── 종합 판정
def analyze(nid, text, valid, win, route):
    vm = re.match(r'(\d{2})([A-Z]{3})(\d{2}) (\d{2}):(\d{2}) - (UFN|(\d{2})([A-Z]{3})(\d{2}) (\d{2}):(\d{2}))', valid or '')
    vs = datetime(2000+int(vm.group(3)), MON[vm.group(2)], int(vm.group(1)), int(vm.group(4)), int(vm.group(5)))
    ve = None if vm.group(6) == 'UFN' else datetime(2000+int(vm.group(9)), MON[vm.group(8)],
                                                   int(vm.group(7)), int(vm.group(10)), int(vm.group(11)))
    g = parse_geometry(text)
    if not g: return None
    day0 = (win[0] - timedelta(days=1)).replace(hour=0, minute=0)
    day1 = (win[1] + timedelta(days=1)).replace(hour=0, minute=0)
    sched, dtxt = parse_schedule(text, vs, ve, day0, day1)
    dist, t_pass, p_pass, wp = closest_approach(route, g)
    w0, w1 = win[0] - timedelta(hours=1), win[1] + timedelta(hours=1)
    act_flight = [(s, e) for s, e in sched if s < w1 and e > w0]
    pm = timedelta(minutes=PASS_MARGIN_MIN)
    act_pass = [(s, e) for s, e in sched if s < t_pass + pm and e > t_pass - pm]
    geo_hit = dist <= GEO_MARGIN_NM
    time_hit = bool(act_pass)
    if geo_hit and time_hit: verdict, tag = '해당 — 통과 시 주의', 'hit'
    elif geo_hit:            verdict, tag = '비해당 — 경로 인근이지만 통과시각엔 비활성', 'near'
    elif time_hit:           verdict, tag = f'비해당 — 통과시각엔 활성이나 경로에서 {dist:.0f} NM 이격', 'far'
    elif act_flight:         verdict, tag = f'비해당 — 경로에서 {dist:.0f} NM 이격, 통과시각엔 비활성', 'far'
    else:                    verdict, tag = '비해당 — 위치·시간 모두 무관', 'none'
    return dict(nid=nid, geom=g, alt=parse_alt(text), dtxt=dtxt, valid=valid,
                sched=sched, act_flight=act_flight, act_pass=act_pass,
                dist=dist, t_pass=t_pass, p_pass=p_pass, wp=wp, p_area=nearest_on_area(p_pass, g),
                verdict=verdict, tag=tag)

def _hm(t): return t.strftime('%H:%MZ')

def sched_on(a, day):
    """그날의 활성 구간 문자열"""
    d0 = day.replace(hour=0, minute=0); d1 = d0 + timedelta(days=1)
    def f(t): return _hm(t) if t.date() == d0.date() else f'{t:%d}일 {_hm(t)}'
    xs = [f'{f(s)}–{f(e)}' for s, e in a['sched'] if s < d1 and e > d0]
    return ', '.join(xs) if xs else '활성 없음'

def korean_report(a, where, win):
    """요약 1줄 + 상세 줄 목록"""
    f, g = a['alt']
    alt = f'{f} ~ {g}' if f or g else '고도 표기 없음'
    lines = [
        f'■ 무엇/어디: {where}',
        f'■ 고도: {alt}',
        f'■ 활성 시간: ' + (f'D) {a["dtxt"]}' if a['dtxt'] else f'유효기간 내 상시 ({a["valid"]})'),
        f'   → 운항일({win[0]:%d}일) 실제 활성: {sched_on(a, win[0])}',
        f'■ 우리 운항: {_hm(win[0])} 이륙 ~ {_hm(win[1])} 도착',
        f'■ 경로 최근접: {a["wp"]} 부근, 약 {a["dist"]:.0f} NM, 통과 추정 {_hm(a["t_pass"])}',
        f'■ 통과시각(±{PASS_MARGIN_MIN}분) 활성 여부: ' + ('활성' if a['act_pass'] else '비활성'),
        f'■ 결론: {a["verdict"]}',
    ]
    summary = f'[{a["verdict"].split(" — ")[0]}] {where.split(" — ")[0]} · 경로 {a["dist"]:.0f}NM · 통과 {_hm(a["t_pass"])} ' \
              + ('활성' if a['act_pass'] else '비활성')
    return summary, lines

# ───────────────────────────────── 확대·축소 지도 (Leaflet HTML)
def safe_id(nid): return re.sub(r'[^A-Za-z0-9]', '_', nid)

def build_map_html(path, route, analyses, airports, briefs, title):
    data = dict(
        title=title,
        route=[dict(n=n, la=la, lo=lo, t=_hm(t)) for n, la, lo, t in route],
        airports=[dict(n=k, la=v[0], lo=v[1]) for k, v in airports.items()],
        notams=[dict(id=safe_id(a['nid']), nid=a['nid'], g=a['geom'], tag=a['tag'],
                     verdict=a['verdict'], dist=round(a['dist']), wp=a['wp'],
                     pass_=_hm(a['t_pass']), pp=a['p_pass'], pa=a['p_area'],
                     where=briefs.get(a['nid'], {}).get('where', ''))
                for a in analyses])
    if dateline(r['lo'] for r in data['route']):       # 날짜변경선을 넘는 항로: 서경 +360 (태평양 가운데)
        for r in data['route'] + data['airports']: r['lo'] = shift_lon(r['lo'])
        for nt in data['notams']:
            g = nt['g']
            if isinstance(g, dict):
                if g.get('pts'): g['pts'] = [(la, shift_lon(lo)) for la, lo in g['pts']]
                for k in ('center', 'psn'):
                    if g.get(k): g[k] = (g[k][0], shift_lon(g[k][1]))
    html = MAP_TEMPLATE.replace('__DATA__', json.dumps(data, ensure_ascii=False))
    open(path, 'w', encoding='utf-8').write(html)

def dateline(lons):
    """항로가 날짜변경선(180°)을 넘는가: 동경 >90과 서경 <-90이 함께 있으면"""
    lons = list(lons)
    return any(x > 90 for x in lons) and any(x < -90 for x in lons)

def shift_lon(lo):
    return lo + 360 if lo < 0 else lo

def screenshot(html_path, nid, out_png, size=(1000, 640)):
    """지도 HTML을 헤드리스 브라우저로 열어 해당 노탐 화면을 캡처"""
    exe = next((e for e in EDGE if os.path.exists(e)), None)
    if not exe: return False
    url = 'file:///' + os.path.abspath(html_path).replace('\\', '/') + '?shot=1#' + safe_id(nid)
    if os.path.exists(out_png): os.remove(out_png)
    cmd = [exe, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=2',
           f'--window-size={size[0]},{size[1]}', '--virtual-time-budget=25000',
           f'--screenshot={os.path.abspath(out_png)}', url]
    subprocess.run(cmd, capture_output=True, timeout=90)
    return os.path.exists(out_png)

MAP_TEMPLATE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>항로 노탐 지도</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
 html,body{margin:0;height:100%;font-family:'Malgun Gothic',sans-serif}
 #map{position:absolute;inset:0 300px 0 0}
 #side{position:absolute;top:0;right:0;width:300px;bottom:0;overflow:auto;background:#fff;border-left:1px solid #ddd;font-size:13px}
 #side h1{font-size:15px;margin:12px}
 .it{padding:8px 12px;border-top:1px solid #eee;cursor:pointer}
 .it:hover,.it.on{background:#fff7e6}
 .tag{display:inline-block;padding:1px 6px;border-radius:8px;color:#fff;font-size:11px;margin-right:4px}
 .hit{background:#dc2626}.near{background:#d97706}.far{background:#ea580c}.none{background:#6b7280}
 .lbl{background:none;border:none;box-shadow:none;font-weight:bold;font-size:12px}
 .wpl{background:none;border:none;box-shadow:none;color:#1f3f8a;font-size:10px}
 .dl{background:#fff;border:1px solid #333;font-size:12px;font-weight:bold;padding:1px 4px}
 body.shot #side{display:none} body.shot #map{right:0}
 body.shot .leaflet-control-zoom,body.shot .leaflet-control-layers{display:none}
 #cap{display:none} body.shot #cap{display:block;position:absolute;left:10px;top:10px;z-index:999;background:rgba(255,255,255,.92);
   padding:6px 10px;border:1px solid #999;border-radius:6px;font-size:14px;font-weight:bold}
</style></head><body>
<div id="map"></div><div id="cap"></div>
<div id="side"><h1></h1><div id="list"></div></div>
<script>
const D = __DATA__;
const shot = location.search.includes('shot=1');
if (shot) document.body.classList.add('shot');
document.querySelector('#side h1').textContent = D.title;
const map = L.map('map', {zoomSnap: shot ? 1 : 0.25}).setView([25, 115], 4);
const gray = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}', {maxZoom: 16, attribution: 'Esri'});
const grayRef = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}', {maxZoom: 16});
const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {maxZoom: 18, attribution: 'Esri'});
const base = L.layerGroup([gray, grayRef]).addTo(map);
L.control.layers({'지도(영문)': base, '위성': sat}).addTo(map);
L.control.scale({imperial: true, metric: false}).addTo(map);

const rl = D.route.map(p => [p.la, p.lo]);
L.polyline(rl, {color: '#1f5fd0', weight: 3}).addTo(map);
D.route.forEach(p => {
  L.circleMarker([p.la, p.lo], {radius: 4, color: '#1f5fd0', fillColor: '#fff', fillOpacity: 1, weight: 2})
   .bindTooltip(p.n + ' ' + p.t, {permanent: true, direction: 'right', className: 'wpl', offset: [4, 0]}).addTo(map);
});
D.airports.forEach(a => L.circleMarker([a.la, a.lo], {radius: 6, color: '#15803d', fillColor: '#22c55e', fillOpacity: 1})
   .bindTooltip(a.n, {permanent: true, direction: 'left', className: 'lbl'}).addTo(map));

const COL = {hit: '#dc2626', near: '#d97706', far: '#ea580c', none: '#6b7280'};
const layers = {};
D.notams.forEach(n => {
  const c = COL[n.tag]; let lay;
  if (n.g.kind === 'circle') lay = L.circle(n.g.center, {radius: n.g.radius_nm * 1852, color: c, weight: 2, fillOpacity: .18});
  else if (n.g.kind === 'polygon') lay = L.polygon(n.g.pts, {color: c, weight: 2, fillOpacity: .18});
  else lay = L.featureGroup(n.g.pts.map(p => L.circleMarker(p, {radius: 7, color: c, fillOpacity: .6})));
  const grp = L.featureGroup([lay]);
  if (n.g.psn) grp.addLayer(L.marker(n.g.psn));
  // 최근접 거리선
  const dl = L.polyline([n.pp, n.pa], {color: '#111', weight: 1.5, dashArray: '6 5'});
  dl.bindTooltip(n.dist + ' NM · 통과 ' + n.pass_, {permanent: true, className: 'dl', direction: 'center'});
  grp.addLayer(dl);
  lay.bindTooltip(n.nid, {permanent: true, className: 'lbl', direction: 'center'});
  grp.bindPopup('<b>' + n.nid + '</b><br>' + n.where + '<br><br><span class="tag ' + n.tag + '">' + n.verdict + '</span>');
  grp.addTo(map); layers[n.id] = {grp, n};
  const it = document.createElement('div'); it.className = 'it'; it.id = 'it_' + n.id;
  it.innerHTML = '<span class="tag ' + n.tag + '">' + n.verdict.split(' — ')[0] + '</span><b>' + n.nid + '</b><br>' + n.where;
  it.onclick = () => { location.hash = n.id; };
  document.getElementById('list').appendChild(it);
});

function focus() {
  const id = location.hash.slice(1);
  document.querySelectorAll('.it').forEach(e => e.classList.toggle('on', e.id === 'it_' + id));
  const o = layers[id];
  if (!o) { map.fitBounds(L.latLngBounds(rl).pad(0.05)); return; }
  // 축척: 구역 자체가 알아보이게. 항로가 가까우면(150NM 이내) 최근접점까지 함께, 멀면 구역만 (거리는 글로)
  const dist = parseFloat(o.n.dist);
  const ab = (o.n.g.kind === 'circle') ? L.latLng(o.n.g.center).toBounds(o.n.g.radius_nm * 1852 * 2) : L.latLngBounds(o.n.g.pts);
  const b = L.latLngBounds(ab.getSouthWest(), ab.getNorthEast());
  if (dist <= 150) b.extend(o.n.pp);
  // 위치를 알아볼 기준: 구역 중심에서 가장 가까운 공항(500NM 이내)을 화면에 함께
  const c0 = ab.getCenter(); let best = null;
  D.airports.forEach(a => { const d = c0.distanceTo([a.la, a.lo]) / 1852; if (d < 500 && (!best || d < best[0])) best = [d, a]; });
  if (best) b.extend([best[1].la, best[1].lo]);
  map.fitBounds(b.pad(dist <= 150 ? 0.3 : 0.6), {maxZoom: 11, animate: false});
  document.getElementById('cap').innerHTML = o.n.nid + ' &nbsp;<span class="tag ' + o.n.tag + '">' + o.n.verdict + '</span>'
    + (dist > 150 ? '<br><span style="font-weight:normal">우리 항로까지 ' + Math.round(dist) + ' NM (화면 밖)</span>' : '');
  if (!shot) o.grp.openPopup();
}
window.addEventListener('hashchange', focus); focus();
</script></body></html>"""

# ───────────────────────────────── 항로(airway)·waypoint 일치 판정
AWY_RE = re.compile(r'^[A-Z]{1,3}\d{1,4}[A-Z]?$')        # OTR7 같은 3글자 항로명 포함 (v2.5)
START_FIR = {'RK': 'RKRR', 'RJ': 'RJJJ', 'RC': 'RCAA', 'VH': 'VHHK', 'VT': 'VTBB', 'VV': 'VVHM', 'ZJ': 'ZJSA'}

def route_structure(doc, dep_ap):
    """OFP → airway 구간 [(awy, 진입, 이탈, {통과 FIR})], 항로 fix 집합, 순항 FL"""
    wp_re = re.compile(r'^((?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,5})\s+[EW]\d{2,3}\s+\d{2}\.\d')   # 39E60 같은 위경도점 포함 (v2.5)
    fir_re = re.compile(r'/\s+([A-Z]{4}) FIR')
    order, fir = [], START_FIR.get(dep_ap[:2], dep_ap)
    fls = []
    for pno in range(1, min(8, doc.page_count)):
        L = doc[pno].get_text().splitlines()
        for i, l in enumerate(L):
            fm = re.match(r'^\d{4}\s+[NS]\d{2} \d{2}\.\d\s+\d{3}\s+(\d{3})\s', l.strip())
            if fm: fls.append(int(fm.group(1)))
            m = wp_re.match(l.strip())
            if not m: continue
            nx = L[i+1] if i + 1 < len(L) else ''
            f2 = fir_re.search(nx)
            if f2: fir = f2.group(1)
            order.append((m.group(1), fir))
    cruise = max(set(fls), key=fls.count) if fls else None
    full = "\n".join(doc[p].get_text() for p in range(1, min(4, doc.page_count)))
    m = re.search(r'\n([A-Z]{4}\.\.[A-Z].*?(?:\.\.|\s)[A-Z]{4})\s*\n', full, re.S)   # 끝이 'SHARK5 CYVR'(STAR+공항)여도 (v2.5)
    segs, fixes = [], {n for n, _ in order if n != 'FIR'}
    names = [n for n, _ in order]
    if m:
        toks = re.sub(r'\.\.', ' DCT ', re.sub(r'\s+', ' ', m.group(1))).split()
        for i, t in enumerate(toks):
            if AWY_RE.match(t) and 0 < i < len(toks) - 1:
                a, b = toks[i-1], toks[i+1]
                if a in names and b in names:
                    ia, ib = names.index(a), names.index(b)
                    firs = {f for _, f in order[ia:ib+1]}
                else:
                    firs = set()
                segs.append((t, a, b, firs))
            elif t != 'DCT':
                fixes.add(t)
    return segs, fixes, cruise

def route_match(nid, text, segs, fixes, exclude=()):
    """노탐에 우리 airway(그 FIR 구간) / waypoint가 나오는지 → (일치 airway, 일치 fix)"""
    words = set(re.findall(r'[A-Z0-9]+', re.sub(r'\s+', ' ', text)))
    issuer = nid.split()[0]
    awys = [f'{a}({x}–{y})' for a, x, y, firs in segs if a in words and (not firs or issuer in firs)]
    fx = sorted(f for f in fixes if len(f) >= 3 and f in words and f not in exclude and f != issuer)
    return awys, fx
