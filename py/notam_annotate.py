# -*- coding: utf-8 -*-
"""
NOTAM Package Annotator  (프로토타입)
------------------------------------
KAL 노탐 패키지 PDF 위에 주석 레이어를 얹는다.
  ① 운항 시간대 밖 노탐 → 빨간 삭선
  ② 약어 → 풀 네임 (팝업 내 '약어 풀이')
  ③ 좌표 → 구글맵 클릭 링크
  ④ 한국어 요약/브리핑 → 노란 노트 아이콘(클릭 시 팝업 = 요약→상세 2단계)

사용: python notam_annotate.py  입력.pdf  출력.pdf
"""
import pymupdf, re, sys, os, urllib.request
from datetime import datetime, timedelta
from math import log, tan, cos, pi
try:
    from staticmap import StaticMap, CircleMarker, Line
    import staticmap.staticmap as _smod
    # 경도를 -180~180으로 되돌리지 않게 (날짜변경선 넘는 항로를 +360으로 그리기 위함, 타일은 라이브러리가 이어 붙임) v2.5
    _smod._lon_to_x = lambda lon, zoom: ((lon + 180.) / 360) * pow(2, zoom)
except Exception:                      # 웹(Pyodide)에서 미설치 시 지도만 생략
    StaticMap = None
from PIL import ImageDraw, ImageFont
import era_analysis as ERA
import notam_eval as EV
import notam_summary as SM
import pkg_mark as PM

# 타일 수신용 일반 User-Agent (개인정보 미포함)
_op = urllib.request.build_opener()
_op.addheaders = [('User-Agent', 'notam-annotator/1.0')]
urllib.request.install_opener(_op)
# 라벨이 '영문만'인 깨끗한 타일 (중국어 없음, API키 불필요)
TILE_URL = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}'
MAP_DIR = os.environ.get('TEMP', '.') + '/notam_maps'
os.makedirs(MAP_DIR, exist_ok=True)

# Web Mercator 투영 (lat/lon → 지도 픽셀; 라벨 배치용)
def _lon_to_x(lon, z): return ((lon + 180.) / 360) * 2**z
def _lat_to_y(lat, z): return (1 - log(tan(lat*pi/180) + 1/cos(lat*pi/180)) / pi) / 2 * 2**z
WEB = sys.platform == 'emscripten'      # 브라우저(Pyodide)에서 실행 중인지
_HERE = os.path.dirname(os.path.abspath(__file__))
NANUM = os.path.join(_HERE, 'fonts', 'NanumGothic-Regular.ttf')
NANUM_B = os.path.join(_HERE, 'fonts', 'NanumGothic-Bold.ttf')
def _first(*paths): return next((p for p in paths if os.path.exists(p)), None)
def _font(sz):
    f = _first('C:/Windows/Fonts/arial.ttf', NANUM)
    return ImageFont.truetype(f, sz) if f else ImageFont.load_default()
def _bfont(sz):
    f = _first('C:/Windows/Fonts/arialbd.ttf', NANUM_B, NANUM)
    return ImageFont.truetype(f, sz) if f else _font(sz)

# ───────────────────────────────── 설정값
BUFFER_HOURS = 1          # 운항창 앞뒤 버퍼
# 3단계 평가(시간·경로·기종) 적용 노탐 — 예시. 'ALL'로 바꾸면 전체 적용
EVAL_SAMPLES = 'ALL'
RED   = (0.85, 0.12, 0.12)
BLUE  = (0.10, 0.35, 0.85)
YELLOW= (1.00, 0.80, 0.10)
ORANGE_HEX = '#ea580c'     # 유효 노탐 구역
GRAY_HEX   = '#9ca3af'     # 운항시간 외(삭선) 노탐

MON = {'JAN':1,'FEB':2,'MAR':3,'APR':4,'MAY':5,'JUN':6,
       'JUL':7,'AUG':8,'SEP':9,'OCT':10,'NOV':11,'DEC':12}

# ───────────────────────────────── ② 약어 사전 (ICAO Doc 8400 + KAL 고유)
ABBREV = {
 'RWY':'RUNWAY (활주로)','TWY':'TAXIWAY (유도로)','CLSD':'CLOSED (폐쇄)',
 'WIP':'WORK IN PROGRESS (공사 중)','U/S':'UNSERVICEABLE (사용 불가)',
 'ACFT':'AIRCRAFT (항공기)','UFN':'UNTIL FURTHER NOTICE (추후 통보 시까지)',
 'AIRAC':'AERONAUTICAL INFORMATION REGULATION AND CONTROL',
 'SUP':'SUPPLEMENT (보충판)','AIP':'AERONAUTICAL INFORMATION PUBLICATION',
 'APCH':'APPROACH (접근)','OBST':'OBSTACLE (장애물)','PSN':'POSITION (위치)',
 'FREQ':'FREQUENCY (주파수)','AMDT':'AMENDMENT (개정)','WEF':'WITH EFFECT FROM (발효일)',
 'TIL':'UNTIL (종료일)','SID':'STANDARD INSTRUMENT DEPARTURE (표준계기출발)',
 'STAR':'STANDARD TERMINAL ARRIVAL ROUTE (표준계기도착)','LNAV':'LATERAL NAVIGATION (수평항법)',
 'FD':'FLIGHT DIRECTOR (비행지시계)','AGL':'ABOVE GROUND LEVEL (지표면 상)',
 'AMSL':'ABOVE MEAN SEA LEVEL (평균해면 상)','FMS':'FLIGHT MANAGEMENT SYSTEM',
 'NDB':'NAVIGATION DATA BASE (항법 DB)','FLTCK':'FLIGHT CHECK (비행 점검)',
 'AVBL':'AVAILABLE (사용 가능)','MAINT':'MAINTENANCE (정비)','FIR':'FLIGHT INFORMATION REGION',
 'IFR':'INSTRUMENT FLIGHT RULES (계기비행규칙)','MIL':'MILITARY (군)','ACT':'ACTIVE / ACTIVITY (활동)',
 'WI':'WITHIN (이내)','FLW':'FOLLOWING / FOLLOWS (다음과 같음)','BRG':'BEARING (방위)',
 'GND':'GROUND (지표/지상)','SFC':'SURFACE (지표면)','FL':'FLIGHT LEVEL (비행고도)',
 'DCT':'DIRECT (직항)','RMK':'REMARK (비고)','FRNG':'FIRING (사격)','WPT':'WAYPOINT (경로점)',
 'COAD':'COMPANY ADVISORY (회사 권고)','TODC':'TAKE-OFF DISTANCE CORRECTION',
 'VDGS':'VISUAL DOCKING GUIDANCE SYSTEM','GPWS':'GROUND PROXIMITY WARNING SYSTEM',
 'EGPWS':'ENHANCED GPWS','RVR':'RUNWAY VISUAL RANGE (활주로 가시거리)','DH':'DECISION HEIGHT (결심고도)',
}
ABBR_RE = re.compile(r'(?<![A-Z/])(' + '|'.join(sorted((re.escape(k) for k in ABBREV),
                     key=len, reverse=True)) + r')(?![A-Z])')

