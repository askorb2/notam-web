"""[Rev2] F5단계 — 목적지 여유 연료를 GA 횟수·홀딩 분으로 환산 (근거만, 권장량 없음 R2-3).

사용: python f5_fuel.py <패키지.pdf> [출력폴더]  → <콜사인>_<출발>-<도착>_F5.json / .md

근거
- 목적지 여유 연료 = FOD − ALTN − FINAL RES (R2-8)
- 30분 홀딩 연료: FCOM Performance Dispatch Holding Planning (Flaps Up, 1,500ft, 레이스트랙 5% 포함)을 LDW로 보간
    787-9  = FCOM PD.11.7 (787-9/GENX-1B74-75) / 787-10 = FCOM PD.21.7 (787-10/GENX-1B74-75)
  회사 자료(운항기술부 성능기술팀 '기종 별 Go Around Fuel_230516')의 기준(LDW, 1,500ft MSL, ISA)과 같은 조건
- GA 1회: 회사 자료 787-9 2,500lb (LDW 405,000). 787-10 회사 값 없음 → 787-9 값을 참고로 씀(표시)
- Boeing 자료 값은 PC 전용(웹앱·공개 문서 금지)
"""
import json, os, sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fuel_plan import read_f0   # noqa: E402

# 홀딩 유량표(FCOM)·회사 GA 표는 PC 전용 파일 비공개/f5_자료.json 에서 읽는다 (공개 저장소·웹앱에 넣지 않음).
# 파일이 없으면(웹) 목적지 여유 연료만 계산하고 복행·홀딩 환산은 비운다.
_P = os.path.join(HERE, '비공개', 'f5_자료.json')
HOLD_1500, GA, COMPANY_HOLD = {}, {}, {}


def load_tables():
    """실행할 때마다 읽음 (웹: 자료팩을 넣거나 빼면 바로 반영)."""
    HOLD_1500.clear(); GA.clear(); COMPANY_HOLD.clear()
    if os.path.exists(_P):
        D = json.load(open(_P, encoding='utf-8'))
        HOLD_1500.update({k: ({int(w): f for w, f in v[0].items()}, v[1]) for k, v in D['HOLD_1500'].items()})
        GA.update({k: tuple(v) for k, v in D['GA'].items()})
        COMPANY_HOLD.update(D.get('COMPANY_HOLD', {}))


def interp(tab, w):
    ks = sorted(tab)
    w = max(ks[0], min(ks[-1], w))
    for a, b in zip(ks, ks[1:]):
        if a <= w <= b:
            return tab[a] + (tab[b] - tab[a]) * (w - a) / (b - a)
    return tab[ks[-1]]


def run(pdf):
    load_tables()
    F0 = read_f0(pdf)
    t = F0['aircraft']['type']
    fu, w, ev = F0['fuel'], F0['weights'], F0['evidence']
    margin = F0['dest_margin_lbs']
    ldw = w.get('LDW')
    combos = []
    if HOLD_1500 and ldw:
        tab, tsrc = HOLD_1500.get(t, HOLD_1500['787-9'])
        ff = interp(tab, ldw / 1000)
        hold30 = round(ff / 2 / 100) * 100
        ga, gsrc = GA.get(t, GA['787-9'])
    else:
        ff = hold30 = ga = None
        tsrc = gsrc = '홀딩·복행 환산 자료 없음 — 자료팩을 넣으면 표시 (웹 버전은 여유 연료만)'
    for n in (range(0, 5) if ff else ()):
        rest = margin - n * ga
        if rest < 0:
            break
        combos.append({'ga': n, 'hold_min': int(rest / (ff / 60)), 'rest_lbs': rest})
    d = F0['dispatch']
    R = {'flight': F0['flight'], 'type': t, 'ldw': ldw, 'margin': margin,
         'parts': {'FOD': fu['FOD']['lbs'], 'ALTN': fu['ALTN']['lbs'], 'FINAL RES': fu['FINAL RES']['lbs']},
         'hold_ff': round(ff) if ff else None, 'hold30': hold30, 'hold_src': tsrc, 'ga': ga, 'ga_src': gsrc,
         'company_hold30': COMPANY_HOLD.get(t), 'combos': combos,
         'disc': fu.get('DISC', {}).get('lbs'), 'tank': fu.get('TANKERING', {}).get('lbs'),
         'ccf': d.get('ccf'), 'disc_reason': d.get('disc_reason'), 'stat': d.get('stat'),
         'cont': fu.get('CONT'), 'where': {k: ev.get(k) for k in ('fuel.FOD', 'fuel.ALTN', 'fuel.FINAL RES', 'weight.LDW', 'dispatch.stat')}}
    return F0, R


