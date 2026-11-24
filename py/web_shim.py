# -*- coding: utf-8 -*-
"""웹(Pyodide) 전용 보정: staticmap이 타일을 스레드로 받는 부분을 브라우저 방식으로 바꾼다.
- 스레드 없음 → 순서대로 실행하는 가짜 실행기
- requests 없음 → Web Worker의 동기 XHR로 타일 이미지 받기 (타일 서버는 CORS 허용)
PC 버전에는 필요 없다(동기화 대상 아님)."""
import staticmap.staticmap as _sm

class _Done:
    def __init__(self, fn, *a, **k):
        try: self._r, self._e = fn(*a, **k), None
        except Exception as e: self._r, self._e = None, e
    def result(self):
        if self._e: raise self._e
        return self._r

class SerialExecutor:
    def __init__(self, *a, **k): pass
    def submit(self, fn, *a, **k): return _Done(fn, *a, **k)

_cache = {}

def _xhr_get(self, url, **kwargs):
    if url in _cache: return 200, _cache[url]
    import js
    x = js.XMLHttpRequest.new()
    x.open('GET', url, False)            # 동기 요청: Web Worker 안에서만 허용
    x.responseType = 'arraybuffer'
    x.send()
    if x.status != 200: return x.status, None
    data = bytes(js.Uint8Array.new(x.response).to_py())
    _cache[url] = data
    return 200, data

def install():
    try:
        import js
        if not hasattr(js, 'XMLHttpRequest'):
            return False                 # Node 시험 환경 등: 지도 생략
    except ImportError:
        return False
    _sm.ThreadPoolExecutor = SerialExecutor
    _sm.StaticMap.get = _xhr_get
    return True
