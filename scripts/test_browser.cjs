// 실제 브라우저(Chromium, 아이패드 크기)에서 PDF를 올려 결과가 나오는지 시험
//   사용: node scripts/test_browser.cjs 패키지.pdf [http://localhost:8765/]
//   playwright는 787Quiz 폴더의 것을 빌려 쓴다.
const { chromium, devices } = require(process.env.PW || require('path').resolve(__dirname, '../../787Quiz/node_modules/playwright'));
const path = require('path'), fs = require('fs');
(async () => {
  const pdf = process.argv[2], url = process.argv[3] || 'http://localhost:8765/';
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ ...devices['iPad Pro 11'], acceptDownloads: true });
  const page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error') console.log('console:', m.text()); });
  const t0 = Date.now();
  await page.goto(url);
  await page.screenshot({ path: path.join(path.dirname(pdf), 'ui_0.png') });
  await page.waitForFunction(() => document.getElementById('stage').textContent.startsWith('준비 완료'), null, { timeout: 300000 });
  console.log('준비', (Date.now() - t0) / 1000, 's');
  if (process.env.PACK) {                                   // v3.1: 자료팩 넣고 시험 (PACK=경로)
    await page.setInputFiles('#packfile', process.env.PACK);
    console.log('자료팩:', await page.textContent('#packstate'));
  }
  await page.setInputFiles('#file', pdf);
  await page.waitForFunction(() => !document.getElementById('result').hidden ||
    document.getElementById('status').classList.contains('bad'), null, { timeout: 300000 });
  console.log('상태:', await page.textContent('#stage'), '|', await page.textContent('#rname'), await page.textContent('#rmeta'));
  console.log('평가:', await page.textContent('.counts'));
  await page.screenshot({ path: path.join(path.dirname(pdf), 'ui_1.png'), fullPage: true });
  if (await page.isVisible('#full')) {                     // v2.3: 패키지 전체 PDF
    const [fl] = await Promise.all([page.waitForEvent('download'), page.click('#full')]);
    const fp = path.join(path.dirname(pdf), 'browser_' + fl.suggestedFilename()); await fl.saveAs(fp);
    console.log('전체 다운로드:', fp, fs.statSync(fp).size);
  } else console.log('전체 버튼 없음');
  const [dl] = await Promise.all([page.waitForEvent('download'), page.click('#download')]);
  const out = path.join(path.dirname(pdf), 'browser_' + dl.suggestedFilename());
  await dl.saveAs(out);
  console.log('다운로드:', out, fs.statSync(out).size);
  // 두 번째 방문: 캐시로 얼마나 빨리 준비되나
  const p2 = await ctx.newPage(); const t1 = Date.now();
  await p2.goto(url);
  await p2.waitForFunction(() => document.getElementById('stage').textContent.startsWith('준비 완료'), null, { timeout: 300000 });
  console.log('재방문 준비', (Date.now() - t1) / 1000, 's');
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
