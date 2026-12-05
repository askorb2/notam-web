"""[Rev2] 깔끔한 표시 — 시간·경로·연료(성능)를 합쳐 노탐에 표시하고, 쉬운 말 한 단락으로 설명.

표시 규칙 (기장님 2026-12-02)
  - 시간 ○ · 경로 ○ · 연료/성능 ○ 셋 다  → 노탐 전체 빨간 박스 (+ 시간·경로 하이라이트, 연료 배지)
  - 일부만 해당                         → 해당 부분만 표시
        시간 ○ = 해당 날짜·시간 노란 하이라이트 / 시간 × = 시간 줄에만 빨간 삭선
        경로 ○ = 해당 부분(공항·airway·WPT·좌표)에 하늘색 하이라이트 (경로는 삭선 안 씀)
        연료 ○ = 오른쪽 배지
  - 셋 다 해당 없음                     → 아무 표시 안 함 (말풍선도 없음)
판정 자체는 그대로(Rev1 시간·경로 평가 + Rev2 FA 연료 판정). 바뀐 것은 보여주는 방식뿐.
공항 노탐의 시간은 Rev2 역할별 창(출발 ETD±1h, 목적지 ETA±1h, 교체 ETA+1h±1h, Refile, EDTO SUITABLE …)으로 다시 본다.
"""
import os, re
from datetime import timedelta
from math import radians, degrees, sin, cos, atan2, sqrt
import pymupdf

YEL = (1, 0.93, 0.3)
SKY = (0.55, 0.82, 1.0)
RED = (0.85, 0.1, 0.1)
FUEL_HIT = {'영향 있음', '추후 판단', '조건부 영향'}
BADGE = {'영향 있음': ('연료 추가 가능', (0.85, 0.1, 0.1)), '추후 판단': ('연료 판단 보류', (0.5, 0.2, 0.7)),
         '조건부 영향': ('연료 조건부', (0.85, 0.45, 0.0))}

CAT_KO = {'RUNWAY': '활주로', 'RUNWAY LIGHT': '활주로 등화', 'TAXIWAY': '유도로', 'TAXIWAY LIGHT': '유도로 등화',
          'APPROACH': '접근 절차', 'APPROACH LIGHT': '접근등', 'DEPARTURE': '출발 절차', 'ARRIVAL': '도착 절차',
          'NAVAID': '항행안전시설', 'GPS': 'GPS', 'COMMUNICATION': '통신', 'OBSTRUCTION': '장애물',
          'AIRSPACE': '공역', 'AIRWAY': '항로', 'RAMP': '계류장', 'AIRPORT': '공항 운영', 'OTHER': '기타',
          'COMPANY ADVISORY': '회사 공지', 'COMPANY MINIMA FOR CAT II/III': '회사 CAT II/III 최저치',
          'DEPARTURE AIRPORT TECHNICAL INFORMATION': '출발공항 기술정보', 'SERVICE': '공항 서비스',
          'APRON': '계류장', 'STAR': '도착 절차', 'SID': '출발 절차', 'FUEL': '급유', 'WARNING': '경고',
          'OBSTACLE': '장애물', 'HELIPORT': '헬기장', 'AERODROME': '공항 운영'}
ROLE_KO = {'출발': '출발', '목적지': '목적지', '목적지 교체': '목적지 교체', 'Refile 공항': 'Refile 공항',
           'Refile 교체': 'Refile 교체', 'EDTO ERA': 'EDTO 회항', '3% ERA': '3% 회항', 'OFP 미지정 [ERA]': '회항(ERA)'}
NID_LINE = re.compile(r'^([A-Z]{4}\s+(?:[A-Z]+\d+|[A-Z]\d{4})/\d{2})\s*$')


