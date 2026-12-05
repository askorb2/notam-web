// 웹 작업자와 같은 순서로 Node에서 Pyodide 분석을 돌려보는 시험용 스크립트
//   사용: node scripts/test_node.mjs 패키지.pdf   (Pyodide 0.29.5 필요: npm i pyodide@0.29.5)
import { loadPyodide } from 'pyodide';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname.replace(/^\/(\w:)/, '$1')));
const src = process.argv[2];
const FILES = JSON.parse(fs.readFileSync(path.join(ROOT, 'worker.js'), 'utf8').match(/const FILES = (\[[^\]]*\]);/)[1]);   // 웹과 같은 목록
const t0 = Date.now();
const py = await loadPyodide({ stdout: (t) => console.log(t), stderr: (t) => console.error(t) });
await py.loadPackage(['pymupdf', 'pillow', 'micropip']);
await py.pyimport('micropip').install(['airportsdata', 'staticmap']);
py.FS.mkdirTree('/app/fonts'); py.FS.mkdirTree('/app/공항접근'); py.FS.mkdirTree('/app/공항최저치'); py.FS.mkdirTree('/work');
for (const f of FILES) py.FS.writeFile('/app/' + f, fs.readFileSync(path.join(ROOT, 'py', f)));
// Node에서는 sys.platform도 emscripten → 웹과 같은 경로로 동작
py.runPython(`import sys, os; sys.path.insert(0, '/app'); os.chdir('/work'); import web_shim; web_shim.install(); import notam_annotate as NA, rev2_web as RW`);
console.log('준비', (Date.now() - t0) / 1000, 's');
py.FS.writeFile('/work/input.pdf', fs.readFileSync(src));
const t1 = Date.now();
const res = JSON.parse(py.runPython(`import json; json.dumps(RW.run('/work/input.pdf', '/work/out'))`));
console.log('분석', (Date.now() - t1) / 1000, 's', res.mode, res.note);
for (const k of ['notam', 'full']) {
  if (!res[k]) continue;
  const out = path.join(process.argv[3] || path.dirname(src), 'web_' + res[k].split('/').pop());
  fs.writeFileSync(out, py.FS.readFile(res[k]));
  console.log('출력', out);
}