def to_md(F0, R):
    f = R['flight']
    p = R['parts']
    pg = lambda k: f"p.{R['where'][k]['page']}" if R['where'].get(k) else ''
    L = [f"# [Rev2] F5 연료 여유 환산 — {f['callsign']} {f['dep']}→{f['dest']} ({R['type']})", '',
         f"> 원본 `{F0['file']}` · 생성 {datetime.now():%Y-%m-%d %H:%M} · 근거만 표시, 권장량 없음(R2-3) · Boeing 자료 값은 PC 전용", '',
         '## 1. 목적지 여유 연료', '',
         '| 항목 | lbs | 근거 위치 |', '|---|---:|---|',
         f"| FOD | {p['FOD']:,} | OFP {pg('fuel.FOD')} |",
         f"| − ALTN | {p['ALTN']:,} | OFP {pg('fuel.ALTN')} |",
         f"| − FINAL RES | {p['FINAL RES']:,} | OFP {pg('fuel.FINAL RES')} |",
         f"| **= 목적지 여유 연료** | **{R['margin']:,}** | R2-8 |", '',
         '## 2. 환산 기준', '',
         *([f"- 30분 홀딩: **{R['hold30']:,}lb** (유량 {R['hold_ff']:,}lb/hr, LDW {R['ldw']:,}lb 보간) — {R['hold_src']}"
            + (f" · 회사 표 {R['company_hold30']:,}lb(LDW 405,000)" if R['company_hold30'] else ' · 회사 표에 이 기종 없음'),
            f"- GA 1회: **{R['ga']:,}lb** — {R['ga_src']}"] if R['hold30'] else [f"- {R['hold_src']}"]),
         '- 기준 조건: 1,500ft · ISA · Flaps Up · 레이스트랙 5% (회사 표와 같은 조건)', '',
         '## 3. 여유 연료로 할 수 있는 것', '', '| GA 횟수 | 남는 연료로 홀딩 | 남는 연료 |', '|---:|---:|---:|']
    for c in R['combos']:
        L.append(f"| {c['ga']}회 | 약 {c['hold_min']}분 | {c['rest_lbs']:,}lb |")
    s = R['stat'] or {}
    L += ['', '## 4. 나란히 볼 것', '', '| 항목 | 값 | 근거 위치 |', '|---|---|---|',
          f"| CONT | {R['cont']['pct']} PCT {R['cont']['lbs']:,}lb | OFP p.2 |" if R['cont'] else '',
          f"| DISC | {R['disc']:,}lb (사유: {R['disc_reason'] or '—'}) | OFP p.2 · DISPATCH RELEASE |",
          f"| └ CCF (DISC에 포함) | {R['ccf'] or 0:,}lb | DISPATCH RELEASE |",
          f"| TANKERING | {R['tank'] or 0:,}lb | OFP p.2 |",
          f"| 노선 연료 통계 (실제−계획) | 평균 {s.get('mean', 0):+,} / 90% {s.get('p90', 0):+,} / 99% {s.get('p99', 0):+,} lb | DISPATCH RELEASE {pg('dispatch.stat')} |",
          '', '> 결론 칸은 비워 둠 — 기장이 "추가 ○○lb"(500/1,000 단위)를 판단 (결정 27·29).']
    return '\n'.join(x for x in L if x is not None) + '\n'


def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else HERE
    F0, R = run(src)
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}_F5"
    json.dump(R, open(os.path.join(out, name + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(os.path.join(out, name + '.md'), 'w', encoding='utf-8').write(to_md(F0, R))
    print(os.path.join(out, name + '.md'))


if __name__ == '__main__':
    main()
