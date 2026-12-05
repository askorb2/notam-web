# -*- coding: utf-8 -*-
"""패키지 표시 보조 (v2.4) — 형광펜 사이트(texthighlighter) 아이디어를 우리 방식으로 다시 구현
  - find_coords   : 여러 좌표 형식 인식 (DDMMSS/DDMM, 공백, 소수, N/E 접두)
  - d_hits        : D)행에서 이번 편 날짜·시간에 해당하는 토큰 위치 → 노란 하이라이트
  - badge         : 노탐 제목 줄 오른쪽 여백 배지 (판정·FIR 진입 시각)
  - mark_ofp      : OFP·기상 페이지 키워드 형광펜 (패키지 전체본)
  - set_toc       : 북마크 (OFP / 기상 / NOTAM 1·2·3 → DEP·DEST·ALTN·ERA·FIR / 지도·분석)
"""
import re
from datetime import timedelta

MON = {'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
       'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12}
WDAY = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4, 'SAT': 5, 'SUN': 6}
HL = (1.0, 0.85, 0.2)                    # 하이라이트 노랑

# ───────────────────────────── 좌표
_C1 = re.compile(r'(?<![\dA-Z])(\d{2})(\d{2})(\d{2})?(?:\.(\d+))?([NS])\s?(\d{3})(\d{2})(\d{2})?(?:\.(\d+))?([EW])(?![\dA-Z])')
_C2 = re.compile(r'(?<![\dA-Z])([NS])(\d{2})(\d{2})(\d{2})?(?:\.(\d+))?\s?([EW])(\d{3})(\d{2})(\d{2})?(?:\.(\d+))?(?![\d])')

def _dec(d, m, s, frac, last_is_sec):
    v = int(d) + int(m) / 60
    if s: v += (int(s) + (float('0.' + frac) if frac and last_is_sec else 0)) / 3600
    elif frac: v += float('0.' + frac) / 60
    return v

def find_coords(text):
    """[(원문, lat, lon)] — 같은 위치의 중복 없이 원문 순서대로.
    줄바꿈으로 잘린 좌표(예: '3538' / '10N1272850E')도 이어 붙여 인식 → 원문에 줄바꿈('\\n')이 남아 있음 (v2.5)"""
    keep, omap = [], []
    i, n = 0, len(text)
    while i < n:                                   # 숫자·N/S 뒤 줄바꿈 + 숫자·N/S/E/W 앞 → 붙인다
        c = text[i]
        if c == '\n' and keep and re.match(r'[\dNS.]', keep[-1]):
            j = i
            while j < n and text[j] in ' \t\n': j += 1
            k = len(keep)
            while k > 0 and keep[k - 1] in ' \t': k -= 1
            if j < n and re.match(r'[\dNSEW.]', text[j]) and k == len(keep):
                i = j; continue
        keep.append(c); omap.append(i); i += 1
    joined = ''.join(keep)
    res = []
    for s, la, lo, a, b in _find_coords(joined):
        os_, oe = omap[a], omap[b - 1] + 1
        res.append((text[os_:oe], la, lo))
    return res

def _find_coords(text):
    out, spans = [], []
    for m in _C1.finditer(text):
        la_d, la_m, la_s, la_f, ns, lo_d, lo_m, lo_s, lo_f, ew = m.groups()
        lat, lon = _dec(la_d, la_m, la_s, la_f, bool(la_s)), _dec(lo_d, lo_m, lo_s, lo_f, bool(lo_s))
        if lat > 90 or lon > 180: continue
        out.append((m.start(), m.end(), m.group(0), -lat if ns == 'S' else lat, -lon if ew == 'W' else lon)); spans.append(m.span())
    for m in _C2.finditer(text):
        if any(a <= m.start() < b for a, b in spans): continue
        ns, la_d, la_m, la_s, la_f, ew, lo_d, lo_m, lo_s, lo_f = m.groups()
        lat, lon = _dec(la_d, la_m, la_s, la_f, bool(la_s)), _dec(lo_d, lo_m, lo_s, lo_f, bool(lo_s))
        if lat > 90 or lon > 180: continue
        out.append((m.start(), m.end(), m.group(0), -lat if ns == 'S' else lat, -lon if ew == 'W' else lon))
    out.sort()
    return [(s, round(la, 5), round(lo, 5), a, b) for a, b, s, la, lo in out]