def expand_abbrevs(text):
    """본문에 등장한 약어 → (약어, 풀이) 목록 (중복 제거, 등장 순)"""
    out, seen = [], set()
    for m in ABBR_RE.finditer(text):
        a = m.group(1)
        if a not in seen:
            seen.add(a); out.append((a, ABBREV[a]))
    return out

# ───────────────────────────────── ③ 좌표 파서
COORD_RE = re.compile(r'(\d{2})(\d{2})(\d{2})?([NS])(\d{3})(\d{2})(\d{2})?([EW])')

def coord_to_decimal(m):
    la_d, la_m, la_s, ns, lo_d, lo_m, lo_s, ew = m.groups()
    lat = int(la_d) + int(la_m)/60 + (int(la_s)/3600 if la_s else 0)
    lon = int(lo_d) + int(lo_m)/60 + (int(lo_s)/3600 if lo_s else 0)
    if ns == 'S': lat = -lat
    if ew == 'W': lon = -lon
    return round(lat, 5), round(lon, 5)

# 데모 공항 좌표 (ICAO) — 노탐을 항로 위에 찍기 위한 표
AIRPORTS = {
 'RKSI': (37.4692, 126.4505), 'VTBS': (13.6811, 100.7475),
 'VTBD': (13.9126, 100.6068), 'VHHH': (22.3089, 113.9145),
 'RJFF': (33.5859, 130.4510), 'RKPC': (33.5113, 126.4930),
 'ROAH': (26.1958, 127.6459), 'RCTP': (25.0777, 121.2328),
 'VVNB': (21.2212, 105.8072), 'VVTS': (10.8188, 106.6520),
 'ZJSY': (18.3029, 109.4123), 'RORS': (24.8267, 125.1447),
 'VVDN': (16.0439, 108.1994),
}
# 공항 좌표표에 없는 공항은 위치 기반 기능(지도 표시, ERA 최근접 시각)만 건너뜀 — 필요 시 여기에 추가
FLT = {}   # 이번 패키지의 출발/목적지/교체/ERA (flight_info가 채움)

def fill_airports(codes):
    """좌표표에 없는 공항은 airportsdata(공개 공항 DB, ICAO)에서 보충"""
    try:
        import airportsdata
        db = airportsdata.load('ICAO')
    except Exception:
        return []
    added = []
    for c in codes:
        if c and c not in AIRPORTS and c in db:
            AIRPORTS[c] = (db[c]['lat'], db[c]['lon']); added.append(c)
    return added

def flight_info(doc):
    """OFP·패키지 본문에서 편명, 출발/목적지/교체, ERA 공항 목록"""
    full = "\n".join(doc[p].get_text() for p in range(doc.page_count))
    m = re.search(r'FLIGHT RELEASE\s+(\w+)\s+([A-Z]{4})/([A-Z]{4})', full)
    dep, dest = (m.group(2), m.group(3)) if m else (None, None)
    al = re.search(r'ALTN/([A-Z]{4})', full)
    altn = al.group(1) if al else None
    era = sorted({c for k, c in re.findall(r'\[(ERA|3% ERA)\]\s*([A-Z]{4})/', full)} - {dep, dest, altn})
    return dict(callsign=m.group(1) if m else None, dep=dep, dest=dest, altn=altn, era=era)

def parse_route(doc):
    """OFP navlog에서 항로 waypoint 좌표 추출 → [(name,lat,lon)...] (외부 navdata 불필요)"""
    lat_re = re.compile(r'([NS])(\d{2})\s+(\d{2}\.\d)')
    wp_re  = re.compile(r'^((?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,5})\s+([EW])(\d{2,3})\s+(\d{2}\.\d)')   # 39E60 같은 위경도점 포함 (v2.5)
    route = []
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
            if not route or route[-1][0] != name:
                route.append((name, round(lat, 4), round(lon, 4)))
    return route

def _hex2rgb(h):
    h = h.lstrip('#'); return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def parse_major_fixes(doc):
    """OFP ATS FPL 항로 문자열에서 명시된 waypoint(airway 전환점) 이름 집합."""
    full = " ".join(doc[p].get_text() for p in range(min(12, doc.page_count)))
    m = re.search(r'DCT\s+[A-Z]{3,5}.*?(?=-[A-Z]{4}\d{3,4})', full, re.S)
    if not m: return set()
    fixes = set()
    for tok in m.group(0).split():
        tok = tok.split('/')[0]
        if tok in ('DCT',) or re.match(r'^[A-Z]\d{1,3}$', tok) or tok in AIRPORTS:
            continue
        if re.match(r'^[A-Z]{3,5}$', tok):
            fixes.add(tok)
    return fixes

def build_route_map_page(doc, route, geoms, major=None, size=(1100, 1300)):
    """SmartBrief식 통합 항로지도: 항로 폴리라인 + waypoint/공항/노탐 라벨 1장.
       geoms = [(nid, kind, color, [(lat,lon)...]) ...]  → 지도 page index 반환"""
    png = f'{MAP_DIR}/_route.png'
    ok = StaticMap is not None
    # 이 편 공항만 (출발·목적지·교체·ERA) — 다른 노선 공항이 찍히지 않게 (v2.5)
    aps = {k: AIRPORTS[k] for k in [FLT.get('dep'), FLT.get('dest'), FLT.get('altn')] + list(FLT.get('era') or [])
           if k and k in AIRPORTS}
    # 날짜변경선을 넘는 항로(예: 인천→밴쿠버)는 서경을 +360 → 태평양을 가운데로 (v2.5)
    if ERA.dateline([lo for _, _, lo in route] + [v[1] for v in aps.values()]):
        L = ERA.shift_lon
        route = [(n, la, L(lo)) for n, la, lo in route]
        geoms = [(nid, kind, color, [(la, L(lo)) for la, lo in cs]) for nid, kind, color, cs in geoms]
        aps = {k: (la, L(lo)) for k, (la, lo) in aps.items()}
    try:
        if not ok: raise RuntimeError('staticmap 없음')
        m = StaticMap(size[0], size[1], url_template=TILE_URL)
        ends = [aps.get(FLT.get('dep')), aps.get(FLT.get('dest'))]
        pts = ([(ends[0][1], ends[0][0])] if ends[0] else []) + \
              [(lo, la) for _, la, lo in route] + \
              ([(ends[1][1], ends[1][0])] if ends[1] else [])
        m.add_line(Line(pts, '#1f5fd0', 3))                 # 항로
        for _, la, lo in route:
            m.add_marker(CircleMarker((lo, la), '#ffffff', 6))
            m.add_marker(CircleMarker((lo, la), '#1f5fd0', 4))
        for nid, kind, color, cs in geoms:                  # 노탐 구역/점
            if len(cs) >= 3:
                m.add_line(Line([(lo, la) for la, lo in cs] + [(cs[0][1], cs[0][0])], color, 3))
            for la, lo in cs:
                m.add_marker(CircleMarker((lo, la), '#ffffff', 11))
                m.add_marker(CircleMarker((lo, la), color, 8))
        for ap, (la, lo) in aps.items():               # 공항(초록)
            m.add_marker(CircleMarker((lo, la), '#ffffff', 13))
            m.add_marker(CircleMarker((lo, la), '#15803d', 9))
        img = m.render()

        # ── 라벨을 지도 위에 직접 그리기 (lat/lon → 픽셀)
        d = ImageDraw.Draw(img); z = m.zoom
        def px(la, lo): return (m._x_to_px(_lon_to_x(lo, z)), m._y_to_px(_lat_to_y(la, z)))
        fwp, fap, fno = _font(11), _bfont(14), _bfont(13)
        major = major or set()
        for name, la, lo in route:                          # 주요 fix만 이름 라벨
            if name in major:
                x, y = px(la, lo); d.text((x+5, y-5), name, fill=(40, 70, 130), font=fwp)
        for ap, (la, lo) in aps.items():               # 공항명(초록)
            x, y = px(la, lo); d.text((x+7, y-6), ap, fill=(14, 100, 40), font=fap)
        for nid, kind, color, cs in geoms:                  # 노탐 라벨(구역 중심)
            if kind != '구역': continue
            cla = sum(c[0] for c in cs)/len(cs); clo = sum(c[1] for c in cs)/len(cs)
            x, y = px(cla, clo); d.text((x+6, y-6), nid, fill=_hex2rgb(color), font=fno)
        img.save(png)
    except Exception as ex:
        print('  항로지도 생성 실패:', ex); ok = False

    pg = doc.new_page(width=842, height=1050)               # A4 가로
    ktext(pg, (40, 46), f'통합 항로지도  ·  {FLT.get("dep")} → {FLT.get("dest")}  (항로 + NOTAM)', 15, (0.1, 0.2, 0.5))
    if ok:
        pg.insert_image(pymupdf.Rect(40, 64, 842-40, 64+640), filename=png)
    else:
        ktext(pg, (40, 300), '(지도 생성 실패 - 인터넷 연결 확인)', 12, (0.8, 0, 0))
    y = 730
    ktext(pg, (40, y), '범례', 12, (0, 0, 0)); y += 22
    ktext(pg, (50, y), '파란 선 = 비행 항로(OFP navlog)   흰·파란 점 = waypoint   초록 = 공항', 10); y += 20
    first_map = doc.page_count - 1
    for nid, kind, color, cs in geoms:
        if y > 1025:                                      # 범례가 넘치면 다음 페이지에 이어서
            pg = doc.new_page(width=842, height=1050)
            ktext(pg, (40, 46), '통합 항로지도 범례 (계속)', 13, (0.1, 0.2, 0.5)); y = 80
        b = BRIEF.get(nid, {})
        act = '유효' if color != GRAY_HEX else '운항시간 외'
        ktext(pg, (50, y), f'● {nid}  [{kind}·{act}]  {b.get("summary","")[:44]}', 9,
              (0.8, 0.3, 0.0) if color != GRAY_HEX else (0.4, 0.4, 0.4)); y += 15
    return first_map

