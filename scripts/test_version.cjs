// 버전 표시 · 변경 이력 창 · 업데이트 알림 시험 (아이패드 크기)
//   사용: node scripts/test_version.cjs 출력폴더 [http://localhost:8765/]
const { chromium, devices } = require(process.env.PW || require('path').resolve(__dirname, '../../787Quiz/node_modules/playwright'));
const path = require('path'), fs = require('fs');
(async () => {
  const out = process.argv[2], url = process.argv[3] || 'http://localhost:8765/';
  const vfile = path.resolve(__dirname, '../version.json');
  const orig = fs.readFileSync(vfile, 'utf-8');
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ ...devices['iPad Pro 11'] })).newPage();
  page.on('pageerror', (e) => console.log('pageerror:', e.message));
  await page.goto(url);
  console.log('배지:', await page.textContent('#ver'), '| 알림 보임:', await page.isVisible('#update'));
  await page.click('#ver');
  await page.waitForSelector('#histbody h3');
  console.log('이력 첫 항목:', await page.textContent('#histbody h3'));
  await page.screenshot({ path: path.join(out, 'ver_history.png') });
  await page.click('#histclose');
  // 새 버전이 올라온 상황 흉내: version.json만 바꾸고 다시 확인
  try {
    const v = JSON.parse(orig); v.build = '999999999999'; v.version = '9.9'; v.title = '시험용 새 버전';
    fs.writeFileSync(vfile, JSON.stringify(v));
    await page.evaluate(() => checkUpdate());
    await page.waitForSelector('#update:not([hidden])', { timeout: 5000 });
    console.log('알림:', await page.textContent('#updtext'));
    await page.screenshot({ path: path.join(out, 'ver_update.png') });
  } finally { fs.writeFileSync(vfile, orig); }
  await page.click('#updbtn');
  await page.waitForLoadState('load');
  await page.waitForTimeout(1500);
  console.log('업데이트 후 알림 보임:', await page.isVisible('#update'));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