# ───────────────────────────── D)행 하이라이트
def flight_days(w0, w1):
    d, out = w0.replace(hour=0, minute=0), {}
    while d <= w1:
        out[(d.month, d.day)] = d; d += timedelta(days=1)
    return out

def _words_after_D(page, clip):
    """clip 안에서 'D)' 다음 ~ 'E)' 전 단어들 [(text, rect)] (읽는 순서)"""
    import pymupdf
    ws = sorted(page.get_text('words', clip=clip), key=lambda w: (w[5], w[6], w[7]))
    out, on = [], False
    for w in ws:
        t = w[4]
        if t.startswith('E)') or t.startswith('F)') or t.startswith('COMMENT)'): on = False
        if t == 'D)' or t.startswith('D)'):
            on = True; t = t[2:]
            if not t: continue
        if on: out.append((t.strip(','), pymupdf.Rect(w[:4])))
    return out

def d_hits(doc, parts, vs, w0, w1):
    """D)행 토큰 중 이번 편(운항창 w0~w1)에 해당하는 날짜·시간 → [(pno, rect)]"""
    words = []
    for p_, r_ in parts:
        words += [(p_, t, r) for t, r in _words_after_D(doc[p_], r_)]
    if not words: return []
    days = flight_days(w0, w1)
    hits, grp, grp_days, month, i = [], [], [], vs.month, 0
    def flush_time(p_, t, r):
        h1, m1, h2, m2 = int(t[:2]), int(t[2:4]), int(t[5:7]), int(t[7:9])
        for dd in (grp_days or list(days.values())):
            s = dd.replace(hour=h1, minute=m1); e = dd.replace(hour=h2, minute=m2)
            if e <= s: e += timedelta(days=1)
            if s < w1 and e > w0: hits.append((p_, r)); return True
        return False
    while i < len(words):
        p_, t, r = words[i]
        if t in MON: month = MON[t]; i += 1; continue
        if re.fullmatch(r'\d{4}[-/]\d{4}', t):
            ok = flush_time(p_, t, r)
            if ok: hits.extend(grp)
            i += 1
            if i < len(words) and not re.fullmatch(r'\d{4}[-/]\d{4}', words[i][1]):
                grp, grp_days = [], []
            continue
        if t in ('H24', 'DLY', 'DAILY'):
            i += 1; continue
        mm = re.fullmatch(r'(\d{1,2})-([A-Z]{3})', t)           # 30-DEC 04
        if mm and i + 1 < len(words) and re.fullmatch(r'\d{1,2}', words[i + 1][1]):
            m2, d2 = MON.get(mm.group(2)), int(words[i + 1][1])
            a = (month, int(mm.group(1))); month = m2 or month
            rng = [k for k in days if a <= k <= (month, d2) or (a > (month, d2) and (k >= a or k <= (month, d2)))]
            if rng:
                grp += [(p_, r), (words[i + 1][0], words[i + 1][2])]; grp_days += [days[k] for k in rng]
            i += 2; continue
        md = re.fullmatch(r'(\d{1,2})(?:-(\d{1,2}))?', t)
        if md:
            a, b = int(md.group(1)), int(md.group(2) or md.group(1))
            rng = [days[(month, x)] for x in range(a, b + 1) if (month, x) in days] if 1 <= a <= 31 else []
            if rng: grp.append((p_, r)); grp_days += rng
            i += 1; continue
        mw = re.fullmatch(r'([A-Z]{3})(?:-([A-Z]{3}))?', t)
        if mw and mw.group(1) in WDAY:
            a, b = WDAY[mw.group(1)], WDAY[mw.group(2) or mw.group(1)]
            span = range(a, b + 1) if a <= b else [*range(a, 7), *range(0, b + 1)]
            rng = [dd for dd in days.values() if dd.weekday() in span]
            if rng: grp.append((p_, r)); grp_days += rng
        i += 1
    if grp and not any(re.fullmatch(r'\d{4}[-/]\d{4}', w[1]) for w in words):
        hits.extend(grp)                                         # 시간 없는 D)행 = 그 날 종일
    seen, out = set(), []
    for p_, r in hits:
        k = (p_, round(r.x0), round(r.y0))
        if k not in seen: seen.add(k); out.append((p_, r))
    return out

