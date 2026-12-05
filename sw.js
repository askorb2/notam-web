// 오프라인 캐시: 한 번 받은 프로그램 파일(Pyodide·라이브러리·폰트·규칙)은 다시 받지 않는다.
// 사용자 PDF는 캐시하지 않는다(브라우저 메모리 안에서만 처리).
const APP_VERSION = '202612060045';
const CACHE = 'notam-web-' + APP_VERSION;
const CDN = ['cdn.jsdelivr.net', 'files.pythonhosted.org', 'pypi.org'];

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== CACHE && k.startsWith('notam-web-')) await caches.delete(k);
  await self.clients.claim();
})()));

self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET') return;
  const same = u.origin === location.origin;
  if (!same && !CDN.includes(u.hostname)) return;
  e.respondWith((async () => {
    const c = await caches.open(CACHE);
    // 앱 화면(html/js)·변경 이력·version.json은 최신 우선, 나머지(라이브러리·폰트)는 캐시 우선
    const fresh = same && /\.(html|js|webmanifest|md)$|version\.json$|\/$/.test(u.pathname);
    if (fresh) {
      try { const r = await fetch(e.request); if (r.ok) c.put(e.request, r.clone()); return r; }
      catch { return (await c.match(e.request)) || Response.error(); }
    }
    const hit = await c.match(e.request);
    if (hit) return hit;
    const r = await fetch(e.request);
    if (r.ok) c.put(e.request, r.clone());
    return r;
  })());
});
