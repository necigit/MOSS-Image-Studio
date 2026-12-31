const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {chromium} = require('../dist/browser-test/node_modules/playwright');
const root = path.resolve(__dirname, '..');
const output = path.join(root, 'dist/mobile-fix');
const model = 'miaomiaoHaremMOSS_very_long_community_model_name_baseV10_int8_' + 'extra_name_'.repeat(12) + '.safetensors';
const modelPath = 'diffusion_models/MOSS/' + model;
const errors = [], calls = [], conversations = new Map();
let failCreate = false, counter = 0;
const server = http.createServer((request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  const filename = pathname === '/' ? 'index.html' : pathname.replace('/static/', '');
  if (!/^[\w.-]+$/.test(filename)) { response.writeHead(404).end(); return; }
  try {
    response.setHeader('Content-Type', filename.endsWith('.css') ? 'text/css' : filename.endsWith('.js') ? 'text/javascript' : 'text/html');
    response.end(fs.readFileSync(path.join(root, 'web', filename)));
  } catch { response.writeHead(404).end(); }
});
async function run() {
  fs.mkdirSync(output, {recursive: true});
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({executablePath: process.env.MOSS_TEST_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', headless: true});
  try {
    for (const width of [320, 360, 390, 430, 768, 1280]) {
      const page = await browser.newPage({viewport: {width, height: 850}, deviceScaleFactor: 1});
      page.on('pageerror', error => errors.push(error.message));
      const modelFile = width % 3 === 0 ? 'D:\\local-models\\dit\\' + model : '/models/' + modelPath;
      await page.route('**/api/**', async route => {
        const request = route.request(), pathname = new URL(request.url()).pathname;
        const body = request.postDataJSON();
        calls.push({pathname, method: request.method(), body});
        if (pathname === '/api/lora/thumbnail') {
          await route.fulfill({contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a6WQAAAAASUVORK5CYII=', 'base64')});
          return;
        }
        let result = {}, status = 200;
        if (pathname === '/api/health') result = {ok: true, active: null, models: {dit: {path: modelFile}}, te: {running: false}};
        else if (pathname === '/api/config') result = {base_url: 'https://api.deepseek.com/v1', model: 'deepseek-flash', models: {dit: modelPath}, has_api_key: true};
        else if (pathname === '/api/scan/dit') result = {default: modelPath, items: [{path: modelPath, name: model, size_mb: 5163}]};
        else if (pathname === '/api/lora') {
          const items = Array.from({length: 45}, (_, index) => `画风类/${index}_${model.slice(0, 120)}.safetensors`);
          result = {items, previews: Object.fromEntries(items.map(name => [name, '/api/lora/thumbnail?name=' + encodeURIComponent(name)]))};
        }
        else if (pathname === '/api/sysres') result = {ram_used_gb: 18.2, vram_alloc_gb: 5.12};
        else if (pathname === '/api/te-lab/expand') result = {prompt: 'A bright tram.', warnings: [], seconds: 1};
        else if (pathname === '/api/conversations') {
          if (request.method() === 'POST') {
            if (failCreate) { status = 500; result = {error: '模拟新建失败：' + '非常长的错误信息'.repeat(24)}; }
            else { const id = (++counter).toString(16).padStart(32, '0'); result = {id, title: '新画作', revision: 0, prompt: '', messages: []}; conversations.set(id, result); }
          } else result = {items: [...conversations.values()]};
        } else if (pathname.startsWith('/api/conversations/')) {
          const id = pathname.split('/').at(-1);
          if (body) conversations.set(id, {...conversations.get(id), ...body});
          result = conversations.get(id);
        } else if (pathname === '/api/kb/preview') result = {prompt: 'preview', labels: (body?.terms?.items || []).filter(item => item.kind === 'lora').map(item => ({...item, name: item.key, thumb: '/api/lora/thumbnail?name=' + encodeURIComponent(item.key)})), counts: {}};
        else if (['/api/gallery', '/api/albums', '/api/kb/browse'].includes(pathname)) result = {items: [], total: 0, page: 1, pages: 1};
        await route.fulfill({status, contentType: 'application/json', body: JSON.stringify(result)});
      });
      await page.goto(process.env.MOSS_TEST_URL || `http://127.0.0.1:${server.address().port}/`);
      await page.waitForFunction(() => window.mossMedia && window.mossWorkspace?.current().id);
      await page.waitForFunction(() => document.querySelector('#chip-dit').title.includes('miaomiao'));
      const chip = page.locator('#chip-dit');
      assert.doesNotMatch(await chip.getAttribute('title'), /[\\/]/);
      assert.doesNotMatch(await chip.textContent(), /[\\/]/);
      async function fits(selector) {
        const bounds = await page.locator(selector).evaluate(node => {
          const rect = node.getBoundingClientRect();
          return {left: rect.left, right: rect.right, width: node.clientWidth, scroll: node.scrollWidth};
        });
        assert.ok(bounds.left >= -1 && bounds.right <= width + 1, `${width} ${selector} outside viewport: ${JSON.stringify(bounds)}`);
        assert.ok(bounds.scroll <= bounds.width + 1, `${width} ${selector} horizontal overflow: ${JSON.stringify(bounds)}`);
      }
      await fits('header.topbar'); await fits('#workspaceMain');
      await page.locator('#teSwitch').click();
      assert.equal(await page.locator('#teSwitch').getAttribute('aria-checked'), 'true');
      assert.ok(await page.locator('#teLength').isVisible());
      assert.ok(!await page.locator('#expandVisionBar').isVisible());
      await page.locator('#prompt').fill('一辆电车');
      const before = calls.length;
      await page.locator('#runExpand').click();
      await page.waitForFunction(() => document.querySelector('#prompt').value === 'A bright tram.', null, {timeout: 5000});
      assert.equal(calls.slice(before).filter(c => c.pathname === '/api/te-lab/expand').length, 1);
      assert.ok(!calls.slice(before).some(c => c.pathname === '/api/expand_stream'));
      for (const selector of ['.compose .gen-head', '#plainTools', '#teInfo']) await fits(selector);
      await page.locator('#teSwitch').click();
      assert.equal(await page.locator('#teSwitch').getAttribute('aria-checked'), 'false');
      // The live region must never occupy a second grid row or move the icon.
      async function checkSeedAlignment() {
        const [btn, icon, ratio, pixels] = await page.locator('.quick-size').evaluate(line =>
          ['#randomSeed', '#randomSeed svg', '#aspectRatio', '#pixelBudget'].map(selector => {
            const r = line.querySelector(selector).getBoundingClientRect();
            return {x:r.x+r.width/2, y:r.y+r.height/2, width:r.width, height:r.height};
          }));
        assert.ok(Math.abs(icon.x-btn.x) <= 0.6 && Math.abs(icon.y-btn.y) <= 0.6);
        assert.ok(Math.abs(btn.width-btn.height) <= 1);
        for (const select of [ratio,pixels]) {
          assert.ok(Math.abs(select.y-btn.y) <= 1 && Math.abs(select.height-btn.height) <= 1);
        }
      }
      await checkSeedAlignment();
      await page.locator('#randomSeed').click();
      assert.equal(await page.locator('#seed').inputValue(), '-1');
      await checkSeedAlignment();
      await page.waitForFunction(() => !document.querySelector('#randomSeed [role=status]').textContent);
      await checkSeedAlignment();
      await page.locator('#chip-dit').click();
      await page.waitForFunction(() => document.querySelector('#dialog').open);
      await fits('#dialog'); await fits('#ditPick');
      assert.equal(await page.locator('#ditPick').inputValue(), modelPath);
      assert.ok((await page.locator('#ditPick option:checked').textContent()).length < 60);
      await page.locator('#closeSettings').click();
      const previous = await page.evaluate(() => window.mossWorkspace.current().id);
      await page.locator('#newDrawing').click();
      await page.waitForFunction(id => window.mossWorkspace.current().id !== id, previous);
      for (const [entry, target] of [['galleryEntry', 'galleryPage'], ['kbEntry', 'kbPage'], ['cartEntry', 'cartPage'], ['drawEntry', 'workspaceMain']]) {
        await page.locator('#' + entry).click();
        await page.locator('#' + target).waitFor({state: 'visible'});
        await fits('#' + target);
      }
      await page.locator('#kbEntry').click();
      assert.equal(await page.locator('[data-kind=style]').textContent(), '风格');
      await page.locator('[data-kind=lora]').click();
      await page.waitForFunction(() => document.querySelector('#kbPageLabel').textContent.includes('45 项'));
      assert.equal(await page.locator('#kbList .kb-item').count(), width >= 960 ? 36 : 16);
      await fits('.kb-tabs'); await fits('#kbList');
      await page.locator('.kb-tabs').evaluate(node => Promise.allSettled(node.getAnimations({subtree:true}).map(a => a.finished)));
      const styles = await page.locator('.kb-tab:not(.active)').evaluateAll(nodes => nodes.map(node => {
        const style = getComputedStyle(node);
        return [style.backgroundColor, style.borderRadius, style.borderWidth, style.fontFamily, style.height];
      }));
      assert.ok(styles.every(style => JSON.stringify(style) === JSON.stringify(styles[0])), JSON.stringify(styles));
      await page.locator('#kbNext').click();
      await page.waitForFunction(() => document.querySelector('#kbPageLabel').textContent.startsWith('2 /'));
      await page.locator('#kbSearch').fill('24_');
      await page.waitForFunction(() => document.querySelector('#kbPageLabel').textContent.includes('1 项'));
      await page.waitForFunction(() => document.querySelector('#kbList img')?.naturalWidth > 0);
      await page.locator('#kbList .kb-item').click();
      await page.locator('#cartEntry').click();
      const strength = page.locator('.cart-item input[type=number]');
      assert.ok((await page.locator('.cart-item img').getAttribute('src')).startsWith('/api/lora/thumbnail?'));
      await strength.fill('0.65'); await strength.dispatchEvent('change');
      assert.equal(await page.evaluate(() => window.mossStudio.snapshot().items[0].weight), 0.65);
      await fits('.cart-item');
      await page.locator('#kbEntry').click();
      await page.waitForFunction(() => document.querySelector('#kbList .kb-item')?.getAttribute('aria-pressed') === 'true');
      await page.screenshot({path: path.join(output, `${width}-lora.png`), animations: 'disabled'});
      await page.locator('#kbList .kb-item').click();
      assert.equal(await page.evaluate(() => window.mossStudio.snapshot().items.length), 0);
      await page.locator('#galleryEntry').click();
      await page.locator('#albumNew').click();
      page.once('dialog', dialog => dialog.accept('测试画册'));
      await page.getByRole('button', {name:'空白画册', exact:true}).click();
      await page.locator('#workspaceMain').waitFor({state: 'visible'});
      await page.locator('#cartEntry').click();
      await page.locator('#customLora').fill(model.slice(0, 195));
      await page.locator('#addLora').click();
      await page.locator('.cart-item').waitFor({state: 'visible'});
      await fits('.cart-item');
      await fits('#cartPage');
      failCreate = true;
      await page.locator('#newDrawing').click();
      await page.waitForFunction(() => document.querySelector('#mediaStatus').textContent.includes('模拟新建失败'));
      await fits('#mediaStatus'); await fits('#cartPage');
      await page.screenshot({path: path.join(output, `${width}-error.png`)});
      failCreate = false;
      await page.locator('#newDrawing').click();
      await page.locator('#workspaceMain').waitFor({state: 'visible'});
      await page.screenshot({path: path.join(output, `${width}-draw.png`)});
      await page.locator('#settings').click();
      await page.waitForFunction(() => document.querySelector('#dialog').open);
      await page.screenshot({path: path.join(output, `${width}-settings.png`)});
      await page.close();
    }
    assert.deepEqual(errors, []);
    console.log('Mobile browser checks passed: actual HTML script order, six widths, long model/LoRA labels, settings, both create buttons, navigation, visible errors and recovery; no real API mutations.');
  } finally { await browser.close(); }
}
run().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => server.close());