def add_hl(page, rect):
    a = page.add_highlight_annot(rect)
    a.set_colors(stroke=HL); a.set_info(title='이번 편 해당 날짜·시간'); a.update()

# ───────────────────────────── 오른쪽 여백 배지
BADGE = {'warn': ((0.85, 0.12, 0.12), '주의'), 'info': ((0.85, 0.55, 0.05), '참고'), 'none': ((0.5, 0.5, 0.5), '비해당')}

def badge(page, x, y, text, color, ktext):
    """x,y = 왼쪽 위. 흰 바탕 둥근 테두리 + 색 글자 (한글은 ktext로)"""
    import pymupdf
    fs = 7.5
    w = 7 + sum(fs * (0.95 if ord(c) > 0x1100 else 0.56) for c in text)
    x = max(2, min(x, page.rect.x1 - w - 3))
    r = pymupdf.Rect(x, y, x + w, y + 12)
    page.draw_rect(r, color=color, fill=(1, 1, 1), width=0.9, radius=0.3)
    ktext(page, (r.x0 + 3.5, r.y0 + 9), text, fs, color)
    return r

# ───────────────────────────── OFP·기상 키워드 형광펜 (패키지 전체본)
OFP_WORDS = {'TRIP', 'ALTN', 'REFILE', 'DISC', 'FOD', 'TOW', 'LDW', 'ZFW', 'MTOW', 'MLDW', 'AGTOW', 'EDTO', 'ETP',
             'ERA', 'MEL', 'CDL', 'TANKERING', 'CAUTION', 'RQRD'}
OFP_PHRASES = ['FINAL RES', '3 PCT CONT', '5 PCT CONT', 'RQD TAKEOFF', 'PLN TAKEOFF', 'NO COMPANY', 'NOT APPLIED']
WX_WORDS = {'TS', 'TSRA', '+TSRA', '-TSRA', 'TSGR', 'VCTS', 'FZRA', 'FZDZ', 'FZFG', '+SN', 'SN', 'BLSN', 'GR', 'SQ',
            'FC', 'VA', 'CB', 'SEV', '+RA', 'DS', 'SS'}

def mark_ofp(doc, first_notam_page):
    """NOTAM 앞(OFP·FPL·기상) 페이지에 키워드 형광펜. 반환: 표시 수"""
    n, in_wx = 0, False
    for pno in range(0, first_notam_page):
        pg = doc[pno]; txt = pg.get_text()
        if 'WEATHER BRIEFING' in txt: in_wx = True
        words = WX_WORDS | OFP_WORDS if in_wx else OFP_WORDS
        for w in pg.get_text('words'):
            if w[4].strip('.,').split('/')[0] in words:
                add_hl(pg, __import__('pymupdf').Rect(w[:4])); n += 1
        for ph in OFP_PHRASES:
            for r in pg.search_for(ph):
                add_hl(pg, r); n += 1
    return n