# ───────────────────────────────── ① 시간 파싱 / 운항창
def parse_dt(s):
    m = re.match(r'(\d{2})([A-Z]{3})(\d{2})\s+(\d{2}):(\d{2})', s)
    if not m: return None
    d, mo, y, H, M = m.groups()
    return datetime(2000+int(y), MON[mo], int(d), int(H), int(M))

VALID_RE = re.compile(r'(\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2})\s*-\s*(UFN|\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2})')

def flight_window(doc):
    """PDF에서 ETD/ETA + DOF 자동 추출 → (출발UTC, 도착UTC)"""
    full = "\n".join(doc[p].get_text() for p in range(doc.page_count))
    etd = re.search(r'ETD\s+([A-Z]{4})\s+(\d{3,4})Z\s+ETA\s+([A-Z]{4})\s+(\d{3,4})Z', full)
    dof = re.search(r'DOF[/ ](\d{2})(\d{2})(\d{2})', full)
    if not (etd and dof): return None
    yy, mm, dd = dof.groups()
    base = datetime(2000+int(yy), int(mm), int(dd))
    def hm(z): z=z.zfill(4); return int(z[:2]), int(z[2:])
    dh, dm = hm(etd.group(2)); ah, am = hm(etd.group(4))
    dep = base.replace(hour=dh, minute=dm)
    arr = base.replace(hour=ah, minute=am)
    if arr < dep: arr += timedelta(days=1)   # 익일 도착
    return dep, arr

def is_active_sched(text, win):
    """운항창 ±BUFFER_HOURS 안에 실제 활성 시간이 있는가 (유효기간 + D)행 일일 스케줄)"""
    m = VALID_RE.search(text)
    if not m: return True
    s = parse_dt(m.group(1))
    e = None if m.group(2) == 'UFN' else parse_dt(m.group(2))
    if s is None: return True
    w0 = win[0] - timedelta(hours=BUFFER_HOURS); w1 = win[1] + timedelta(hours=BUFFER_HOURS)
    day0 = (w0 - timedelta(days=1)).replace(hour=0, minute=0)
    day1 = (w1 + timedelta(days=1)).replace(hour=0, minute=0)
    sched, _ = ERA.parse_schedule(text, s, e, day0, day1)
    return any(a < w1 and b > w0 for a, b in sched)

def is_active(valid_text, win):
    m = VALID_RE.search(valid_text)
    if not m: return True, None, None          # 유효기간 불명 → 보수적으로 활성
    s = parse_dt(m.group(1))
    e = None if m.group(2) == 'UFN' else parse_dt(m.group(2))
    if s is None: return True, None, None
    w0 = win[0] - timedelta(hours=BUFFER_HOURS)
    w1 = win[1] + timedelta(hours=BUFFER_HOURS)
    act = (e is None or e >= w0) and (s <= w1)
    return act, s, e

# ───────────────────────────────── 데모 대상 노탐 + 한국어 브리핑(④, 손수 작성)
#   key = 노탐번호.  summary=요약 1줄, detail=상세(펼침)
# ④ 한국어 브리핑 라이브러리 (번호별, 재사용 가능). 미작성분은 폴백.
import json as _json
# [Rev2] 노탐 요약 라이브러리는 Rev1(../NOTAM)과 함께 씀 (기장님 결정: 요약은 Rev1에도 반영)
_BRIEF_PATH = _first(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'NOTAM', 'notam_briefs.json'),
                     os.path.join(os.path.dirname(os.path.abspath(__file__)), 'notam_briefs.json'))   # 웹: 같은 폴더
try:
    BRIEF = _json.load(open(_BRIEF_PATH, encoding='utf-8'))
except Exception:
    BRIEF = {}
# 기장 확정 브리핑(정답예시). 같은 편이면 4줄 전체, 다른 편이면 공통 부분(결론 제외 핵심 한 줄)만 표시
try:
    _gd = os.path.dirname(os.path.abspath(__file__))     # PC: 정답예시.json / 웹: gold_briefs.json(같은 내용)
    GOLD = _json.load(open(_first(os.path.join(_gd, '정답예시.json'), os.path.join(_gd, 'gold_briefs.json')), encoding='utf-8'))
except Exception:
    GOLD = {}

def gold_note(nid, flight_key):
    g = GOLD.get('items', {}).get(nid)
    if not g: return []
    if flight_key and flight_key == GOLD.get('flight_key'):
        tag = ' · 브리핑 대상' if g.get('briefing_target') else ''
        out = [f"[기장 확정 브리핑 · {g['verdict']}{tag}]", g['headline'],
               '· 우리 편: ' + g['ours'], '· 판단: ' + g['judge'], '· 조치: ' + g['action']]
        out += ['· ' + n for n in g.get('notes', []) if not n.startswith('⚠')]
        return out + ['']
    return ['[확정 브리핑 참고 · 다른 편(' + GOLD.get('flight', '') + ') 기준]', g['headline'], '']

