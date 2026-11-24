# -*- coding: utf-8 -*-
"""자동 요약(규칙 기반): 요약 라이브러리(notam_briefs.json)에 없는 노탐용.
E)항 첫 문장을 항공 약어 사전으로 한국어 키워드로 바꿔 한 줄로 만든다.
정식 요약은 라이브러리에 사람이(또는 Claude가) 써 넣으면 그쪽이 우선한다."""
import re

# 긴 표현부터 바꾼다 (단어 경계 기준)
TERMS = [
    ('RWY-ENTRANCE-LGT', '활주로 진입등'), ('TKOF-HOLD-LGT', '이륙대기등'), ('WILL TAKE PLACE', '실시'),
    ('TEMPO RESTRICTED AREA', '임시 제한구역'), ('TEMPO PROHIBITED AREA', '임시 금지구역'),
    ('TEMPO RESERVED AIRSPACE', '임시 예약공역'), ('RESTRICTED AREA', '제한구역'), ('DANGER AREA', '위험구역'),
    ('PROHIBITED AREA', '금지구역'), ('WARNING AREA', '경고구역'), ('UNMANNED ACFT', '무인기'),
    ('UNMANNED AIRCRAFT', '무인기'), ('FLOW CTL', '흐름 통제'), ('CONDITIONAL ROUTE', '조건부 항로'),
    ('NOT AVBL', '사용 불가'), ('NOT AVAILABLE', '사용 불가'), ('UNSERVICEABLE', '사용 불가'),
    ('U/S', '사용 불가'), ('CLSD', '폐쇄'), ('CLOSED', '폐쇄'), ('AVBL', '사용 가능'),
    ('DUE TO', '— 사유:'), ('WIP', '공사'), ('CONST', '공사'), ('MAINT', '정비'), ('FLTCK', '비행점검'),
    ('TROUBLE', '장애'), ('REPLACEMENT', '교체'), ('FRNG', '사격'), ('MIL', '군'), ('EXER', '훈련'),
    ('ACFT STAND', '주기장'), ('STAND', '주기장'), ('APRON', '계류장'), ('RWY', '활주로'), ('TWY', '유도로'),
    ('ACT', '활성'), ('ACTIVATED', '활성'), ('BTN', '사이'), ('BLW', '이하'), ('ABV', '이상'),
    ('EXC', '제외'), ('ACFT', '항공기'), ('FLT', '비행'), ('DEP', '출발'), ('ARR', '도착'),
    ('LDG', '착륙'), ('TKOF', '이륙'), ('APCH', '접근'), ('PROC', '절차'), ('CHG', '변경'),
    ('AMDT', '개정'), ('OBST', '장애물'), ('BIRD', '조류'), ('LGT', '등화'), ('RCLL', '활주로 중심선등'),
    ('PAPI', 'PAPI'), ('FREQ', '주파수'), ('INTERFERENCE', '간섭'), ('GPS', 'GPS'), ('GNSS', 'GNSS'),
    ('AS FLW', '다음과 같이'), ('AS FOLLOWS', '다음과 같이'), ('WI', '내'), ('VCY', '부근'),
    ('SIMILAR CALLSIGN', '유사 호출부호'), ('CAUTION', '주의'),
]
_PAT = [(re.compile(r'(?<![A-Z0-9/])' + re.escape(a) + r'(?![A-Z0-9/])'), b) for a, b in TERMS]

def e_text(text):
    t = re.sub(r'\s+', ' ', text)
    m = re.search(r'\bE\) ?(.*?)(?= [FG]\)| COMMENT\)|$)', t)
    if m: return m.group(1).strip()
    # 회사 공지(COAD) 등 E)가 없는 형식: 번호 줄 다음 본문
    m = re.search(r'[A-Z]{4} [A-Z]+\d+/\d{2} (.*)', t)
    return (m.group(1) if m else t).strip()

def auto_summary(nid, text, limit=90):
    """→ (요약 한 줄, 상세)"""
    e = e_text(text)
    e = re.sub(r'^(TRIGGER NOTAM ?-? ?)', '', e).strip(' -/')
    e = re.sub(r'^/+ *|^-- BY.*', '', e)
    e = re.sub(r' ?-- ?BY ?[A-Z]*-*$', '', e)
    first = re.split(r'(?<=[A-Z0-9)]{2})\. |\. -| RMK ?:', e)[0]
    k = first
    for p, b in _PAT: k = p.sub(b, k)
    k = re.sub(r'\s+', ' ', k).strip()
    if len(k) > limit: k = k[:limit].rsplit(' ', 1)[0] + '…'
    loc = nid.split()[0]
    summ = f'[자동] {loc} {k}'
    detail = '(자동 요약 — 라이브러리 미등록 노탐. 원문 확인 필요)\n원문: ' + e[:400]
    return summ, detail
