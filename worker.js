// 분석 작업자(Web Worker): 브라우저 안에서 파이썬(Pyodide)으로 노탐 분석을 돌린다.
// PDF는 이 기기 밖으로 나가지 않는다. 네트워크는 프로그램 파일(파이썬·라이브러리·폰트)을 받을 때만 쓴다.
const APP_VERSION = '202612060055';
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/';
const FILES = ["web_shim.py", "notam_annotate.py", "era_analysis.py", "notam_eval.py", "notam_summary.py", "pkg_mark.py", "extract_notams.py", "clean_view.py", "fuel_plan.py", "weather.py", "runway_status.py", "f3_check.py", "f4_check.py", "f5_fuel.py", "fa_mark.py", "f6_sheet.py", "rev2_web.py", "datapath.py", "notam_briefs.json", "gold_briefs.json", "공항접근/KSEA.json", "공항접근/PACD.json", "공항접근/PAFA.json", "공항접근/PANC.json", "공항접근/PMDY.json", "공항접근/RKSI.json", "공항접근/VTBD.json", "공항접근/VTBS.json", "공항최저치/KSEA.json", "공항최저치/PACD.json", "공항최저치/PAFA.json", "공항최저치/PANC.json", "공항최저치/PMDY.json", "공항최저치/RKSI.json", "fonts/NanumGothic-Regular.ttf", "fonts/NanumGothic-Bold.ttf"];

importScripts(PYODIDE + 'pyodide.js');

const say = (type, data = {}) => postMessage({ type, ...data });
let ready = null;

async function init() {
  say('stage', { text: '파이썬 실행기 불러오는 중… (처음 한 번은 1분 정도)' });
  const py = await loadPyodide({
    indexURL: PYODIDE,
    stdout: (t) => say('log', { text: t }),
    stderr: (t) => say('log', { text: t, err: true }),
  });
  say('stage', { text: 'PDF 라이브러리 불러오는 중…' });
  await py.loadPackage(['pymupdf', 'pillow', 'micropip']);
  say('stage', { text: '공항 좌표 DB·지도 라이브러리 불러오는 중…' });
  await py.pyimport('micropip').install(['airportsdata', 'staticmap']);
  say('stage', { text: '분석 규칙 불러오는 중…' });
  py.FS.mkdirTree('/app/fonts'); py.FS.mkdirTree('/app/공항접근'); py.FS.mkdirTree('/app/공항최저치');
  py.FS.mkdirTree('/work');
  for (const f of FILES) {
    const r = await fetch(`py/${f}?v=${APP_VERSION}`);
    if (!r.ok) throw new Error(`${f} 받기 실패 (${r.status})`);
    py.FS.writeFile('/app/' + f, new Uint8Array(await r.arrayBuffer()));
  }
  py.runPython(`
import sys, os
sys.path.insert(0, '/app'); os.chdir('/work')
import web_shim; web_shim.install()       # 지도 타일을 브라우저 방식으로 받기
import notam_annotate as NA
import rev2_web as RW                     # Rev1 주석 + Rev2 연료 판단 통합 실행
`);
  return py;
}

async function run(name, bytes, pack) {
  const py = await ready;
  // 자료팩(R2-20): 기기에 저장된 비공개 자료를 이번 분석에만 /app/비공개 에 풀어 둔다 (서버로 보내지 않음)
  py.globals.set('PACK_JSON', pack || '');
  py.runPython(`
import json, os, shutil
shutil.rmtree('/app/비공개', ignore_errors=True)
if PACK_JSON:
    _pk = json.loads(PACK_JSON)
    os.makedirs('/app/비공개', exist_ok=True)
    json.dump(_pk['f5'], open('/app/비공개/f5_자료.json', 'w', encoding='utf-8'), ensure_ascii=False)
    for _sub in ('공항최저치', '공항접근'):
        os.makedirs('/app/비공개/' + _sub, exist_ok=True)
        for _icao, _d in _pk.get(_sub, {}).items():
            json.dump(_d, open(f'/app/비공개/{_sub}/{_icao}.json', 'w', encoding='utf-8'), ensure_ascii=False)
    print('자료팩 적용:', _pk.get('made'), '· 최저치', ' '.join(_pk.get('공항최저치', {})), '· 접근', ' '.join(_pk.get('공항접근', {})))
`);
  for (const f of py.FS.readdir('/work')) if (f !== '.' && f !== '..' && !py.FS.isDir(py.FS.stat('/work/' + f).mode)) py.FS.unlink('/work/' + f);
  py.runPython(`import shutil; shutil.rmtree('/work/out', ignore_errors=True)`);
  py.FS.writeFile('/work/input.pdf', new Uint8Array(bytes));
  say('stage', { text: '분석 중… (노탐 판정 → 연료 판단 근거, 지도 타일 받는 동안 1분 정도)' });
  const t0 = performance.now();
  const r = py.runPython(`import json; json.dumps(RW.run('/work/input.pdf', '/work/out'))`);
  const res = JSON.parse(r);
  if (!res || !res.notam) throw new Error('운항 정보(ETD/ETA, DOF)를 찾지 못했습니다. KAL OFP 패키지 PDF가 맞는지 확인해 주세요.');
  const read = (p) => (p && py.FS.analyzePath(p).exists ? py.FS.readFile(p).buffer : null);
  const outName = res.notam.split('/').pop();
  say('done', { name: outName, bytes: read(res.notam), full: read(res.full), map: read(res.map), mode: res.mode, note: res.note, pages: res.pages,
                sec: ((performance.now() - t0) / 1000).toFixed(1) });
}

onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === 'init') { ready = ready || init(); await ready; say('ready'); }
    if (m.type === 'run') { await run(m.name, m.bytes, m.pack); }
  } catch (err) {
    say('error', { text: String(err && err.message || err) });
  }
};