# ───────────────────────────── 노탐 종류 (패키지의 ◼ 머리글)
def categories(doc, first, last):
    out, cur = {}, None
    for pno in range(first, last + 1):
        for ln in doc[pno].get_text().split('\n'):
            s = ln.strip()
            if s.startswith('◼'):
                cur = s.lstrip('◼ ').strip()
            elif re.match(r'^\[(DEP|DEST|ALTN|REFILE|EDTO|ERA|FIR|ENRT|ENR)\]', s):
                cur = None
            else:
                m = NID_LINE.match(s)
                if m:
                    out.setdefault(re.sub(r'\s+', ' ', m.group(1)), cur)
    return out


def cat_ko(c, nid):
    if not c:
        return '노탐'
    return CAT_KO.get(c, c.title())


# ───────────────────────────── 거리·방위
def nm_brg(a, b):
    la1, lo1, la2, lo2 = map(radians, (a[0], a[1], b[0], b[1]))
    d = 2 * 3440.065 * atan2(sqrt(sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2),
                             sqrt(1 - (sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2)))
    y = sin(lo2 - lo1) * cos(la2)
    x = cos(la1) * sin(la2) - sin(la1) * cos(la2) * cos(lo2 - lo1)
    return d, (degrees(atan2(y, x)) + 360) % 360


