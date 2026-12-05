# -*- coding: utf-8 -*-
"""Rev1+Rev2 통합 실행 (한 프로세스 안에서) — 웹앱(Pyodide)과 PC 둘 다 사용.

rev2_run.py 와 같은 순서: Rev1 판정 덤프 → F4 → FA 판정 → 깔끔 표시 주석 → F6 근거 장.
subprocess 없이 notam_annotate.annotate 를 두 번 부른다 (환경변수로 모드 전환).
Rev2 단계가 실패하면(OFP 형식이 달라 연료 정보를 못 읽는 등) Rev1 주석본만 만든다.

사용(PC): python rev2_web.py <패키지.pdf> [출력폴더]
반환: dict(mode='rev2'|'rev1', full=<전체 PDF>, notam=<노탐만 PDF>, map=<항로 지도 HTML 또는 None>, note=<설명>)
"""
import copy, json, os, sys, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

_ENV = ('NOTAM_DUMP', 'NOTAM_FA', 'NOTAM_CLEAN_OUT')


def _clear_env():
    for k in _ENV:
        os.environ.pop(k, None)


def run(pdf, out=None):
    import notam_annotate as NA
    out = out or os.path.dirname(os.path.abspath(pdf))
    os.makedirs(out, exist_ok=True)
    base = os.path.splitext(os.path.basename(pdf))[0]
    brief0 = copy.deepcopy(NA.BRIEF)          # 깔끔 표시 모드가 BRIEF 에 'where' 를 덧붙이므로 매번 원상 복구
    try:
        try:
            return _rev2(NA, pdf, out, base)
        except Exception:
            traceback.print_exc()
            print('※ 연료 판단(Rev2) 단계 실패 → 노탐 주석(Rev1)만 만듭니다.')
            _clear_env()
            NA.BRIEF.clear(); NA.BRIEF.update(copy.deepcopy(brief0))
            dst = NA.annotate(pdf, os.path.join(out, base + '_노탐.pdf'))
            if not dst:
                return None
            full = dst.replace('.pdf', '_전체.pdf')
            mp = dst.replace('.pdf', '_map.html')
            return dict(mode='rev1', full=full if os.path.exists(full) else None, notam=dst,
                        map=mp if os.path.exists(mp) else None,
                        note='연료 판단 근거 장을 만들지 못해 노탐 주석만 만들었습니다 (OFP 형식 확인 필요).')
    finally:
        _clear_env()
        NA.BRIEF.clear(); NA.BRIEF.update(brief0)


def _rev2(NA, pdf, out, base):
    from fuel_plan import read_f0
    from runway_status import read_f2
    import f4_check as F4
    import fa_mark as FA
    import f6_sheet as F6
    F0 = read_f0(pdf)                                  # 연료 정보를 못 읽으면 여기서 실패 → Rev1 로
    f = F0['flight']
    name = f"{f['callsign']}_{f['dep']}-{f['dest']}"
    tmp = os.path.join(out, '_rev2_tmp')
    os.makedirs(tmp, exist_ok=True)
    # 1) Rev1 판정 덤프
    dump = os.path.join(tmp, base + '_rev1eval.json')
    _clear_env(); os.environ['NOTAM_DUMP'] = dump
    if not NA.annotate(pdf, os.path.join(tmp, base + '_ann.pdf')):
        raise RuntimeError('운항창 추출 실패')
    _clear_env()
    # 2) F2·F4·FA
    _, f2 = read_f2(pdf)
    _, rows4 = F4.run(pdf, dump)
    res = FA.merge(F0, f2, rows4, json.load(open(dump, encoding='utf-8')), FA.load_notams(pdf))
    fa_json = os.path.join(tmp, name + '_FA.json')
    json.dump(res, open(fa_json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 3) 깔끔 표시 주석
    os.environ['NOTAM_FA'] = fa_json
    os.environ['NOTAM_CLEAN_OUT'] = os.path.join(out, name + '_표시.json')
    view = NA.annotate(pdf, os.path.join(out, name + '_노탐.pdf'))
    _clear_env()
    # 4) F6 근거 장을 앞에 붙임
    outs, _ = F6.build(pdf, os.path.join(out, name + '_노탐_전체.pdf'), out)
    full = next((p for p in outs if p.endswith('_연료판단_전체.pdf')), None)
    only = next((p for p in outs if p.endswith('_연료판단_노탐만.pdf')), None)
    mp = view.replace('.pdf', '_map.html')
    import pymupdf
    pages = pymupdf.open(only).page_count if only else None
    return dict(mode='rev2', full=full, notam=only, map=mp if os.path.exists(mp) else None, note='', pages=pages)


if __name__ == '__main__':
    r = run(os.path.abspath(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else None)
    print(json.dumps(r, ensure_ascii=False, indent=1))
