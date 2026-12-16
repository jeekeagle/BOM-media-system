const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.YXL_PLAYWRIGHT_MODULE || 'playwright');
const {url, config} = JSON.parse(fs.readFileSync(0, 'utf8'));

(async () => {
  const browser = await chromium.launch({executablePath: process.env.YXL_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(7000);
    const keys = [], bodies = [], errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/v1/studies/*/runs', async route => {
      keys.push(route.request().headers()['idempotency-key']);
      bodies.push(route.request().postData());
      if (keys.length === 1) {
        const response = await route.fetch();
        assert.equal(response.status(), 202);
        await route.abort('failed');
      } else await route.continue();
    });
    await page.goto(`${url}/workspace/`);
    await page.locator('#theory-count').filter({hasText: '66'}).waitFor();
    assert.match(await page.locator('#media-status').innerText(), /待配置/);
    await page.locator('#scenario').fill(config.scenario);
    await page.locator('#analyze').click();
    const open = page.getByRole('button', {name: '创建数字人研究草稿', exact: true});
    await open.waitFor();
    assert.match(await page.locator('#report-state').innerText(), /分析已完成/);
    await page.locator('#scenario').fill('未提交分析的其他定价场景');
    await open.click();
    const dialog = page.locator('#simulation-dialog');
    await dialog.locator('#sim-population').fill(JSON.stringify(config.population_ref));
    await dialog.locator('#sim-instrument').fill(JSON.stringify(config.instrument_ref));
    await dialog.locator('#sim-design').fill(JSON.stringify(config.design));
    await dialog.locator('#sim-mode').selectOption(config.mode);
    await dialog.locator('#sim-variants').fill(JSON.stringify(config.variants));
    await dialog.locator('#create-simulation-draft').click();
    const message = dialog.locator('#simulation-message');
    await message.filter({hasText: '尚未运行模拟'}).waitFor();
    const start = dialog.getByRole('button', {name: '确认并启动模拟'});
    assert.equal(await start.count(), 0);
    await dialog.getByRole('button', {name: '执行预检'}).click();
    await message.filter({hasText: '等待确认'}).waitFor();
    assert.equal(keys.length, 0);
    await start.click();
    await message.filter({hasText: '用相同确认参数重试'}).waitFor();
    await dialog.getByRole('button', {name: '关闭'}).click();
    await open.click();
    await start.click();
    await dialog.getByText('数字人模拟结果 · 不代表真实市场调查', {exact: true}).waitFor();
    assert.ok(keys[0]);
    assert.deepEqual(keys, [keys[0], keys[0]]);
    assert.deepEqual(bodies, [bodies[0], bodies[0]]);
    assert.deepEqual(errors, []);
    console.log('Browser passed: analysis, draft, preflight, confirmation, lost response, retry, simulation report.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
