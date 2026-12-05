# -*- coding: utf-8 -*-
"""공항 자료 파일 위치 찾기 (R2-20).
비공개/<종류>/<ICAO>.json (자료팩·PC 전용) 이 있으면 먼저, 없으면 <종류>/<ICAO>.json (공개 자료)."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def data_file(sub, icao):
    for p in (os.path.join(HERE, '비공개', sub, icao + '.json'), os.path.join(HERE, sub, icao + '.json')):
        if os.path.exists(p):
            return p
    return None


# 공개 자료(FAA d-TPP·각국 eAIP)로만 만든 파일 → 웹앱에 올려도 됨. 나머지(Jeppesen·FD Pro 수동 입력)는 자료팩으로만.
PUBLIC = {'공항접근': ['KSEA', 'PACD', 'PAFA', 'PANC', 'PMDY', 'RKSI', 'VTBD', 'VTBS'],
          '공항최저치': ['KSEA', 'PACD', 'PAFA', 'PANC', 'PMDY', 'RKSI']}
