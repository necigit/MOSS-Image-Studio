const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {JSDOM} = require('../dist/dom-test/node_modules/jsdom');
const root = path.resolve(__dirname, '..');
const dom = new JSDOM(fs.readFileSync(path.join(root, 'web/index.html'), 'utf8'), {url: 'http://moss.test', runScripts: 'outside-only'});
const window = dom.window, document = window.document;
const element = id => document.getElementById(id);
window.confirm = () => true;
window.HTMLElement.prototype.setPointerCapture = () => {};
for (const name of ['resolution.js', 'layout.js']) window.eval(fs.readFileSync(path.join(root, 'web', name), 'utf8'));
const event = id => element(id).dispatchEvent(new window.Event('change'));
try {
  assert.deepEqual([...element('pixelBudget').options].map(option => option.textContent), ['1M', '2M', '4M']);
  element('layoutEnabled').checked = true; event('layoutEnabled');
  assert.equal(element('aspectRatio').disabled, false);
  const board = element('layoutBoard');
  board.getBoundingClientRect = () => ({left: 0, top: 0, width: 320, height: 180});
  element('layoutPlacement').value = 'new'; element('regionSizePreset').value = 'medium';
  for (const budget of ['1048576', '2097152', '4194304']) for (const ratio of ['1:1', '16:9', '4:3', '3:4', '9:16']) {
    element('pixelBudget').value = budget; element('aspectRatio').value = ratio;
    window.mossResolution.apply();
    let state = window.mossLayout.snapshot();
    assert.equal(state.draft.width % 16, 0); assert.equal(state.draft.height % 16, 0);
    assert.ok(state.draft.width * state.draft.height <= Number(budget));
    board.onclick({clientX: 224, clientY: 72});
    state = window.mossLayout.snapshot();
    const box = state.draft.items.at(-1).bbox;
    assert.ok(box.every(Number.isInteger));
    assert.ok(box[0] >= 0 && box[1] >= 0 && box[2] <= state.draft.width && box[3] <= state.draft.height);
    assert.ok(Math.abs((box[0] + box[2]) / 2 / state.draft.width - 0.7) < 0.002);
    for (const key of ['x', 'y', 'width', 'height']) assert.ok(Number.isInteger(Number(element('region-' + key + '-value').value)));
  }
  assert.equal(window.mossLayout.snapshot().cards.length, 15);
  element('regionLock').checked = true; event('regionLock');
  const locked = window.mossLayout.snapshot();
  element('aspectRatio').value = '1:1'; element('pixelBudget').value = '1048576'; window.mossResolution.apply();
  assert.equal(window.mossLayout.snapshot().draft.width, locked.draft.width);
  assert.ok(element('layoutStatus').textContent.includes('解锁'));
  element('regionLock').checked = false; event('regionLock');
  element('layoutPlacement').value = 'move';
  board.onpointerdown({target: document.querySelector('.regionBox.selected'), clientX: 100, clientY: 50, pointerId: 1, preventDefault() {}});
  board.onpointermove({clientX: 116, clientY: 59}); board.onpointerup();
  const afterDrag = JSON.stringify(window.mossLayout.snapshot().draft.items);
  board.onclick({clientX: 0, clientY: 0});
  assert.equal(JSON.stringify(window.mossLayout.snapshot().draft.items), afterDrag);
  console.log('Position DOM checks passed: fifteen 1M/2M/4M presets, five aspect ratios, click placement, integer coordinates, resize scaling, locked-region protection, no drag/click jump');
} finally { window.close(); }
