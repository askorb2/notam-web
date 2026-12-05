# -*- coding: utf-8 -*-
"""[v3.0~] Rev1+Rev2 통합본을 웹앱으로 복사하고 버전을 갱신.

분석 로직 원본 = NOTAM_Rev2 (Rev1 주석기 + Rev2 연료 판단). 요약 라이브러리·변경 이력은 NOTAM(Rev1) 폴더 것을 씀.
공개 저장소이므로 아래 자료는 절대 복사하지 않는다:
  - NOTAM_Rev2/비공개/ (FCOM 홀딩표·회사 GA 연료, 자료팩) — 기장님 기기에 '자료팩 넣기'로만 들어감 (R2-20)
  - Jeppesen(FD Pro 스크린샷)에서 옮긴 최저치·접근 목록 (수동_*.json, CYVR·RJCC·VTBD·VTBS 최저치, CYVR·RJCC 접근)
  - 공항접근/원본 (AIP 원문 파일)
웹에 올리는 공항 자료는 FAA d-TPP·각국 eAIP 등 공식 공개 자료에서 만든 것만 (PUBLIC_* 목록).

사용: 1) NOTAM/변경이력.md 맨 위에 새 버전 항목  2) python scripts/sync_from_rev2.py  3) git commit/push
"""
import os, shutil, re, json, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
REV1 = os.path.join(ROOT, 'NOTAM')
REV2 = os.path.join(ROOT, 'NOTAM_Rev2')
PY = os.path.join(HERE, 'py')

CODE = ['notam_annotate.py', 'era_analysis.py', 'notam_eval.py', 'notam_summary.py', 'pkg_mark.py', 'extract_notams.py',
        'clean_view.py', 'fuel_plan.py', 'weather.py', 'runway_status.py', 'f3_check.py', 'f4_check.py', 'f5_fuel.py',
        'fa_mark.py', 'f6_sheet.py', 'rev2_web.py', 'datapath.py']
import sys; sys.path.insert(0, REV2)
from datapath import PUBLIC                                                           # 공개 자료 목록은 Rev2 쪽에서 관리
PUBLIC_APPROACH, PUBLIC_MINIMA = PUBLIC['공항접근'], PUBLIC['공항최저치']
FORBIDDEN = ('6820', '13430', '15100')                                      # FCOM 표가 코드에 다시 들어오면 중단

for f in CODE:
    s = open(os.path.join(REV2, f), encoding='utf-8').read()
    if any(x in s for x in FORBIDDEN):
        raise SystemExit(f'중단: {f} 에 PC 전용 자료(FCOM 표)가 들어 있음')
    shutil.copy2(os.path.join(REV2, f), os.path.join(PY, f))
print('코드 복사:', len(CODE), '개')
shutil.copy2(os.path.join(REV1, 'notam_briefs.json'), os.path.join(PY, 'notam_briefs.json'))
shutil.copy2(os.path.join(REV2, '정답예시.json'), os.path.join(PY, 'gold_briefs.json'))

for sub, keep in (('공항접근', PUBLIC_APPROACH), ('공항최저치', PUBLIC_MINIMA)):
    d = os.path.join(PY, sub)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    for icao in keep:
        src = os.path.join(REV2, sub, icao + '.json')
        s = open(src, encoding='utf-8').read()
        if 'FD Pro' in s and sub == '공항최저치':
            raise SystemExit(f'중단: {sub}/{icao} 에 Jeppesen(FD Pro) 값이 있음')
        shutil.copy2(src, os.path.join(d, icao + '.json'))
    print(f'{sub}: {", ".join(keep)}')

# worker.js 가 받을 파일 목록
files = (['web_shim.py'] + CODE + ['notam_briefs.json', 'gold_briefs.json']
         + [f'공항접근/{i}.json' for i in PUBLIC_APPROACH] + [f'공항최저치/{i}.json' for i in PUBLIC_MINIMA]
         + ['fonts/NanumGothic-Regular.ttf', 'fonts/NanumGothic-Bold.ttf'])

# 변경 이력 → CHANGELOG.md, 맨 위 버전을 앱 버전으로
log = open(os.path.join(REV1, '변경이력.md'), encoding='utf-8').read()
open(os.path.join(HERE, 'CHANGELOG.md'), 'w', encoding='utf-8').write(log)
m = re.search(r'^## v(\d+(?:\.\d+)*) — (\d{4}-\d{2}-\d{2})(?: · (.*))?$', log, re.M)
version, date, title = (m.group(1), m.group(2), (m.group(3) or '').strip()) if m else ('0', '', '')

build = time.strftime('%Y%m%d%H%M')
for name in ('worker.js', 'sw.js', 'app.js'):
    p = os.path.join(HERE, name)
    s = open(p, encoding='utf-8').read()
    s = re.sub(r"APP_VERSION = '[^']*'", f"APP_VERSION = '{build}'", s)
    s = re.sub(r"APP_SEMVER = '[^']*'", f"APP_SEMVER = '{version}'", s)
    if name == 'worker.js':
        s = re.sub(r"const FILES = \[[^\]]*\];", 'const FILES = ' + json.dumps(files, ensure_ascii=False) + ';', s, flags=re.S)
    open(p, 'w', encoding='utf-8').write(s)
json.dump(dict(version=version, date=date, title=title, build=build),
          open(os.path.join(HERE, 'version.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f'버전: v{version} ({date}) 빌드 {build}')