def dir_ko(b):
    return ['북', '북동', '동', '남동', '남', '남서', '서', '북서'][int(((b + 22.5) % 360) // 45)] + '쪽'


# ───────────────────────────── Rev2 공항 시간 창
def rev2_windows(F0):
    from fuel_plan import windows
    from datetime import datetime
    W = {}
    for w in windows(F0):
        if not w.get('from'):
            continue
        a, b = datetime.fromisoformat(w['from']), datetime.fromisoformat(w['to'])
        if w['role'] == '출발':
            a, b = a - timedelta(hours=1), b + timedelta(hours=1)
        W.setdefault(w['airport'], []).append((w['role'], a, b))
    return W


def airport_time(text, valid, wins):
    """→ (hit, 설명). wins=[(역할, a, b)]"""
    from runway_status import active_intervals
    hits, miss = [], []
    for role, a, b in wins:
        iv, _ = active_intervals({'valid': valid, 'text': text}, a, b)
        (hits if iv else miss).append((role, a, b, iv))
    if hits:
        segs = []
        for role, a, b, iv in hits:
            r = ROLE_KO.get(role, role)
            if len(iv) == 1 and iv[0][0] <= a and iv[0][1] >= b:
                segs.append(f"{r} 시간대({a:%H%M}~{b:%H%M}Z) 내내 유효")
            else:
                segs.append(f"{r} 시간대 중 " + ', '.join(f"{s:%H%M}~{e:%H%M}Z" for s, e in iv) + " 유효")
        return True, '해당 — ' + ' / '.join(segs)
    role, a, b, _ = miss[0]
    return False, f"해당 안 됨 — {ROLE_KO.get(role, role)} 시간대({a:%H%M}~{b:%H%M}Z)에는 유효하지 않음"


# ───────────────────────────── 연료 한 줄 (FA 판정 → 쉬운 말)
def plain_why(it):
    w, p = it['why'], it['path']
    if p == '①':
        s = w.split(': ', 1)[1] if ': ' in w else w
        s = re.sub(r'\s*\((?:Q\d+|Note \d|F\d|차트 확인|GPS 노탐[^)]*)[^)]*\)', '', s)
        left, _, right = s.partition(' → ')
        its = left.split('; ')
        left = its[0] + (f' 외 {len(its) - 1}건' if len(its) > 1 else '')
        return (left + (' → ' + right if right else '')).strip()
    if p == '④':
        m = re.search(r'\(([^()]*확인[^()]*)\)\s*$', w)
        return '이착륙 성능에 영향 가능 → EFB 성능 계산으로 확인' + (f" ({m.group(1)})" if m else '')
    if p == '②':
        return w.split(' — ')[0].split('. Rev1')[0] + ' 관련 — 항로 대체 수단 확인'
    if p == '③':
        return '흐름 통제·간격 분리로 지연·홀딩 가능'
    if p == '⑤':
        return w.split('→')[-1].strip()
    return w[:80]


def safety_of(fa):
    for x in (fa or {}).get('items', []):
        if '【안전】' in x['why']:
            return x['why'].split('【안전】', 1)[1].split('→ 연료')[0].split('. 항로')[0].strip()
    return None


def fuel_line(fa):
    if not fa or fa['level'] not in FUEL_HIT:
        sf = safety_of(fa)
        return False, '추가 필요 없음' + (' — 경로 변경과 무관' if sf else '')
    tops = [x for x in fa['items'] if x['level'] == fa['level']]
    why = ' / '.join(dict.fromkeys(plain_why(x) for x in tops))
    head = {'영향 있음': '추가 가능성 있음', '추후 판단': '판단 보류', '조건부 영향': '조건에 따라 추가 가능'}[fa['level']]
    return True, f"{head} — {why}"


def badge_of(fa):
    lab, col = BADGE[fa['level']]
    if fa['level'] == '조건부 영향' and fa['paths'] == ['④']:
        lab = '성능 확인'
    return lab, col


# ───────────────────────────── PDF 표시 도우미
def hl(page, r, color, title):
    a = page.add_highlight_annot(r)
    a.set_colors(stroke=color); a.set_info(title=title); a.update()


def time_lines(page, clip):
    """유효기간 머리 줄 + D)행(E) 전까지) 의 줄 rect"""
    from notam_annotate import VALID_RE
    out, on = [], False
    for blk in page.get_text('dict', clip=clip).get('blocks', []):
        for ln in blk.get('lines', []):
            t = ''.join(s['text'] for s in ln['spans']).strip()
            if re.match(r'^(E|F|G|COMMENT)\)', t):
                on = False
            if t.startswith('D)'):
                on = True
            if on or VALID_RE.search(t):
                out.append(pymupdf.Rect(ln['bbox']))
    return out


def valid_line(page, clip):
    from notam_annotate import VALID_RE
    for blk in page.get_text('dict', clip=clip).get('blocks', []):
        for ln in blk.get('lines', []):
            if VALID_RE.search(''.join(s['text'] for s in ln['spans'])):
                return pymupdf.Rect(ln['bbox'])
    return None


def first_token(page, clip, tok):
    rs = page.search_for(tok, clip=clip)
    return rs[:1]


# ───────────────────────────── 공항 확대 지도 (장애물 등 좌표가 공항 가까이 있는 노탐)
STREET = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}'


def airport_map_png(apt, arp, pts, png, size=(1100, 900)):
    """pts=[(번호, lat, lon)] → 공항 확대 지도 PNG. 반경 1·2·3NM 원, 번호 표시."""
    import notam_annotate as NA
    if NA.StaticMap is None:
        return False
    from PIL import ImageDraw
    from math import log, tan, pi
    try:
        m = NA.StaticMap(size[0], size[1], url_template=STREET)
        m.add_marker(NA.CircleMarker((arp[1], arp[0]), '#1f5fd0', 1))
        for _, la, lo in pts:
            m.add_marker(NA.CircleMarker((lo, la), '#dc2626', 1))

        def merc(la, lo, z):
            return (((lo + 180.) / 360) * 2 ** z * 256,
                    (1 - log(tan(la * pi / 180) + 1 / cos(la * pi / 180)) / pi) / 2 * 2 ** z * 256)
        allp = [arp] + [(la, lo) for _, la, lo in pts]
        las = [a for a, _ in allp]; los = [b for _, b in allp]
        c_la, c_lo = (min(las) + max(las)) / 2, (min(los) + max(los)) / 2
        z = 16
        while z > 10:                       # 공항 기준점과 모든 점이 여백 90px 안에 들어오는 가장 큰 확대
            xs = [merc(a, b, z) for a, b in allp]
            if max(x for x, _ in xs) - min(x for x, _ in xs) < size[0] - 180 and max(y for _, y in xs) - min(y for _, y in xs) < size[1] - 180:
                break
            z -= 1
        z = min(z, 15)
        img = m.render(zoom=z, center=[c_lo, c_la]).convert('RGB')
        d = ImageDraw.Draw(img)
        from PIL import ImageFont
        KB = lambda sz: ImageFont.truetype(NA._first('C:/Windows/Fonts/malgunbd.ttf', NA.NANUM_B), sz)

        def px(la, lo):
            x = ((lo + 180.) / 360) * 2 ** z
            y = (1 - log(tan(la * pi / 180) + 1 / cos(la * pi / 180)) / pi) / 2 * 2 ** z
            return m._x_to_px(x), m._y_to_px(y)
        cx, cy = px(*arp)
        for r_nm in (1, 2, 3, 4):
            _, ey = px(arp[0] + r_nm / 60, arp[1])
            rr = abs(cy - ey)
            if rr > max(size):
                break
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(31, 95, 208), width=2)
            d.text((cx + 4, cy - rr - 2), f'{r_nm}NM', fill=(31, 95, 208), font=KB(15), anchor='lb',
                   stroke_width=3, stroke_fill=(255, 255, 255))
        d.text((cx, cy), '+', fill=(31, 95, 208), font=KB(28), anchor='mm', stroke_width=3, stroke_fill=(255, 255, 255))
        d.text((cx + 10, cy + 8), f'{apt} 기준점', fill=(31, 95, 208), font=KB(14), stroke_width=3, stroke_fill=(255, 255, 255))
        placed = [px(la, lo) for _, la, lo in pts]
        lab = []
        for no, la, lo in pts:
            x, y = px(la, lo)
            d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=(220, 38, 38), outline=(255, 255, 255), width=2)
        for no, la, lo in pts:              # 번호 글자: 다른 점·글자와 안 겹치는 자리 (오른쪽→왼쪽→위→아래 …)
            x, y = px(la, lo)
            for k, (ox, oy) in enumerate([(10, -9), (-24, -9), (-6, -28), (-6, 9), (10, -26), (-24, -26), (10, 8), (-24, 8), (24, -9), (-38, -9)]):
                bx, by = x + ox, y + oy
                if all(not (abs(bx + 7 - cx_) < 14 and abs(by + 9 - cy_) < 12) for cx_, cy_ in placed) and                    all(not (abs(bx - lx) < 20 and abs(by - ly) < 16) for lx, ly in lab):
                    break
            lab.append((bx, by))
            if k:
                d.line([(x, y), (bx + 7, by + 9)], fill=(180, 20, 20), width=1)
            d.text((bx, by), str(no), fill=(180, 20, 20), font=KB(15), stroke_width=3, stroke_fill=(255, 255, 255))
        d.text((size[0] - 8, size[1] - 6), 'Map © Esri', fill=(90, 90, 90), font=NA._font(11), anchor='rd')
        img.save(png)
        return True
    except Exception as ex:
        print('  공항 확대 지도 실패:', apt, ex)
        return False


