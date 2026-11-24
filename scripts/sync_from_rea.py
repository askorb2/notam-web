# -*- coding: utf-8 -*-
"""REA 폴더(분석 로직 원본)의 파이썬 파일을 웹앱 py/ 폴더로 복사.
규칙을 바꾼 뒤 웹에도 반영하려면:  python scripts/sync_from_rea.py  →  git commit/push"""
import os, shutil, re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REA = os.path.join(os.path.dirname(HERE), 'REA')
FILES = ['notam_annotate.py', 'era_analysis.py', 'notam_eval.py', 'notam_summary.py', 'notam_briefs.json']

for f in FILES:
    shutil.copy2(os.path.join(REA, f), os.path.join(HERE, 'py', f))
    print('복사:', f)

# 캐시 무효화용 버전 갱신 (worker.js의 APP_VERSION)
import time
v = time.strftime('%Y%m%d%H%M')
for name in ('worker.js', 'sw.js'):
    p = os.path.join(HERE, name)
    s = open(p, encoding='utf-8').read()
    s = re.sub(r"APP_VERSION = '[^']*'", f"APP_VERSION = '{v}'", s)
    open(p, 'w', encoding='utf-8').write(s)
print('버전:', v)