# ───────────────────────────────── 노탐 블록 위치 찾기
ID_RE = re.compile(r'(?<![A-Z])[A-Z]{4}\s+(?:[A-Z]+\d+|[A-Z]\d{4})/\d{2}')          # RKSI A1234/26, VTBS COAD01/26
# 유효기간 줄 바로 다음 줄 = 번호 줄. 'VHHH AIP SUP 27/25', 'VHHH AIC 30/24', 'RCAA AIP ENR 3.2' 같은 형식도 잡는다
HDR_RE = re.compile(r'(?:^|\n)(?:\d+\.\s+)?\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2}\s*-\s*(?:UFN|\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2})[^\n]*\n'
                    r'\s*([A-Z]{4} [A-Z0-9][A-Z0-9 ./-]{1,28}?)\s*(?=\n|$)')

def notam_blocks(doc):
    """노탐번호 → 가장 '본문다운' 블록 (page_index, rect, text).
    같은 번호가 목차·색인에도 나오므로, 유효기간 바로 아래 번호 줄(헤더)을 최우선, 그다음 E)항/좌표/길이로 점수."""
    cand = {}
    first, last = notam_page_range(doc)               # 노탐 패키지 페이지만 (OFP의 'FLIGHT KAL0653/23' 등 제외)
    if first is None: first, last = 0, doc.page_count - 1
    for pno in range(first, (last if last is not None else doc.page_count - 1) + 1):
        for b in doc[pno].get_text('blocks'):
            text = b[4]
            hdr = {re.sub(r'\s+', ' ', m.group(1)).strip() for m in HDR_RE.finditer(text)}
            # 헤더(유효기간 바로 아래 번호)가 있으면 그것만. 본문 속 'SEE NOTAM VVVV A4273/26' 같은 참조는 노탐이 아님
            ids = hdr or ({re.sub(r'\s+', ' ', n).strip() for n in ID_RE.findall(text)} if VALID_RE.search(text) else set())
            for nid in ids:
                score = (len(text)
                         + (5000 if nid in hdr else 0)
                         + (2000 if 'E)' in text else 0)
                         + (1500 if PM.find_coords(text) else 0)
                         + (1500 if VALID_RE.search(text) else 0))
                cand.setdefault(nid, []).append((score, pno, pymupdf.Rect(b[:4]), text))
    return {nid: max(lst, key=lambda c: c[0])[1:] for nid, lst in cand.items()}

def _stop_block(s):
    """다음 노탐/구역 시작이면 True (이어지는 본문이 아님)"""
    t = s.lstrip()
    return bool(VALID_RE.search(s) or t.startswith(('◼', '■', '[', '-- BY', '****'))
                or re.match(r'\d+\.\s+\d{2}[A-Z]{3}\d{2}', t) or re.match(r'END OF', t))

def follow_blocks(doc, pno, rect):
    """노탐 헤더 블록 아래로 이어지는 블록들 [(page_index, block)].
    페이지 끝까지 이어지면 다음 페이지 첫머리에서 계속 (2페이지 이상에 걸친 노탐)."""
    out, p, y0 = [], pno, rect.y1 - 1
    while True:
        for b in sorted(doc[p].get_text('blocks'), key=lambda b: b[1]):
            if b[1] <= y0 or b[0] > rect.x1: continue
            if re.match(r'\s*Page \d', b[4]): break             # 쪽 번호 = 페이지 끝 → 다음 페이지로
            if _stop_block(b[4]): return out
            out.append((p, b))
        if p + 1 >= doc.page_count: return out
        p, y0 = p + 1, -1

def follow_text(doc, pno, rect):
    out = [b[4] for _, b in follow_blocks(doc, pno, rect)]
    return '\n' + '\n'.join(out) if out else ''

def notam_parts(doc, pno, rect):
    """노탐이 차지하는 영역 [(page_index, Rect)] — 페이지마다 하나"""
    parts = {pno: pymupdf.Rect(rect)}
    for p, b in follow_blocks(doc, pno, rect):
        parts[p] = parts[p] | pymupdf.Rect(b[:4]) if p in parts else pymupdf.Rect(b[:4])
    return sorted(parts.items())

def token_rects(page, clip, tokens):
    """clip 영역 안에서 토큰(예: B576, SALMI)이 독립 단어로 나온 위치의 글자 영역들.
    'B576/Y742/A1' 처럼 붙어 있어도 해당 문자열만 잡는다 (Y74 ≠ Y742)."""
    out = []
    if not tokens: return out
    pat = re.compile(r'(?<![A-Z0-9])(' + '|'.join(map(re.escape, tokens)) + r')(?![A-Z0-9])')
    d = page.get_text('rawdict', clip=clip)
    for blk in d.get('blocks', []):
        for ln in blk.get('lines', []):
            chars = [c for sp in ln['spans'] for c in sp['chars']]
            s = ''.join(c['c'] for c in chars)
            for m in pat.finditer(s):
                r = pymupdf.Rect(chars[m.start()]['bbox'])
                for c in chars[m.start()+1:m.end()]: r |= pymupdf.Rect(c['bbox'])
                out.append(r)
    return out


def line_quads(page, rect):
    """블록 영역 내 각 텍스트 줄의 rect 목록 (줄 단위 삭선용)"""
    quads = []
    d = page.get_text('dict', clip=rect)
    for blk in d.get('blocks', []):
        for ln in blk.get('lines', []):
            quads.append(pymupdf.Rect(ln['bbox']))
    return quads

# ───────────────────────────────── 지도 부록 페이지
KFONT = _first('C:/Windows/Fonts/malgun.ttf', NANUM)   # 한글 폰트(PC=맑은 고딕, 웹=나눔고딕)

def ktext(pg, pt, text, size=10, color=(0, 0, 0)):
    """한글 포함 텍스트 쓰기(맑은 고딕 임베드)"""
    pg.insert_text(pt, text, fontsize=size, fontfile=KFONT, fontname='malgun', color=color)