def build_airport_pages(doc, groups, airports, map_dir, back):
    """groups={apt: [(nid, lat, lon, 설명)]} → {nid: 지도 쪽 번호}"""
    import notam_annotate as NA
    pages = {}
    for apt, lst in groups.items():
        arp = airports[apt]
        pts = [(i + 1, la, lo) for i, (_, la, lo, _) in enumerate(lst)]
        png = os.path.join(map_dir, f'apt_{apt}.png')
        ok = airport_map_png(apt, arp, pts, png)
        pg = doc.new_page(width=842, height=1190)
        first_pg = doc.page_count - 1
        NA.ktext(pg, (40, 46), f'{apt} 공항 주변 노탐 위치 (확대 지도)', 16, (0.1, 0.2, 0.5))
        NA.ktext(pg, (40, 66), '+ = 공항 기준점(ARP) · 파란 원 = 기준점에서 1·2·3NM · 빨간 점 번호 = 아래 목록', 9, (0.35, 0.35, 0.35))
        y = 80
        if ok:
            r = pymupdf.Rect(40, y, 802, y + 762 * 900 / 1100)
            pg.insert_image(r, filename=png); pg.draw_rect(r, color=(0.6, 0.6, 0.6), width=0.6)
            y = r.y1 + 22
        else:
            NA.ktext(pg, (40, y + 20), '(지도 생성 실패 — 인터넷 연결 확인)', 11, RED); y += 50
        for i, (nid, la, lo, desc) in enumerate(lst):
            dist, brg = nm_brg(arp, (la, lo))
            line = f"{i + 1:>2}.  {nid}   {dir_ko(brg)} {dist:.1f}NM   {desc}"
            NA.ktext(pg, (44, y), line[:110], 9.5)
            bp = back.get(nid)
            if bp:
                pg.insert_link({'kind': pymupdf.LINK_GOTO, 'from': pymupdf.Rect(40, y - 10, 802, y + 3),
                                'page': bp[0], 'to': pymupdf.Point(0, max(0, bp[1].y0 - 20))})
            y += 15
            if y > 1160:
                pg = doc.new_page(width=842, height=1190); y = 50
        NA.ktext(pg, (40, y + 10), '목록 줄을 누르면 노탐 원문으로 돌아갑니다.', 8.5, (0.35, 0.35, 0.35))
        for nid, *_ in lst:
            pages[nid] = first_pg
    return pages


