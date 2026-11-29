// 웹 작업자와 같은 순서로 Node에서 Pyodide 분석을 돌려보는 시험용 스크립트
//   사용: node scripts/test_node.mjs 패키지.pdf   (Pyodide 0.29.5 필요: npm i pyodide@0.29.5)
import { loadPyodide } from 'pyodide';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname.replace(/^\/(\w:)/, '$1')));
const src = process.argv[2];
const FILES = ['notam_annotate.py', 'era_analysis.py', 'notam_eval.py', 'notam_summary.py', 'notam_briefs.json', 'gold_briefs.json', 'pkg_mark.py',
               'fonts/NanumGothic-Regular.ttf', 'fonts/NanumGothic-Bold.ttf'];
const t0 = Date.now();
const py = await loadPyodide({ stdout: (t) => console.log(t), stderr: (t) => console.error(t) });
await py.loadPackage(['pymupdf', 'pillow', 'micropip']);
await py.pyimport('micropip').install(['airportsdata']);
py.FS.mkdirTree('/app/fonts'); py.FS.mkdirTree('/work');
for (const f of FILES) py.FS.writeFile('/app/' + f, fs.readFileSync(path.join(ROOT, 'py', f)));
// Node에서는 sys.platform도 emscripten → 웹과 같은 경로로 동작
py.runPython(`import sys, os; sys.path.insert(0, '/app'); os.chdir('/work'); import notam_annotate as NA`);
console.log('준비', (Date.now() - t0) / 1000, 's');
py.FS.writeFile('/work/input.pdf', fs.readFileSync(src));
const t1 = Date.now();
const dst = py.runPython(`NA.annotate('/work/input.pdf')`);
console.log('분석', (Date.now() - t1) / 1000, 's');
const out = path.join(path.dirname(src), 'web_' + dst.split('/').pop());
fs.writeFileSync(out, py.FS.readFile(dst));
console.log('출력', out);