def static_era_png(a, route_t, png, size=(1000, 640)):
    """경로 노탐 1건 정적 지도(브라우저 캡처를 못 쓸 때: 웹판·Edge 없음).
    항로(파란 선·통과시각), 노탐 구역, 최근접 거리(점선)를 타일 지도 위에 그린다."""
    if StaticMap is None: return False
    from math import radians, sin as _sin, cos as _cos
    g = a['geom']
    if g['kind'] == 'circle':
        (cla, clo), r = g['center'], g['radius_nm']
        ring = [(cla + r/60*_cos(radians(k*7.5)), clo + r/60*_sin(radians(k*7.5))/_cos(radians(cla)))
                for k in range(49)]
    elif g['kind'] == 'polygon':
        ring = list(g['pts']) + [g['pts'][0]]
    else:
        ring = list(g['pts'])
    col = '#dc2626' if a['tag'] == 'hit' else ('#ea580c' if a['act_pass'] or a['tag'] == 'near' else '#6b7280')
    pp, pa = a['p_pass'], a['p_area']
    try:
        m0 = StaticMap(size[0] - 160, size[1] - 160, url_template=TILE_URL)   # 여백 두고 줌 계산
        m0.add_line(Line([(lo, la) for la, lo in ring + [pp, pa]], col, 1))
        z = max(3, min(9, m0._calculate_zoom()))
        las = [p[0] for p in ring + [pp]]; los = [p[1] for p in ring + [pp]]
        center = [(min(los) + max(los)) / 2, (min(las) + max(las)) / 2]
        m = StaticMap(size[0], size[1], url_template=TILE_URL)
        m.add_line(Line([(lo, la) for _, la, lo, _ in route_t], '#1f5fd0', 4))
        for _, la, lo, _ in route_t:
            m.add_marker(CircleMarker((lo, la), '#ffffff', 8)); m.add_marker(CircleMarker((lo, la), '#1f5fd0', 5))
        if len(ring) >= 3:
            m.add_line(Line([(lo, la) for la, lo in ring], col, 4))
        for la, lo in (ring if len(ring) < 3 else []):
            m.add_marker(CircleMarker((lo, la), '#ffffff', 14)); m.add_marker(CircleMarker((lo, la), col, 10))
        img = m.render(zoom=z, center=center).convert('RGB')
        d = ImageDraw.Draw(img)
        def px(la, lo): return (m._x_to_px(_lon_to_x(lo, z)), m._y_to_px(_lat_to_y(la, z)))
        # 최근접 거리: 점선
        (x1, y1), (x2, y2) = px(*pp), px(*pa)
        n = max(1, int(((x2-x1)**2 + (y2-y1)**2) ** 0.5 / 8))
        for k in range(0, n, 2):
            d.line([(x1 + (x2-x1)*k/n, y1 + (y2-y1)*k/n), (x1 + (x2-x1)*(k+1)/n, y1 + (y2-y1)*(k+1)/n)],
                   fill=(30, 30, 30), width=2)
        f, fb = _font(13), _bfont(15)
        for name, la, lo, t in route_t:                     # 화면 안 WPT 이름·통과시각
            x, y = px(la, lo)
            if 0 <= x < size[0] and 0 <= y < size[1]:
                d.text((x + 7, y - 7), f'{name} {t:%H%M}Z', fill=(25, 60, 140), font=f,
                       stroke_width=2, stroke_fill=(255, 255, 255))
        cla = sum(p[0] for p in ring) / len(ring); clo = sum(p[1] for p in ring) / len(ring)
        x, y = px(cla, clo)
        d.text((x, y), a['nid'], fill=_hex2rgb(col), font=fb, anchor='mm', stroke_width=3, stroke_fill=(255, 255, 255))
        if a['dist'] > 0:
            d.text(((x1+x2)/2 + 6, (y1+y2)/2), f"{a['dist']:.0f} NM", fill=(20, 20, 20), font=fb,
                   stroke_width=3, stroke_fill=(255, 255, 255))
        d.text((size[0] - 8, size[1] - 6), 'Tiles © Esri', fill=(90, 90, 90), font=_font(11), anchor='rd')
        img.save(png)
        return True
    except Exception as ex:
        print('  정적 지도 실패:', ex)
        return False

def build_era_page(doc, a, lines, png, map_html, back_pno, back_rect):
    """경로 노탐 1건 = 1페이지: 지도 캡처 + 한국어 분석 + 돌아가기/확대지도 링크"""
    pg = doc.new_page(width=842, height=1050)
    ktext(pg, (40, 46), f'경로 노탐 분석  ·  {a["nid"]}', 16, (0.1, 0.2, 0.5))
    col = {'hit': (0.85, 0.15, 0.15), 'near': (0.85, 0.45, 0.0)}.get(a['tag'], (0.1, 0.5, 0.2))
    ktext(pg, (40, 72), '결론: ' + a['verdict'], 13, col)
    top = 88
    if png and os.path.exists(png):
        r = pymupdf.Rect(40, top, 842-40, top + (842-80) * 640/1000)
        pg.insert_image(r, filename=png); pg.draw_rect(r, color=(0.6, 0.6, 0.6), width=0.6)
        y = r.y1 + 26
    else:
        msg = '(지도 캡처 실패 — 인터넷 연결 확인. 아래 분석 내용은 동일)'
        ktext(pg, (40, top + 30), msg, 11, (0.8, 0, 0)); y = top + 60
    for ln in lines:
        ktext(pg, (40, y), ln, 10.5); y += 19
    y += 10
    ktext(pg, (40, y), '지도 범례: 파란 선=우리 항로(WPT 옆 시각=통과 예정)  ·  점선=최근접 거리  ·  빨강=해당 / 주황=시간만 겹침 / 회색=무관', 8.5, (0.35, 0.35, 0.35))
    y += 30
    b1 = pymupdf.Rect(40, y, 230, y + 24); b2 = pymupdf.Rect(250, y, 520, y + 24)
    btns = [(b1, '◀ 노탐 원문으로 돌아가기', (0.1, 0.35, 0.85))]
    if map_html: btns.append((b2, '🔍 확대·축소 지도 열기', (0.1, 0.5, 0.2)))
    for rr, t, c in btns:
        pg.draw_rect(rr, color=c, fill=c, radius=0.2)
        ktext(pg, (rr.x0 + 10, rr.y0 + 16), t.replace('🔍 ', ''), 10.5, (1, 1, 1))
    pg.insert_link({'kind': pymupdf.LINK_GOTO, 'from': b1, 'page': back_pno,
                    'to': pymupdf.Point(0, max(0, back_rect.y0 - 20))})
    if map_html:
        url = map_html if '://' in map_html else 'file:///' + os.path.abspath(map_html).replace(os.sep, '/')
        pg.insert_link({'kind': pymupdf.LINK_URI, 'from': b2, 'uri': url + '#' + ERA.safe_id(a['nid'])})
    return doc.page_count - 1

# ───────────────────────────────── 메인
def output_name(doc):
    """콜사인_출발-도착_날짜  예) KAL653_RKSI-VTBS_20261123"""
    full = "\n".join(doc[p].get_text() for p in range(min(3, doc.page_count)))
    m = re.search(r'FLIGHT RELEASE\s+([A-Z]{2,3}\d{1,4}[A-Z]?)\s+([A-Z]{4})/([A-Z]{4})\s+ON\s+(\d{2})/([A-Z]{3})/(\d{2})', full)
    if not m: return None
    cs, a, b, d, mo, y = m.groups()
    return f'{cs}_{a}-{b}_20{y}{MON[mo]:02d}{d}'

def notam_page_range(doc):
    """노탐 패키지 페이지 범위 (첫 'NOTAM PACKAGE' ~ 마지막 'END OF ... NOTAM PACKAGE')"""
    first = last = None
    for i in range(doc.page_count):
        t = doc[i].get_text()
        if first is None and re.search(r'NOTAM PACKAGE \d', t): first = i
        if re.search(r'END OF .*NOTAM PACKAGE', t): last = i
    return first, last