def near_airport(nid, coords, airports, max_nm=15):
    apt = nid.split()[0]
    if apt not in airports or not coords:
        return None
    ds = [nm_brg(airports[apt], (la, lo)) for _, la, lo in coords]
    if min(d for d, _ in ds) > max_nm:
        return None
    return apt, ds[0]


# ───────────────────────────── 한 노탐 처리
def process(doc, page, pages, it, nid, cat, summary, ev, fa, rev2w, era_a, apt_pg, map_pageno, ktext, PM, win, bh):
    """표시하고, 쉬운 말 설명(dict) 반환. 표시 없으면 marked=False."""
    from notam_annotate import VALID_RE
    issuer = nid.split()[0]
    vm = VALID_RE.search(it['full'])
    valid = re.sub(r'\s+', ' ', vm.group(0)) if vm else ''
    # ① 시간
    if issuer in rev2w and valid:
        t_hit, t_txt = airport_time(it['full'], valid, rev2w[issuer])
    elif era_a and not (ev and ev['r_st'] == 'hit'):
        t_hit = bool(era_a['act_pass'])
        tp = era_a['t_pass']
        t_txt = (f"해당 — 구역 최근접 통과 {tp:%H%M}Z 무렵 활성" if t_hit
                 else f"해당 안 됨 — 구역 최근접 통과 {tp:%H%M}Z 무렵에는 비활성")
    elif ev:
        t_hit = ev['t_st'] == 'hit'
        if t_hit:
            iv = ev['at_ref']
            if iv and ev['wins'] and len(iv) == 1 and iv[0][0] <= ev['wins'][0][0] and iv[0][1] >= ev['wins'][-1][1]:
                iv = []
            t_txt = '해당 — ' + (ev['r_when'] + ' 중 ' if ev['r_when'] else '운항 중 ') + \
                (', '.join(f"{s:%H%M}~{e:%H%M}Z" for s, e in iv[:3]) + ' 유효' if iv else '내내 유효')
        else:
            t_txt = '해당 안 됨 — ' + (f"{ev['r_when']}에는 유효하지 않음" if ev['r_when'] else '운항 시간대에 유효하지 않음')
    else:
        t_hit, t_txt = bool(it['active']), ('해당' if it['active'] else '해당 안 됨')
    # ② 경로
    near = near_airport(nid, it['coords'], PM_AIRPORTS)
    r_toks, r_coords = [], False
    if ev and ev['a_st'] == 'miss':
        r_hit, r_txt = False, '해당 안 됨 — 기종 조건이 B787과 맞지 않음'
    elif issuer in rev2w:
        roles = ' · '.join(dict.fromkeys(ROLE_KO.get(r, r) for r, *_ in rev2w[issuer]))
        r_hit, r_txt = True, f"해당 — {roles} 공항({issuer})"
        if ev and ev['r_st'] == 'miss' and ('회사' in ev['r_desc'] or '주기장' in ev['r_desc'] or '정기편' in ev['r_desc']):
            r_hit, r_txt = False, '해당 안 됨 — ' + ev['r_desc']
        if near:
            r_txt += f" · 공항 기준점에서 {dir_ko(near[1][1])} {near[1][0]:.1f}NM"
            r_coords = True
        else:
            r_toks = [issuer]
    elif ev and ev['r_st'] == 'hit':
        r_hit = True
        r_txt = '해당 — ' + (('항로 ' + ev['r_desc'].replace('일치: ', '')) if ev['toks'] else ev['r_desc'])
        r_toks = ev['toks'] or [issuer]
    elif era_a and era_a.get('tag') in ('hit', 'near'):
        d_ = era_a['dist']
        r_hit, r_coords = True, True
        r_txt = (f"해당 — 항로가 구역을 지나감 ({era_a.get('wp', '')} 부근)" if d_ <= 0.5
                 else f"해당 — 항로에서 약 {d_:.0f}NM ({era_a.get('wp', '')} 부근)")
    else:
        r_hit = False
        if era_a:
            r_txt = f"해당 안 됨 — 항로에서 약 {era_a['dist']:.0f}NM 떨어짐"
        elif ev and ev['r_st'] == 'cond':
            r_txt = '해당 안 됨 — 항로는 겹치나 적용 조건이 다름 (' + ev['r_desc'].split('단, 적용 조건 불일치: ')[-1] + ')'
        elif ev:
            r_txt = '해당 안 됨 — ' + ev['r_desc']
        else:
            r_txt = '해당 안 됨'
    # ③ 연료·성능
    f_hit, f_txt = fuel_line(fa)
    info = dict(nid=nid, cat=cat, summary=summary, time=t_txt, route=r_txt, fuel=f_txt,
                t=t_hit, r=r_hit, f=f_hit, level=(fa or {}).get('level', '영향 없음'), page=it['pno'] + 1,
                safety=safety_of(fa))
    info['marked'] = True
    if not (r_hit or f_hit):          # 시간만 해당(경로 무관) → 우리와 상관없음: 표시 안 함
        info['marked'] = False
        # 모든 노탐은 분석 말풍선을 단다 (회색 = 우리와 무관). 줄·삭선은 없음 (기장님 2026-12-02)
        place_labels(page, pages, it, nid, info, fa, era_a, apt_pg, map_pageno, ktext, PM, gray=True)
        return info
    # ── 표시
    if t_hit:
        n = 0
        if vm and ev is not None:
            try:
                import notam_eval as EV
                vs_ = EV.parse_valid(valid)[0]
                for p_, r_ in PM.d_hits(doc, it['parts'], vs_, win[0] - bh, win[1] + bh):
                    hl(pages[p_], r_, YEL, '이번 편 해당 시간'); n += 1
            except Exception:
                pass
        if not n:
            vr = valid_line(pages[it['parts'][0][0]], it['parts'][0][1])
            if vr:
                hl(pages[it['parts'][0][0]], vr, YEL, '이번 편 해당 시간')
    else:
        for p_, r_ in it['parts']:
            qs = time_lines(pages[p_], r_)
            if qs:
                so = pages[p_].add_strikeout_annot(qs); so.set_colors(stroke=RED); so.set_info(title='이번 편 시간대 아님'); so.update()
    if r_hit:
        if r_coords:
            for p_, r_ in it['coord_rects']:
                hl(pages[p_], r_, SKY, '위치')
        elif r_toks != [issuer]:            # 노탐 번호 옆 공항·FIR 코드는 하이라이트 안 함 (기장님 2026-12-02)
            import notam_annotate as NA
            for p_, r_ in it['parts']:
                rs = NA.token_rects(pages[p_], r_, r_toks)
                if r_toks == [issuer]:
                    rs = rs[:1]
                for r in rs:
                    hl(pages[p_], r, SKY, '우리 경로 해당')
                if rs and r_toks == [issuer]:
                    break
    if t_hit and r_hit and f_hit:
        for p_, r_ in it['parts']:
            wb = pages[p_].add_rect_annot(r_ + (-5, -4, 5, 4))
            wb.set_colors(stroke=RED); wb.set_border(width=2.5)
            wb.set_info(title='확인 필요 노탐', content='시간·경로·연료(성능) 모두 해당'); wb.update()
    place_labels(page, pages, it, nid, info, fa, era_a, apt_pg, map_pageno, ktext, PM,
                 red=(t_hit and r_hit and f_hit))
    return info


