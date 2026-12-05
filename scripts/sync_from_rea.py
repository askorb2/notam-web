# -*- coding: utf-8 -*-
"""NOTAM 폴더(Rev1 분석 로직 원본, 옛 이름 REA)의 파이썬 파일과 변경 이력을 웹앱으로 복사하고 버전을 갱신.
규칙을 바꾼 뒤 웹에도 반영하려면:
  1) NOTAM/변경이력.md 맨 위에 새 버전 항목 추가  (## vX.Y — YYYY-MM-DD · 제목)
  2) python scripts/sync_from_rea.py  →  git commit/push"""
import os, shutil, re, json, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REA = os.path.join(os.path.dirname(HERE), 'NOTAM')   # 2026-11-30 REA → NOTAM 폴더 이름 변경 (Rev1 원본)
FILES = ['notam_annotate.py', 'era_analysis.py', 'notam_eval.py', 'notam_summary.py', 'notam_briefs.json', 'pkg_mark.py']

for f in FILES:
    shutil.copy2(os.path.join(REA, f), os.path.join(HERE, 'py', f))
    print('복사:', f)
shutil.copy2(os.path.join(REA, '정답예시.json'), os.path.join(HERE, 'py', 'gold_briefs.json'))   # 기장 확정 브리핑
print('복사: 정답예시.json → gold_briefs.json')

# 변경 이력 → CHANGELOG.md, 맨 위 버전을 앱 버전으로
log = open(os.path.join(REA, '변경이력.md'), encoding='utf-8').read()
open(os.path.join(HERE, 'CHANGELOG.md'), 'w', encoding='utf-8').write(log)
m = re.search(r'^## v(\d+(?:\.\d+)*) — (\d{4}-\d{2}-\d{2})(?: · (.*))?$', log, re.M)
version, date, title = (m.group(1), m.group(2), (m.group(3) or '').strip()) if m else ('0', '', '')

# 빌드 번호(캐시 무효화) — worker.js·sw.js·app.js의 APP_VERSION, version.json
build = time.strftime('%Y%m%d%H%M')
for name in ('worker.js', 'sw.js', 'app.js'):
    p = os.path.join(HERE, name)
    s = open(p, encoding='utf-8').read()
    s = re.sub(r"APP_VERSION = '[^']*'", f"APP_VERSION = '{build}'", s)
    s = re.sub(r"APP_SEMVER = '[^']*'", f"APP_SEMVER = '{version}'", s)
    open(p, 'w', encoding='utf-8').write(s)
json.dump(dict(version=version, date=date, title=title, build=build),
          open(os.path.join(HERE, 'version.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f'버전: v{version} ({date}) 빌드 {build}')
