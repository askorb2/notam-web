// 화면 쪽: 파일 받기 → 작업자(worker.js)에 넘기기 → 결과 PDF 내려주기
const $ = (id) => document.getElementById(id);
const worker = new Worker('worker.js');
let readyFlag = false, busy = false, pending = null, lastUrl = null, mapUrl = null, logLines = [];

function stage(text, spinning = true) {
  $('stage').textContent = text;
  $('spin').style.visibility = spinning ? 'visible' : 'hidden';
}
function log(text) {
  logLines.push(text);
  $('log').textContent = logLines.join('\n');
}

worker.onmessage = (e) => {
  const m = e.data;
  if (m.type === 'stage') stage(m.text);
  else if (m.type === 'log') log(m.text);
  else if (m.type === 'ready') {
    readyFlag = true;
    stage('준비 완료 — 패키지 PDF를 선택하세요', false);
    if (pending) { const p = pending; pending = null; start(p); }
  } else if (m.type === 'done') showResult(m);
  else if (m.type === 'error') {
    busy = false; stage('오류: ' + m.text, false); log('오류: ' + m.text);
    $('status').classList.add('bad');
  }
};
worker.postMessage({ type: 'init' });

async function start(file) {
  if (!/\.pdf$/i.test(file.name) && file.type !== 'application/pdf') { stage('PDF 파일만 넣을 수 있습니다', false); return; }
  if (!readyFlag) { pending = file; stage('준비가 끝나면 바로 분석합니다…'); return; }
  if (busy) return;
  busy = true; $('result').hidden = true; $('status').classList.remove('bad');
  logLines = []; log(`입력: ${file.name} (${(file.size / 1e6).toFixed(1)} MB)`);
  stage('분석 중…');
  const bytes = await file.arrayBuffer();
  worker.postMessage({ type: 'run', name: file.name, bytes }, [bytes]);
}

function showResult(m) {
  busy = false;
  const blob = new Blob([m.bytes], { type: 'application/pdf' });
  if (lastUrl) URL.revokeObjectURL(lastUrl);
  lastUrl = URL.createObjectURL(blob);
  const ev = logLines.join('\n').match(/주의 (\d+) · 참고 (\d+) · 비해당 (\d+)/);
  $('nwarn').textContent = ev ? ev[1] : '-';
  $('ninfo').textContent = ev ? ev[2] : '-';
  $('nnone').textContent = ev ? ev[3] : '-';
  const pages = (logLines.join('\n').match(/총 (\d+)쪽/) || [])[1];
  $('rname').textContent = m.name;
  $('rmeta').textContent = `${pages ? pages + '쪽 · ' : ''}${(blob.size / 1e6).toFixed(1)} MB · 분석 ${m.sec}초`;
  $('download').href = lastUrl; $('download').download = m.name;
  $('open').href = lastUrl;
  if (mapUrl) URL.revokeObjectURL(mapUrl);
  mapUrl = m.map ? URL.createObjectURL(new Blob([m.map], { type: 'text/html' })) : null;
  $('map').hidden = !mapUrl; if (mapUrl) $('map').href = mapUrl;
  const file = new File([blob], m.name, { type: 'application/pdf' });
  const sh = $('share');
  sh.hidden = !(navigator.canShare && navigator.canShare({ files: [file] }));
  sh.onclick = () => navigator.share({ files: [file], title: m.name }).catch(() => {});
  $('result').hidden = false;
  stage('완료', false);
  $('result').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

$('file').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) start(f); e.target.value = ''; });
const drop = $('drop');
['dragenter', 'dragover'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', (e) => { const f = e.dataTransfer.files[0]; if (f) start(f); });
drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('file').click(); } });

if ('serviceWorker' in navigator && location.protocol !== 'file:') navigator.serviceWorker.register('sw.js');