def annotate(src, dst=None):
    doc = pymupdf.open(src)
    if dst is None:
        nm = output_name(doc) or os.path.splitext(os.path.basename(src))[0] + '_annotated'
        dst = os.path.join(os.path.dirname(os.path.abspath(src)), nm + '.pdf')
    orig_pages = doc.page_count
    FLT.clear(); FLT.update(flight_info(doc))
    new_ap = fill_airports([FLT['dep'], FLT['dest'], FLT['altn']] + FLT['era'])
    if new_ap: print('공항 좌표 DB 보충:', ' '.join(new_ap))
    print(f"편명 {FLT['callsign']}  {FLT['dep']} → {FLT['dest']}  교체 {FLT['altn']}  ERA {' '.join(FLT['era'])}")
    win = flight_window(doc)
    if not win:
        print('운항창 추출 실패 — 수동 지정 필요'); return
    print(f'운항창: {win[0]:%Y-%m-%d %H:%M}Z ~ {win[1]:%H:%M}Z  (버퍼 ±{BUFFER_HOURS}h)')

    route = parse_route(doc)
    print(f'항로 waypoint {len(route)}개 추출 (navlog)')

    blocks = notam_blocks(doc)
    print(f'데모 노탐 {len(blocks)}/{len(BRIEF)}건 위치 확인')

    # ── Phase A: 노탐별 데이터 수집 (지도 전에 지오메트리 확보)
    items = {}        # nid -> dict
    geoms = []        # 통합지도에 올릴 (nid, kind, color, [(lat,lon)...])
    for nid, (pno, rect, text) in blocks.items():
        parts = notam_parts(doc, pno, rect)             # 페이지를 넘어 이어지는 부분까지
        full = text + follow_text(doc, pno, rect)
        active = is_active_sched(full, win)
        abbr = expand_abbrevs(full)
        coords, coord_rects = [], []
        for cs_, lat, lon in PM.find_coords(full):          # v2.4: DDMM·공백·소수·N/E 접두 형식까지
            coords.append((cs_, lat, lon))
            for frag in [x.strip() for x in cs_.split('\n') if x.strip()]:   # 줄바꿈으로 잘린 좌표는 조각마다 링크
                for p_, r_ in parts:
                    coord_rects += [(p_, q) for q in doc[p_].search_for(frag, clip=r_)]
        color = ORANGE_HEX if active else GRAY_HEX
        if coords:                                 # 좌표 있는(구역) 노탐만 지도 오버레이
            geoms.append((nid, '구역', color, [(la, lo) for _, la, lo in coords]))
        items[nid] = dict(pno=pno, rect=rect, active=active, abbr=abbr, parts=parts, full=full,
                          coords=coords, coord_rects=coord_rects, text=text)

    # ── Phase B: SmartBrief식 통합 항로지도 1장
    major = parse_major_fixes(doc)
    print(f'주요 fix {len(major)}개만 라벨')
    map_pageno = build_route_map_page(doc, route, geoms, major=major)
    print(f'통합 항로지도 생성 → p{map_pageno+1} (노탐 {len(geoms)}건 오버레이)')

    # ── Phase B2: 경로 노탐 분석 (BRIEF에 'where'가 있는 노탐 = 분석 대상)
    dep, dest, altn = FLT['dep'], FLT['dest'], FLT['altn']
    dep_ll = AIRPORTS.get(dep) or route[0][1:]
    dest_ll = AIRPORTS.get(dest) or route[-1][1:]
    route_t = ERA.parse_route_timed(doc, win[0], dep, dep_ll, win[1], dest, dest_ll)
    era = {}
    for nid, (pno, rect, text) in blocks.items():
        if 'where' not in BRIEF.get(nid, {}):
            # [Rev2] 깔끔 표시 모드: 좌표 구역 노탐은 라이브러리에 없어도 분석·지도 쪽을 만든다 (공항 근처 좌표는 공항 확대 지도로)
            import clean_view as _CV
            if not (os.environ.get('NOTAM_FA') and items[nid]['coords']
                    and not _CV.near_airport(nid, items[nid]['coords'], AIRPORTS)):
                continue
            BRIEF.setdefault(nid, {})['where'] = re.sub(r'^\[[^]]*\]\s*', '', SM.auto_summary(nid, items[nid]['full'])[0])
        vm = VALID_RE.search(text)
        if not vm: continue
        text = items[nid]['full']                       # 아래(다음 페이지 포함)로 이어지는 D)/E)/F)/G) 줄 포함
        a = ERA.analyze(nid, text, re.sub(r'\s+', ' ', vm.group(0)), win, route_t)
        if a: era[nid] = a
    era_pages = {}
    if era:
        map_html = os.path.splitext(dst)[0] + '_map.html'
        ERA.build_map_html(map_html, route_t, list(era.values()), AIRPORTS, BRIEF, f'항로 노탐 지도 · {dep} → {dest}')
        print(f'확대·축소 지도: {map_html}')
        for nid, a in era.items():
            png = f'{MAP_DIR}/era_{ERA.safe_id(nid)}.png'
            ok = ERA.screenshot(map_html, nid, png) or static_era_png(a, route_t, png)
            summ, lines = ERA.korean_report(a, BRIEF[nid]['where'], win)
            a['summary'], a['lines'] = summ, lines
            it = items[nid]
            era_pages[nid] = build_era_page(doc, a, lines, png if ok else None, None if WEB else map_html,
                                            it['pno'], it['rect'])
            it['active'] = bool(a['act_flight'])          # D)행 스케줄 반영한 활성 판정
            print(f'  {nid}: {a["verdict"]}  (캡처 {"OK" if ok else "실패"}) → p{era_pages[nid]+1}')

    # ── [Rev2] 깔끔한 표시 준비 (NOTAM_FA=<FA.json> 일 때): 노탐 종류·Rev2 시간 창·공항 확대 지도
    CLEAN = os.environ.get('NOTAM_FA')
    if CLEAN:
        import json as _j
        import clean_view as CV
        from fuel_plan import read_f0
        FA = _j.load(open(CLEAN, encoding='utf-8'))
        REV2W = CV.rev2_windows(read_f0(src))
        CV.PM_AIRPORTS.clear(); CV.PM_AIRPORTS.update(AIRPORTS)
        fn_, ln_ = notam_page_range(doc)
        CATS = CV.categories(doc, fn_, ln_)
        groups = {}
        for nid, it in items.items():
            na = CV.near_airport(nid, it['coords'], AIRPORTS)
            if na:
                b_ = BRIEF.get(nid, {}).get('summary') or SM.auto_summary(nid, it['full'])[0]
                groups.setdefault(na[0], []).append((nid, it['coords'][0][1], it['coords'][0][2], re.sub(r'^\[[^]]*\]\s*', '', b_)))
        APT_PG = CV.build_airport_pages(doc, groups, AIRPORTS, MAP_DIR, {n: (items[n]['pno'], items[n]['rect']) for n in items})
        for nid, a in era.items():
            a['_page'] = era_pages[nid]
        print('공항 확대 지도: ' + ', '.join(f'{k} {len(v)}건' for k, v in groups.items()))
        CLEAN_OUT = []

    # ── Phase C: 본문 주석 (삭선·좌표링크·브리핑 노트·항로일치 박스)
    segs, rfixes, cruise = ERA.route_structure(doc, dep)
    route_firs = set().union(*(f for *_, f in segs))
    roles = {dep: ('출발', win[0]), dest: ('목적지', win[1])}
    if altn: roles[altn] = ('교체', win[1] + timedelta(hours=1))      # 결정 19: 목적지 도착 + 1h
    for ap in FLT['era']:
        ll = AIRPORTS.get(ap)                         # 좌표 모르면 시각=None → 운항창 전체로 판정
        roles[ap] = ('ERA', ERA.closest_approach(route_t, dict(kind='point', pts=[ll]))[1] if ll else None)
    eto_ = {r[0]: r[3] for r in route_t}
    fir_wins = {}                                 # FIR별 통과 시각 (FIR 전체 대상 노탐용)
    for _a, x, y, firs in segs:
        if x in eto_ and y in eto_:
            for f in firs:
                s0, e0 = fir_wins.get(f, (eto_[x], eto_[y]))
                fir_wins[f] = (min(s0, eto_[x]), max(e0, eto_[y]))
    dep_fir = ERA.START_FIR.get((dep or '')[:2])
    if dep_fir in fir_wins:                       # 출발 FIR은 이륙부터
        fir_wins[dep_fir] = (win[0], fir_wins[dep_fir][1])
    # v2.5: ATS FPL EET/로 항로명 없는 구간(태평양 위경도 DCT 등)의 FIR까지 보충
    fn0, _ln0 = notam_page_range(doc)
    for f, w_ in PM.eet_fir_wins(doc, win, dep_fir, fn0).items():
        a0, b0 = fir_wins.get(f, w_)
        fir_wins[f] = (min(a0, w_[0]), max(b0, w_[1]))   # 항로 구간과 EET 중 넓은 쪽 (보수적)
        route_firs.add(f)
    print('FIR 통과: ' + '  '.join(f'{f} {a:%H%M}-{b:%H%M}Z' for f, (a, b) in sorted(fir_wins.items(), key=lambda x: x[1][0])))
    ectx = dict(win=win, route_t=route_t, segs=segs, rfixes=rfixes, cruise=cruise, airports=set(roles) | set(AIRPORTS),
                route_firs=route_firs, dest=dest, roles=roles, fir_wins=fir_wins)
    FKEY = output_name(doc)                       # 확정 브리핑의 편 일치 확인용
    n_eval = {'warn': 0, 'info': 0, 'none': 0}
    print('항로 airway 구간: ' + ' '.join(f'{a}({x}-{y})' for a, x, y, _ in segs) + f'  순항 FL{cruise}')
    written = matched = n_auto = 0
    n_dhl = 0
    DUMP = []                                      # 검증용 덤프 (환경변수 NOTAM_DUMP=경로)
    for nid, (pno, rect, text) in blocks.items():
        it = items[nid]; brief = BRIEF.get(nid)
        page = doc.load_page(pno)                  # new_page 후 참조 갱신
        active = it['active']
        abbr_txt = "\n".join(f"  · {a} = {f}" for a, f in it['abbr']) or "  (해당 없음)"

        # ③ 본문 좌표 클릭 → 통합 항로지도로 점프
        pages = {p_: (page if p_ == pno else doc.load_page(p_)) for p_, _ in it['parts']}
        if CLEAN:
            if nid in era:
                summary = era[nid]['summary']
            elif brief and 'summary' in brief:
                summary = brief['summary']
            else:
                summary = SM.auto_summary(nid, it['full'])[0]
            summary = re.sub(r'^\[[^]]*\]\s*', '', summary)
            vm2 = VALID_RE.search(it['full'])
            ev = EV.evaluate(nid, it['full'], re.sub(r'\s+', ' ', vm2.group(0)), ectx) if vm2 else None
            ea = era.get(nid)
            if ea is None and it['coords'] and vm2 and not CV.near_airport(nid, it['coords'], AIRPORTS):
                try:
                    ea = ERA.analyze(nid, it['full'], re.sub(r'\s+', ' ', vm2.group(0)), win, route_t)
                except Exception:
                    ea = None
            info = CV.process(doc, page, pages, it, nid, CV.cat_ko(CATS.get(nid), nid), summary, ev, FA.get(nid),
                              REV2W, ea, APT_PG, map_pageno, ktext, PM, win, timedelta(hours=BUFFER_HOURS))
            CLEAN_OUT.append(info)
            continue
        for p_, r in it['coord_rects']:
            pages[p_].insert_link({'kind': pymupdf.LINK_GOTO, 'from': r,
                                   'page': map_pageno, 'to': pymupdf.Point(0, 0)})
            ul = pages[p_].add_underline_annot(r); ul.set_colors(stroke=BLUE); ul.update()

        # ① 운항시간 안 → D)행에서 이번 편에 해당하는 날짜·시간을 노란 하이라이트 (v2.4)
        if active:
            vmh = VALID_RE.search(it['full'])
            if vmh:
                try:
                    vs_ = EV.parse_valid(re.sub(r'\s+', ' ', vmh.group(0)))[0]
                    bh = timedelta(hours=BUFFER_HOURS)
                    for p_, r_ in PM.d_hits(doc, it['parts'], vs_, win[0] - bh, win[1] + bh):
                        PM.add_hl(pages.get(p_) or doc.load_page(p_), r_); n_dhl += 1
                except Exception as ex_:
                    print('  D)행 하이라이트 실패', nid, ex_)
        # ① 운항시간 밖 → 빨간 삭선
        if not active:
            for p_, r_ in it['parts']:
                quads = line_quads(pages[p_], r_)
                if quads:
                    so = pages[p_].add_strikeout_annot(quads); so.set_colors(stroke=RED); so.update()

        # ④ 한국어 브리핑 노트 (요약→상세 2단계 팝업). 라이브러리 없으면 폴백.
        if nid in era:
            written += 1
            summary, detail = era[nid]['summary'], "\n".join(era[nid]['lines'])
            detail += f"\n\n[지도 캡처] 분석 페이지 p.{era_pages[nid]+1} (노탐 옆 '지도' 버튼)"
            # '지도' 버튼 → 분석 페이지
            br = pymupdf.Rect(rect.x1 + 12, rect.y0 + 2, rect.x1 + 40, rect.y0 + 15)
            page.draw_rect(br, color=BLUE, fill=BLUE, radius=0.25)
            ktext(page, (br.x0 + 5, br.y0 + 10), '지도', 8, (1, 1, 1))
            page.insert_link({'kind': pymupdf.LINK_GOTO, 'from': br,
                              'page': era_pages[nid], 'to': pymupdf.Point(0, 0)})
        elif brief and 'summary' in brief:
            written += 1
            summary, detail = brief['summary'], brief['detail']
        else:
            summary, detail = SM.auto_summary(nid, it['full'])   # 라이브러리에 없으면 규칙 기반 자동 요약
            n_auto += 1
        # ⑤ 우리 항로(airway 구간·waypoint)와 일치 → 빨간 네모 (시간대 무관)
        rm_txt = []
        if nid.split()[0] in route_firs:            # 우리 항로가 지나는 FIR 발행 노탐만
            awys, fx = ERA.route_match(nid, it['full'], segs, rfixes, exclude=AIRPORTS)
            if awys or fx:
                toks = [a.split('(')[0] for a in awys] + fx
                info = '우리 항로 일치: ' + ', '.join(awys + fx)
                for p_, r_ in it['parts']:
                    for r in token_rects(pages[p_], r_, toks):
                        sq = pages[p_].add_rect_annot(r + (-1.5, -1, 1.5, 1))
                        sq.set_colors(stroke=RED); sq.set_border(width=1.5)
                        sq.set_info(title='항로 일치', content=info); sq.update()
                matched += 1
                rm_txt = ["[항로 일치 ■빨간 박스]",
                          "  airway: " + (', '.join(awys) or '-'),
                          "  waypoint: " + (', '.join(fx) or '-'),
                          f"  우리 순항고도: FL{cruise}" if cruise else "", ""]
        # ⑥ 3단계 평가 (시간·경로·기종) → '주의'는 노탐 전체 빨간 박스
        ev_txt = []
        if EVAL_SAMPLES == 'ALL' or nid in EVAL_SAMPLES:
            ftxt = it['full']
            vm2 = VALID_RE.search(ftxt)
            if vm2:
                ev = EV.evaluate(nid, ftxt, re.sub(r'\s+', ' ', vm2.group(0)), ectx)
                n_eval[ev['level']] += 1
                ev_txt = ["[평가 · B787 기준]"] + ev['lines'] + [""]
                if ev['level'] == 'warn':
                    for p_, r_ in it['parts']:              # 페이지를 넘으면 페이지마다 박스
                        wb = pages[p_].add_rect_annot(r_ + (-5, -4, 5, 4))
                        wb.set_colors(stroke=RED); wb.set_border(width=2.5)
                        wb.set_info(title='주의 노탐', content=ev['conclusion']); wb.update()
                print(f"  평가 {nid}: {ev['conclusion']}")
                col_, lab_ = PM.BADGE[ev['level']]
                g_ = GOLD.get('items', {}).get(nid) if FKEY == GOLD.get('flight_key') else None
                if g_: lab_ = '확정 · ' + g_['verdict']; col_ = PM.BADGE['warn' if g_['verdict'] == '영향 있음' else 'none'][0]
                PM.badge(page, rect.x1 + (44 if nid in era else 12), rect.y0 + 1,
                         lab_, col_, ktext)
        DUMP.append(dict(nid=nid, page=pno + 1, active=active, text=it['full'], summary=summary, detail=detail,
                         eval=ev_txt[1:-1], route=rm_txt[1:3]))
        note = [f"【{nid}】 {'■ 운항시간 외(삭선)' if not active else '● 유효'}", ""] + gold_note(nid, FKEY) + ev_txt + rm_txt + [
                "[요약]", summary, "",
                "[상세]", detail, "",
                "[약어 풀이]", abbr_txt]
        if it['coords']:
            note += ["", f"[지도] 통합 항로지도 p.{map_pageno+1} (구역 {len(it['coords'])}점)"]
        pt = pymupdf.Point(rect.x1 - 12, rect.y0 + 2)
        ta = page.add_text_annot(pt, "\n".join(note), icon='Note')
        ta.set_colors(stroke=YELLOW); ta.set_info(title=f'NOTAM {nid}'); ta.update()

    if CLEAN and os.environ.get('NOTAM_CLEAN_OUT'):
        import json as _j
        _j.dump(CLEAN_OUT, open(os.environ['NOTAM_CLEAN_OUT'], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        mk = [i for i in CLEAN_OUT if i['marked']]
        print(f"[Rev2 깔끔 표시] 표시 {len(mk)}건 (빨간 박스 {sum(1 for i in mk if i['t'] and i['r'] and i['f'])}) / 표시 없음 {len(CLEAN_OUT) - len(mk)}건")
    if os.environ.get('NOTAM_DUMP'):
        import json as _j
        with open(os.environ['NOTAM_DUMP'], 'w', encoding='utf-8') as f:
            _j.dump(dict(dep=dep, dest=dest, altn=altn, era=FLT['era'], win=[str(w) for w in win], cruise=cruise,
                         route=[(r[0], str(r[3])) for r in route_t], notams=DUMP), f, ensure_ascii=False, indent=1)
    strike = sum(1 for nid in blocks if not items[nid]['active'])
    print(f'항로 일치(빨간 박스): {matched}건')
    print(f"3단계 평가: 주의 {n_eval['warn']} · 참고 {n_eval['info']} · 비해당 {n_eval['none']}")
    print(f'주석 완료: 노탐 {len(blocks)}건  요약(라이브러리) {written}  자동요약 {n_auto}  삭선 {strike}')
    # 결정 23: ① 패키지 전체 주석본(_전체.pdf) ② 노탐 페이지 + 부록만(기본 이름) 2개 저장
    full_dst = re.sub(r'\.pdf$', '_전체.pdf', dst, flags=re.I)
    first_n, last_n = notam_page_range(doc)
    if first_n is not None:
        for pno in range(first_n, (last_n or first_n) + 1):         # [FIR] 제목 줄 → FIR 진입 시각 배지
            pg_ = doc[pno]
            for b_ in pg_.get_text('blocks'):
                mf = re.match(r'\[FIR\]\s*([A-Z]{4})', b_[4])
                if mf and mf.group(1) in fir_wins:
                    s_, e_ = fir_wins[mf.group(1)]
                    PM.badge(pg_, pg_.rect.x1 - 150, b_[1], f'FIR 통과 {s_:%H%M}Z~{e_:%H%M}Z', (0.1, 0.35, 0.85), ktext)
        n_kw = PM.mark_ofp(doc, first_n)
        sr_y, sr_r, n_msa = PM.mark_navlog(doc, first_n)
        print(f'OFP navlog: SR 5~6 노랑 {sr_y} · SR 7+ 빨강 {sr_r} · MSA 10,000ft+ {n_msa}')
        diffs = PM.cfp_ats_check(doc, first_n)
        if diffs:
            for k_, dtx in enumerate(diffs):
                PM.badge(doc[0], 300, 20 + 14 * k_, 'CHECK ' + dtx, (0.85, 0.12, 0.12), ktext)
        print(f'패키지 전체본 표시: OFP·기상 키워드 {n_kw}곳, CFP·ATS 불일치 {len(diffs)}건 {diffs}')
    print(f'D)행 해당 날짜·시간 하이라이트: {n_dhl}곳')
    _full = pymupdf.open('pdf', doc.tobytes())
    print(f'북마크 {PM.set_toc(_full)}개 (전체본)')       # 사본으로 저장 (원본을 정리 저장하면 뒤 작업이 깨짐 — 웹 PyMuPDF)
    _full.save(full_dst, garbage=3, deflate=True); _full.close()
    print(f'저장(패키지 전체 {doc.page_count}쪽): {full_dst}')
    # 노탐 패키지 페이지 + 부록(지도·분석)만 남기고 OFP 등은 삭제
    first, last = notam_page_range(doc)
    if first is not None and last is not None:
        keep = list(range(first, last + 1)) + list(range(orig_pages, doc.page_count))
        doc.select(keep)
        PM.set_toc(doc)
        print(f'노탐 페이지만 유지: 원본 p{first+1}~p{last+1} + 부록 {doc.page_count-(last-first+1)}쪽 → 총 {doc.page_count}쪽')
    doc.save(dst, garbage=4, deflate=True)
    print(f'저장: {dst}')
    return dst

if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else 'BKK261123.pdf'
    dst = sys.argv[2] if len(sys.argv) > 2 else None      # 미지정 시 콜사인_출발-도착_날짜.pdf
    annotate(src, dst)