def cfp_ats_check(doc, first_notam_page):
    """CFP와 ATS FPL의 등록부호·출발·목적지·날짜 대조 → 다른 항목 목록"""
    t = '\n'.join(doc[p].get_text() for p in range(first_notam_page))
    diffs = []
    def cmp(label, a, b):
        if a and b and a != b: diffs.append(f'{label}: CFP {a} / ATS {b}')
    reg_c = re.search(r'\bHL\d{4,5}\b', t)
    reg_a = re.search(r'REG/\s*(HL\d{4,5})', t)
    cmp('REG', reg_c and reg_c.group(0), reg_a and reg_a.group(1))
    dc = re.search(r'\bETD\s+([A-Z]{4})\b', t); da = re.search(r'^-([A-Z]{4})\d{4}\s*$', t, re.M)
    cmp('DEP', dc and dc.group(1), da and da.group(1))
    ac = re.search(r'\bETA\s+([A-Z]{4})\b', t); aa = re.search(r'^-([A-Z]{4})\d{4}(?:\s+[A-Z]{4})*\s*$', t, re.M)
    if aa and da and aa.start() == da.start(): aa = None
    cmp('DEST', ac and ac.group(1), aa and aa.group(1))
    dt = re.search(r'\bON\s+(\d{2})/([A-Z]{3})/(\d{2})\b', t); dof = re.search(r'DOF/(\d{6})', t)
    if dt and dof:
        cmp('DOF', f'{dt.group(3)}{MON[dt.group(2)]:02d}{dt.group(1)}', dof.group(1))
    return diffs

# ───────────────────────────── ATS FPL EET/ → FIR 통과 시각 (v2.5)
def eet_fir_wins(doc, win, dep_fir=None, first_notam_page=None):
    """FPL의 EET/(이륙 후 FIR 경계까지 경과시간)로 {FIR: (진입, 이탈)}.
       위경도점·ADIZ는 건너뜀. 출발 FIR = 이륙~첫 FIR 진입, 마지막 FIR = ~도착."""
    last = first_notam_page if first_notam_page else min(15, doc.page_count)
    t = '\n'.join(doc[p].get_text() for p in range(min(last, doc.page_count)))
    m = re.search(r'EET/(.*?)(?=\s(?:SEL|CODE|RALT|RIF|RMK|PER|TALT|DOF|REG|NAV|PBN|STS|ORGN|OPR|SUR|DAT|COM)/|\n-|\))', t, re.S)
    if not m: return {}
    ents = []
    for nm, hh, mm in re.findall(r'\b([A-Z0-9]{2,5})(\d{2})(\d{2})\b', m.group(1)):
        if re.fullmatch(r'[A-Z]{4}', nm) and nm != 'ADIZ':
            ents.append((nm, win[0] + timedelta(hours=int(hh), minutes=int(mm))))
    out = {}
    if dep_fir and ents: out[dep_fir] = (win[0], ents[0][1])
    for i, (f, s) in enumerate(ents):
        e = ents[i + 1][1] if i + 1 < len(ents) else win[1]
        out[f] = (s, max(s, e))
    return out

# ───────────────────────────── 북마크
_SEC = re.compile(r'^\[(DEP|DEST|ALTN|ERA|3% ERA|EDTO|REFILE|FIR)\]\s*([A-Z]{4})', re.M)

def set_toc(doc, extra=()):
    """페이지를 훑어 북마크 생성. extra = [(level, title, page_index)] (지도·분석 페이지)"""
    toc, seen = [], set()
    def add(lv, title, pno):
        if (lv, title) in seen: return
        seen.add((lv, title)); toc.append([lv, title, pno + 1])
    for pno in range(doc.page_count):
        t = doc[pno].get_text()
        if pno == 0 and 'NOTAM PACKAGE' not in t[:200]: add(1, 'OFP / 비행계획', 0)
        if 'COPY OF ATS' in t[:400] or re.search(r'^\(FPL-', t, re.M): add(1, 'ATS 비행계획(FPL)', pno)
        if 'WEATHER BRIEFING' in t[:600]: add(1, '기상 브리핑', pno)
        m = re.search(r'NOTAM PACKAGE (\d)', t)
        for m in re.finditer(r'KOREAN AIR NOTAM PACKAGE (\d)', t):
            add(1, f'NOTAM PACKAGE {m.group(1)}', pno)
        for m in _SEC.finditer(t):
            add(2, f'{m.group(1)} {m.group(2)}', pno)
        if '통합 항로지도' in t[:80]: add(1, '통합 항로지도', pno)
        m = re.search(r'경로 노탐 분석\s+·\s+(.+)', t[:120])
        if m: add(2, '분석 ' + m.group(1).strip(), pno)
    for lv, title, pno in extra:
        if 0 <= pno < doc.page_count: toc.append([lv, title, pno + 1])
    toc.sort(key=lambda x: x[2])
    if toc and toc[0][0] != 1: toc[0][0] = 1
    fixed, last = [], 0                           # 레벨 건너뛰기 방지
    for lv, title, p in toc:
        lv = min(lv, last + 1); fixed.append([lv, title, p]); last = lv
    doc.set_toc(fixed)
    return len(fixed)

