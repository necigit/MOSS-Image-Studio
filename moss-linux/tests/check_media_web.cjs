const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {JSDOM} = require('../dist/dom-test/node_modules/jsdom');
const root = path.resolve(__dirname, '..');
const dom = new JSDOM(fs.readFileSync(path.join(root, 'web/index.html'), 'utf8'), {url: 'http://moss.test', runScripts: 'outside-only'});
const window = dom.window, document = window.document;
const element = id => document.getElementById(id);
const cid = 'a'.repeat(32), calls = [];
let stored = {id: cid, title: 'Cluster', prompt: '', messages: []};
let selection;
const pictures = Array.from({length: 25}, (_, index) => ({id: index.toString(16).padStart(32, '0'), title: 'Cluster', width: 1024, height: 1024, conversation_id: cid, trashed: false}));
window.confirm = () => true;
window.prompt = () => 'Renamed';
window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
window.HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new window.Event('close')); };
window.fetch = async (url, options = {}) => {
  calls.push(String(url));
  const target = new URL(url, 'http://moss.test'), pathname = target.pathname;
  let result = {};
  if (pathname === '/api/health') result = {ok: true, active: null, te: {running: false}};
  else if (pathname === '/api/config') result = {base_url: 'https://api.deepseek.com/v1', model: 'deepseek-v4-pro', has_api_key: true};
  else if (pathname === '/api/models') result = {items: ['deepseek-flash', 'deepseek-v4-pro']};
  else if (pathname === '/api/conversations' && options.method === 'POST') result = stored;
  else if (pathname === '/api/conversations') result = {items: [{id: cid, title: 'Cluster'}]};
  else if (pathname.startsWith('/api/conversations/')) {
    if (options.body) stored = {...stored, ...JSON.parse(options.body)};
    result = stored;
  } else if (pathname === '/api/albums') {
    result = {items:[{id:cid, name:'Cluster', count:25}]};
  } else if (pathname === '/api/gallery/bulk') {
    selection = JSON.parse(options.body);
    result = {ok:true,count:selection.items.length};
  } else if (pathname === '/api/gallery') {
    const rows = pictures.filter(item => item.trashed === (target.searchParams.get('trash') === '1'));
    const pages = Math.max(1, Math.ceil(rows.length / 12));
    const page = Math.min(Number(target.searchParams.get('page') || 1), pages);
    result = {items: rows.slice((page - 1) * 12, page * 12), page, pages, total: rows.length, page_size: 12};
  } else if (pathname.startsWith('/api/gallery/')) {
    const id = pathname.split('/').at(-1), item = pictures.find(value => value.id === id);
    if (options.method === 'DELETE') item.trashed = true;
    if (options.method === 'PATCH') item.trashed = false;
    result = {...item, job: id, name: id + '.png', case: {prompt: 'A test cup', seed: 123, width: 1024, height: 1024, slg: true}};
  }
  return {ok: true, text: async () => JSON.stringify(result), json: async () => result};
};
// External scripts share one global lexical environment in a browser.
for (const script of document.querySelectorAll('script[src]')) {
  const filename = path.join(root, 'web', path.basename(new URL(script.src).pathname));
  require('node:vm').runInContext(fs.readFileSync(filename, 'utf8'), dom.getInternalVMContext(), {filename});
}
const settle = async () => { for (let index = 0; index < 5; index++) await new Promise(resolve => setImmediate(resolve)); };
(async () => {
  await settle();
  assert.equal(calls.some(url => url.startsWith('/api/gallery')), false);
  assert.equal(document.querySelectorAll('#gallery img').length, 0);
  element('settings').click(); await settle();
  assert.equal(element('dialog').open, true);
  assert.ok(![...element('model').options].some(option => /pro/i.test(option.value)));
  assert.ok(element('key').placeholder.includes('已保存'));
  element('deepseekPreset').click();
  assert.equal(element('model').value, 'deepseek-flash');
  element('fetchModels').click(); await settle();
  assert.deepEqual([...element('model').options].map(option => option.value), ['deepseek-flash']);
  element('closeSettings').click();
  element('galleryEntry').click(); await settle();
  assert.equal(element('workspaceMain').hidden, true);
  assert.equal(document.querySelectorAll('#albumShelf button').length, 1);
  element('albumAll').click(); await settle();
  assert.equal(document.querySelectorAll('#gallery img').length, 12);
  assert.ok([...document.querySelectorAll('#gallery img')].every(image => image.src.endsWith('/thumbnail')));
  assert.equal(element('galleryPageLabel').textContent, '1 / 3 页 · 25 张');
  element('galleryNext').click(); await settle();
  assert.equal(element('galleryPageLabel').textContent, '2 / 3 页 · 25 张');
  document.querySelector('#gallery button').click(); await settle();
  assert.equal(element('imageModal').open, true);
  assert.ok(element('largeImage').src.includes('/api/images/renders/'));
  element('closeImage').click();
  assert.equal(element('imageModal').open, false);
  assert.equal(element('largeImage').getAttribute('src'), null);
  document.querySelector('#gallery button').click(); await settle();
  element('imageEdit').click(); await settle();
  assert.equal(element('workspaceMain').hidden, false);
  assert.equal(element('prompt').value, 'A test cup');
  assert.equal(element('seed').value, '123');
  assert.equal(document.querySelectorAll('#gallery img').length, 0);
  element('galleryEntry').click(); await settle();
  element('albumAll').click(); await settle();
  const tools = element('pictureSelection');
  tools.children[0].click(); tools.children[1].click();
  element('galleryNext').click(); await settle();
  document.querySelector('#gallery button').click();
  tools.children[3].click();
  element('collectList').firstChild.click(); await settle();
  assert.equal(selection.op,'star');
  assert.equal(selection.items.length,13);
  assert.equal(new Set(selection.items.map(i=>i.id)).size,13);
  assert.ok(selection.items.every(i=>i.owner===cid));
  const ids = [...document.querySelectorAll('[id]')].map(item => item.id);
  assert.equal(new Set(ids).size, ids.length);
  console.log('Media DOM checks passed: no startup gallery, 12 thumbnails, pagination, modal close/release, edit loading, album shelf and cross-page selection');
  window.close();
})().catch(error => { console.error(error); window.close(); process.exitCode = 1; });
