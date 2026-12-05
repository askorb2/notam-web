# NOTAM 패키지 분석기 (웹)

KAL OFP 패키지 PDF를 올리면 노탐마다 **① 유효시간 ② 경로 일치 ③ 기종(B787)** 을 판정해
주석을 단 PDF(노탐 페이지만, `콜사인_출발-도착_날짜.pdf`)를 만들어 주는 웹앱.

- **PDF는 기기 밖으로 나가지 않는다.** 분석은 브라우저 안에서 Pyodide(WebAssembly 파이썬) + PyMuPDF로 실행.
- 인터넷은 프로그램 파일(Pyodide·PyMuPDF·공항 DB·폰트)과 지도 타일(Esri)을 받을 때만 쓴다.
- 아이패드 Safari에서 열고 "홈 화면에 추가"하면 앱처럼 쓸 수 있다(PWA).
- 변경 이력: [CHANGELOG.md](CHANGELOG.md)
- 판정 규칙 문서: https://claude.ai/artifact/RW37ACsjYdtTAUcJUPNPbd

## 구조

| 파일 | 역할 |
|---|---|
| `index.html`, `app.js`, `style.css` | 화면: 파일 선택 → 결과(주의/참고/비해당 개수, PDF 저장·공유, 확대 지도) |
| `worker.js` | Web Worker: Pyodide 로드, `py/` 파일 설치, `NA.annotate()` 실행 |
| `sw.js`, `manifest.webmanifest`, `icon*` | 오프라인 캐시, 홈 화면 앱 |
| `py/*.py` | 분석 로직 — **v3.0부터 원본은 `../NOTAM_Rev2`** (Rev1 주석 + Rev2 연료 판단, 실행 진입점 `rev2_web.py`). 요약 라이브러리·변경이력은 `../NOTAM` |
| `py/공항접근`, `py/공항최저치` | 공개 자료(FAA d-TPP·각국 eAIP)로 만든 공항 자료만. Jeppesen 값·FCOM 표는 PC 전용(올리지 말 것) |
| `py/web_shim.py` | 웹 전용: 지도 타일을 동기 XHR로 받도록 staticmap 보정 |
| `py/fonts/NanumGothic-*` | PDF에 넣는 한글 폰트 (SIL OFL, `OFL.txt`) |

## 규칙을 고친 뒤 웹에 반영

```bash
# 1) NOTAM 폴더에서 규칙(파이썬) 수정·확인:  python notam_annotate.py 패키지.pdf
#    NOTAM/변경이력.md 맨 위에 새 버전 항목 추가:  ## v2.3 — 2026-12-01 · 제목
# 2) 웹으로 복사 + 버전 갱신 (CHANGELOG.md, version.json, APP_VERSION/APP_SEMVER)
python scripts/sync_from_rev2.py      # v3.0~ (sync_from_rea.py 는 v2.6 Rev1 전용, 더 쓰지 않음)
# 3) 시험
node scripts/test_node.mjs 패키지.pdf          # Pyodide로 분석만 (지도 제외)
python -m http.server 8765                     # 다른 창에서
node scripts/test_browser.cjs 패키지.pdf       # 실제 브라우저(아이패드 크기)로 끝까지
node scripts/test_version.cjs 출력폴더             # 버전 배지·변경 이력 창·업데이트 알림
# 4) git commit, git push  → GitHub Pages 자동 반영. 이미 열려 있는 앱에는 '새 버전' 알림이 뜬다
```

패키지 PDF는 `.gitignore`로 저장소에 올라가지 않는다. GitHub Pages 주소는 아는 사람이면 누구나 열 수 있지만,
사이트에는 프로그램만 있고 PDF는 각자 기기에서만 처리된다.