def badge_w(text, fs=7.5):
    return 7 + sum(fs * (0.95 if ord(c) > 0x1100 else 0.56) for c in text)


def map_button(page, x, y, tgt, gray=False):
    col = (0.55, 0.55, 0.55) if gray else (0.1, 0.35, 0.85)
    br = pymupdf.Rect(x, y, x + 26, y + 12)
    page.draw_rect(br, color=col, fill=col, radius=0.25)
    import notam_annotate as NA
    NA.ktext(page, (br.x0 + 4.5, br.y0 + 9.3), '지도', 7.3, (1, 1, 1))
    page.insert_link({'kind': pymupdf.LINK_GOTO, 'from': br, 'page': tgt, 'to': pymupdf.Point(0, 0)})
    return br.x1 + 4


def place_labels(page, pages, it, nid, info, fa, era_a, apt_pg, map_pageno, ktext, PM, red=False, gray=False):
    """말풍선 = 노탐 번호 줄 오른쪽 끝, 배지·지도 버튼 = 그 오른쪽 (기장님 2026-12-02)."""
    rect = it['rect']
    tgt = apt_pg.get(nid)
    if tgt is None and era_a and '_page' in era_a:
        tgt = era_a['_page']
    nr = (page.search_for(nid.split()[1], clip=rect) or [None])[0]
    x0 = max(rect.x1, nr.x1 if nr else rect.x1) + 2
    y0 = (nr.y0 - 1) if nr else rect.y0 + 1
    pt = pymupdf.Point(x0, y0)
    ta = page.add_text_annot(pt, note_text(info), icon='Comment')
    ta.set_colors(stroke=RED if red else (0.6, 0.6, 0.6) if gray else (0.95, 0.75, 0.1))
    ta.set_info(title=f"{info['cat']} · {nid}"); ta.update()
    # 배지(성능 확인·연료 조건부 등)는 붙이지 않음 (기장님 2026-12-03) — 판정 내용은 말풍선에만
    x, y = x0 + 32, y0 + 2          # 말풍선 아이콘(iPad에서 약 28pt)과 안 겹치게
    if tgt is not None:
        map_button(page, x, y, tgt, gray=gray)
        for p_, r_ in it['coord_rects']:
            pages[p_].insert_link({'kind': pymupdf.LINK_GOTO, 'from': r_, 'page': tgt, 'to': pymupdf.Point(0, 0)})


def note_text(i):
    ok = lambda b: '○' if b else '×'
    return (f"[{i['cat']}] {i['summary']}\n\n"
            f"{ok(i['t'])} 시간: {i['time']}\n"
            f"{ok(i['r'])} 경로: {i['route']}\n"
            f"{ok(i['f'])} 영향: {i['fuel']}"
            + (f"\n\n⚠ 안전: {i['safety']}" if i.get('safety') else ''))


PM_AIRPORTS = {}      # notam_annotate가 채움 (공항 좌표)
