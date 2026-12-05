// 화면 쪽: 파일 받기 → 작업자(worker.js)에 넘기기 → 결과 PDF 내려주기
const APP_VERSION = '202612060055';      // 빌드 번호 (scripts/sync_from_rea.py가 갱신)
const APP_SEMVER = '3.1';       // 표시 버전 (변경이력.md 맨 위 항목)
const $ = (id) => document.getElementById(id);
const worker = new Worker('worker.js');
let readyFlag = false, busy = false, pending = null, lastUrl = null, mapUrl = null, logLines = [];
let fullUrl = null;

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
  worker.postMessage({ type: 'run', name: file.name, bytes, pack: localStorage.getItem(PACK_KEY) || '' }, [bytes]);
}

function showResult(m) {
  busy = false;
  const blob = new Blob([m.bytes], { type: 'application/pdf' });
  if (lastUrl) URL.revokeObjectURL(lastUrl);
  lastUrl = URL.createObjectURL(blob);
  const L = logLines.join('\n');
  // Rev2 깔끔 표시: "표시 N건 (빨간 박스 R) / 표시 없음 M건" (연료 판단 실패 시에는 Rev1 "주의·참고·비해당")
  const cv = [...L.matchAll(/표시 (\d+)건 \(빨간 박스 (\d+)\) \/ 표시 없음 (\d+)건/g)].pop();
  const ev = L.match(/주의 (\d+) · 참고 (\d+) · 비해당 (\d+)/);
  const useCv = cv && m.mode === 'rev2';
  const n = useCv ? [cv[2], String(cv[1] - cv[2]), cv[3]] : ev ? [ev[1], ev[2], ev[3]] : ['-', '-', '-'];
  $('nwarn').textContent = n[0]; $('ninfo').textContent = n[1]; $('nnone').textContent = n[2];
  $('lwarn').textContent = useCv ? '빨간 박스' : '주의';
  $('linfo').textContent = useCv ? '시간·경로 표시' : '참고';
  $('lnone').textContent = useCv ? '무관' : '비해당';
  $('rnote').textContent = m.note || ''; $('rnote').hidden = !m.note;
  const pages = m.pages || ([...L.matchAll(/총 (\d+)쪽/g)].pop() || [])[1];
  $('rname').textContent = m.name;
  $('rmeta').textContent = `${pages ? pages + '쪽 · ' : ''}${(blob.size / 1e6).toFixed(1)} MB · 분석 ${m.sec}초`;
  $('download').href = lastUrl; $('download').download = m.name;
  $('open').href = lastUrl;
  if (fullUrl) URL.revokeObjectURL(fullUrl);
  fullUrl = m.full ? URL.createObjectURL(new Blob([m.full], { type: 'application/pdf' })) : null;
  $('full').hidden = !fullUrl;
  if (fullUrl) { $('full').href = fullUrl; $('full').download = m.mode === 'rev2' ? m.name.replace(/_노탐만\.pdf$/i, '_전체.pdf') : m.name.replace(/\.pdf$/i, '_전체.pdf'); }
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

// ───────────── 자료팩 (R2-20): FCOM 홀딩표·Jeppesen 최저치 등 공개하면 안 되는 자료를 이 기기 브라우저에만 저장
const PACK_KEY = 'notam-pack-v1';
function showPack() {
  const s = localStorage.getItem(PACK_KEY);
  let info = null;
  try { info = s && JSON.parse(s); } catch { info = null; }
  $('packstate').textContent = info
    ? `자료팩 있음 (${info.made}) — 최저치 ${Object.keys(info['공항최저치'] || {}).join('·') || '-'}, 접근 ${Object.keys(info['공항접근'] || {}).join('·') || '-'}, 홀딩·복행 환산`
    : '자료팩 없음 — 공개 자료만으로 분석 (Jeppesen 최저치 공항은 「자료 없음」, 연료는 여유 연료만)';
  $('packstate').classList.toggle('on', !!info);
  $('packdel').hidden = !info;
}
$('packbtn').addEventListener('click', () => $('packfile').click());
$('packfile').addEventListener('change', async (e) => {
  const f = e.target.files[0]; e.target.value = '';
  if (!f) return;
  try {
    const text = await f.text();
    const d = JSON.parse(text);
    if (d.kind !== 'notam-pack' || !d.f5) throw new Error('자료팩 파일이 아닙니다');
    localStorage.setItem(PACK_KEY, text);
    showPack();
    stage('자료팩을 넣었습니다 — 다음 분석부터 적용', false);
  } catch (err) { stage('자료팩 넣기 실패: ' + err.message, false); }
});
$('packdel').addEventListener('click', () => { localStorage.removeItem(PACK_KEY); showPack(); stage('자료팩을 뺐습니다', false); });
showPack();

// ───────────── 버전 표시 · 변경 이력 · 업데이트 알림
$('ver').textContent = 'v' + APP_SEMVER;

function esc(s) { return s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
function inline(s) {
  return esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
}
function renderMd(md) {               // 변경 이력용 간단한 마크다운 → HTML
  let html = '', inList = false;
  for (const line of md.split(/\r?\n/)) {
    const li = line.match(/^\s*- (.*)/);
    if (li) { if (!inList) { html += '<ul>'; inList = true; } html += '<li>' + inline(li[1]) + '</li>'; continue; }
    if (inList) { html += '</ul>'; inList = false; }
    const h = line.match(/^(#{1,3}) (.*)/);
    if (h && h[1].length === 1) continue;            // 문서 제목은 창 제목과 겹치므로 생략
    if (h) {
      const lvl = h[1].length, cur = lvl === 2 && h[2].startsWith('v' + APP_SEMVER + ' ');
      html += `<h${lvl + 1}${cur ? ' class="cur"' : ''}>${inline(h[2])}${cur ? ' <span class="tag">현재</span>' : ''}</h${lvl + 1}>`;
    } else if (/^---\s*$/.test(line)) html += '<hr>';
    else if (line.trim()) html += '<p>' + inline(line) + '</p>';
  }
  return html + (inList ? '</ul>' : '');
}
$('ver').addEventListener('click', async () => {
  const dlg = $('history');
  $('histbody').innerHTML = '<p>불러오는 중…</p>';
  dlg.showModal();
  try {
    const r = await fetch('CHANGELOG.md', { cache: 'no-cache' });
    $('histbody').innerHTML = renderMd((await r.text()).replace(/^# .*\n/, ''));
  } catch { $('histbody').innerHTML = '<p>변경 이력을 불러오지 못했습니다 (인터넷 연결 확인).</p>'; }
});
$('histclose').addEventListener('click', () => $('history').close());
$('history').addEventListener('click', (e) => { if (e.target === $('history')) $('history').close(); });

let swReg = null;
async function checkUpdate() {
  try {
    const r = await fetch('version.json?t=' + Date.now(), { cache: 'no-store' });
    const v = await r.json();
    if (v.build && v.build !== APP_VERSION) {
      $('updtext').textContent = `새 버전(v${v.version})이 나왔습니다` + (v.title ? ` — ${v.title}` : '');
      $('update').hidden = false;
    }
  } catch { /* 오프라인이면 조용히 넘어감 */ }
}
$('updbtn').addEventListener('click', async () => {
  if (busy) { $('updtext').textContent = '분석이 끝난 뒤 업데이트하세요'; return; }
  $('updbtn').disabled = true; $('updbtn').textContent = '업데이트 중…';
  try { if (swReg) await swReg.update(); } catch {}
  location.reload();
});
$('updlog').addEventListener('click', () => $('ver').click());

if ('serviceWorker' in navigator && location.protocol !== 'file:') {
  navigator.serviceWorker.register('sw.js').then((r) => { swReg = r; });
}
checkUpdate();
document.addEventListener('visibilitychange', () => { if (!document.hidden) checkUpdate(); });   // 앱으로 돌아올 때마다 확인
setInterval(checkUpdate, 30 * 60 * 1000);
