// 분석 작업자(Web Worker): 브라우저 안에서 파이썬(Pyodide)으로 노탐 분석을 돌린다.
// PDF는 이 기기 밖으로 나가지 않는다. 네트워크는 프로그램 파일(파이썬·라이브러리·폰트)을 받을 때만 쓴다.
const APP_VERSION = '202611292356';
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/';
const FILES = ['web_shim.py', 'notam_annotate.py', 'era_analysis.py', 'notam_eval.py', 'notam_summary.py', 'notam_briefs.json', 'gold_briefs.json', 'pkg_mark.py',
               'fonts/NanumGothic-Regular.ttf', 'fonts/NanumGothic-Bold.ttf'];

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
  py.FS.mkdirTree('/app/fonts');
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
`);
  return py;
}

async function run(name, bytes) {
  const py = await ready;
  for (const f of py.FS.readdir('/work')) if (f !== '.' && f !== '..' && !py.FS.isDir(py.FS.stat('/work/' + f).mode)) py.FS.unlink('/work/' + f);
  py.FS.writeFile('/work/input.pdf', new Uint8Array(bytes));
  say('stage', { text: '분석 중… (지도 타일 받는 동안 30초 정도)' });
  const t0 = performance.now();
  const dst = py.runPython(`NA.annotate('/work/input.pdf')`);
  if (!dst) throw new Error('운항 정보(ETD/ETA, DOF)를 찾지 못했습니다. KAL OFP 패키지 PDF가 맞는지 확인해 주세요.');
  const out = py.FS.readFile(dst);
  const outName = dst.split('/').pop();
  const fullPath = dst.replace(/\.pdf$/, '_전체.pdf');
  const full = py.FS.analyzePath(fullPath).exists ? py.FS.readFile(fullPath).buffer : null;
  const mapPath = dst.replace(/\.pdf$/, '_map.html');
  const map = py.FS.analyzePath(mapPath).exists ? py.FS.readFile(mapPath).buffer : null;
  say('done', { name: outName.startsWith('input_') ? name.replace(/\.pdf$/i, '') + '_annotated.pdf' : outName,
                bytes: out.buffer, full, map, sec: ((performance.now() - t0) / 1000).toFixed(1) });
}

onmessage = async (e) => {
  const m = e.data;
  try {
    if (m.type === 'init') { ready = ready || init(); await ready; say('ready'); }
    if (m.type === 'run') { await run(m.name, m.bytes); }
  } catch (err) {
    say('error', { text: String(err && err.message || err) });
  }
};