# ───────────────────────────── [Rev2] OFP navlog: Shear Rate · MSA 하이라이트 (기장님 2026-12-02)
SR_YEL, SR_RED, MSA_FT = (5, 6), 7, 10000

def mark_navlog(doc, first_notam_page):
    """navlog 줄의 SR 5~6 노랑 / 7 이상 빨강, MSA 10,000ft 이상 노랑. 교체 줄 MSA, 'SR 07' 같은 문구도. 반환 (SR 노랑, SR 빨강, MSA)"""
    import pymupdf
    YEL, REDH = (1, 0.93, 0.3), (1, 0.45, 0.45)
    cnt = [0, 0, 0]
    def hl(pg, r, col, title):
        a = pg.add_highlight_annot(r); a.set_colors(stroke=col); a.set_info(title=title); a.update()
    for pno in range(0, first_notam_page or 0):
        pg = doc[pno]
        rows = {}
        for w in pg.get_text('words'):
            rows.setdefault((round(w[1] / 2), w[5]), []).append(w)
        lines = {}
        for (yk, _b), ws in rows.items():
            lines.setdefault(yk, []).extend(ws)
        for yk, ws in lines.items():
            ws.sort(key=lambda w: w[0])
            toks = [w[4] for w in ws]
            txt = ' '.join(toks)
            if re.match(r'^\d{4} [NS]\d{2} ', txt):                      # navlog 첫 줄
                for i, t in enumerate(toks):
                    m = re.match(r'^(?:-{3}|\d{4})/(\d{3})$', t)
                    if m and int(m.group(1)) * 100 >= MSA_FT:
                        r = pymupdf.Rect(ws[i][:4])            # 'ETO/MSA' 중 '/' 뒤 숫자만 (고정폭 글꼴)
                        cw = r.width / len(t)
                        r.x0 = r.x0 + cw * (t.index('/') + 1)
                        hl(pg, r, YEL, f'MSA {int(m.group(1)) * 100:,}ft'); cnt[2] += 1
                    if re.match(r'^\d{5}[PM]\d{3}$', t) and i + 1 < len(toks) and re.match(r'^\d{2}$', toks[i + 1]):
                        sr = int(toks[i + 1])
                        if sr >= SR_RED:
                            hl(pg, pymupdf.Rect(ws[i + 1][:4]), REDH, f'Shear Rate {sr}'); cnt[1] += 1
                        elif sr in SR_YEL:
                            hl(pg, pymupdf.Rect(ws[i + 1][:4]), YEL, f'Shear Rate {sr}'); cnt[0] += 1
            m = re.match(r'^ALTERNATE - ?\d+ [A-Z]{4} (\d{3}) ', txt.replace(' - ', ' - '))
            if m and int(m.group(1)) * 100 >= MSA_FT:
                i = toks.index(m.group(1), 3)
                hl(pg, pymupdf.Rect(ws[i][:4]), YEL, f'교체 MSA {int(m.group(1)) * 100:,}ft'); cnt[2] += 1
            for k, t in enumerate(toks[:-1]):                         # 'SR 07' 문구
                if t == 'SR' and re.match(r'^\(?\d{2}\)?$', toks[k + 1].strip(')')) and not re.match(r'^\d{4} [NS]\d{2} ', txt):
                    sr = int(toks[k + 1].strip('()'))
                    if sr >= SR_YEL[0]:
                        r = pymupdf.Rect(ws[k][:4]) | pymupdf.Rect(ws[k + 1][:4])
                        hl(pg, r, REDH if sr >= SR_RED else YEL, f'Shear Rate {sr}')
                        cnt[1 if sr >= SR_RED else 0] += 1
    return tuple(cnt)
