const assert = require('node:assert/strict');
const {chromium} = require(process.env.YXL_PLAYWRIGHT_MODULE || 'playwright');

async function verify(browser, viewport) {
  const page = await browser.newPage({viewport});
  try {
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const token = process.env.YXL_API_TOKEN;
    if (token) {
      await page.addInitScript(value => sessionStorage.setItem('yxl-expert-ui-v1-token', value), token);
    }
    await page.goto(`${process.env.YXL_SMOKE_URL}/workspace/population.html`);
    await page.getByLabel('任务类型').selectOption('import');
    await page.getByLabel('来源人群 ID').fill(process.env.YXL_SMOKE_SOURCE_ID);
    await page.getByRole('button', {name: '提交任务'}).click();
    await page.getByRole('heading', {name: '维度分布偏离'}).waitFor();
    await page.getByLabel('研究类型').selectOption('comparison');
    await page.getByLabel('执行引擎').selectOption('rules');
    await page.getByLabel('研究标题').fill('Browser pricing smoke test');
    await page.getByLabel('场景与目标').fill('Compare subscription prices for a classroom experiment.');
    await page.getByLabel('方案 A 月费（元）').fill('29');
    await page.getByLabel('方案 B 月费（元）').fill('49');
    await page.getByLabel('开放问题').fill('Why did you make this choice?');
    await page.getByRole('button', {name: '执行预检'}).click();
    await page.getByRole('button', {name: '确认运行'}).click();
    await page.getByText('合成研究报告', {exact: true}).waitFor();
    await page.getByText('开放回答样例', {exact: true}).click();
    const parsed = JSON.parse(await page.locator('#study-result details').last().locator('pre').innerText());
    assert.ok(parsed.length > 0);
    await page.getByRole('button', {name: '记录本轮经历'}).click();
    await page.locator('#growth-status').filter({hasText: '已发布版本 2'}).waitFor();
    assert.match(await page.locator('#active-panel-version').innerText(), /版本 2$/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    assert.deepEqual(errors, []);
    console.log(`Population browser workflow passed at ${viewport.width}px`);
  } finally {
    await page.close();
  }
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.YXL_CHROMIUM_PATH || undefined});
  try {
    await verify(browser, {width: 1440, height: 1000});
    await verify(browser, {width: 390, height: 844});
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
