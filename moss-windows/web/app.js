const $ = id => document.getElementById(id);
let cid = localStorage.getItem('moss-conversation'), result = null, active = null, busy = false;
let currentTitle = '当前工作簇';
let samplingProfile = 'default', priorCfg = null;
async function api(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  const text = await response.text();
  let value = null;
  try { value = text ? JSON.parse(text) : null; }
  catch (error) { throw new Error('非 JSON 响应(HTTP ' + response.status + '): ' + path); }
  if (!response.ok) throw new Error((value && value.error) || ('HTTP ' + response.status + ': ' + path));
  return value;
}
const post = (path, body) => api(path, {method: 'POST', body: JSON.stringify(body)});
window.mossApi = {api, post};

/* ================= 资源条（左显存 右内存，只显示占用；点击 = 一键清空） ================= */
async function freeAll() {
  try {
    $('chip-vram').innerHTML = $('chip-ram').innerHTML = '释放中…';
    await post('/api/free_all', {});
    await pollSys();
  } catch (error) { showError(error); pollSys(); }
}
async function pollSys() {
  try {
    const r = await api('/api/sysres');
    $('chip-vram').innerHTML = '显 <b>' + (r.vram_alloc_gb ?? 0) + 'G</b>';
    $('chip-ram').innerHTML = '内 <b>' + (r.ram_used_gb ?? 0) + 'G</b>';
    $('chip-busy').innerHTML = '<span class="dot' + (r.busy ? ' busy' : '') + '"></span>' + (r.busy ? '任务中' : '空闲');
  } catch (error) { /* 服务未就绪时静默，下轮再试 */ }
}
$('chip-vram').onclick = freeAll;
$('chip-ram').onclick = freeAll;
async function refreshDit() {
  try {
    const h = await api('/api/health');
    const p = h.models?.dit?.path || '';
    const short = p ? p.split('/').pop().replace(/\.safetensors$/i, '') : '–';
    const label = document.createElement('b');
    label.textContent = short.length > 22 ? short.slice(0, 19) + '…' : short;
    $('chip-dit').replaceChildren(document.createTextNode('DiT '), label);
    $('chip-dit').title = `当前底座：${short}（点击设置切换）`;
    samplingProfile = h.sampling_profile || 'default';
    applyAccel($('accelToggle').checked);
  } catch (error) { /* 服务未就绪静默 */ }
}
$('chip-dit').onclick = () => $('settings').click();
refreshDit();
setInterval(refreshDit, 30000);
let expandMode = 'custom', expandAbort = null, defaultCustomThinking = '';
const promptHistory = [];

function pushPromptHistory(text) {
  if (!text || promptHistory[0] === text) return;
  promptHistory.unshift(text);
  if (promptHistory.length > 5) promptHistory.pop();
  const box = $('promptHistory');
  if (!box) return;
  box.replaceChildren();
  box.hidden = promptHistory.length === 0;
  promptHistory.forEach((entry, idx) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'history-pill';
    const preview = entry.replace(/\s+/g, ' ').slice(0, 26);
    btn.textContent = `↩ 版本${idx + 1}: ${preview}${entry.length > 26 ? '…' : ''}`;
    btn.title = entry;
    btn.onclick = () => { $('prompt').value = entry; savePrompt().catch(showError); };
    box.append(btn);
  });
}

function applyTheme(theme) {
  if (theme === 'light') document.documentElement.setAttribute('data-theme', 'light');
  else document.documentElement.removeAttribute('data-theme');
  localStorage.setItem('moss-theme', theme);
  if ($('btnTheme')) $('btnTheme').textContent = theme === 'light' ? '🌙' : '🌓';
}
applyTheme(localStorage.getItem('moss-theme') || 'dark');
if ($('btnTheme')) $('btnTheme').onclick = () => applyTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light');

const EXPAND_MODE_META = {
  custom: {
    headBtn: '🧭 自定义方向',
    runBtn: '🧭 定向扩写',
    placeholder: '可选：本次临时补充方向（默认按「设置 → 自定义思考方向」推演，回车执行）…',
  },
  edit: {
    headBtn: '✎ 执行微调',
    runBtn: '✎ 微调',
    placeholder: '输入微调指令（必填，回车执行），如：把头发改成银色、背景换雨夜…',
  },
};

function setExpandStatus(message, isError = false) {
  const el = $('expandStatus');
  if (el) {
    el.textContent = message;
    el.classList.toggle('is-error', Boolean(isError && message));
  }
}

function syncExpandModeUI(focusInput = false) {
  const meta = EXPAND_MODE_META[expandMode] || EXPAND_MODE_META.custom;
  document.querySelectorAll('#expandModes .mode-pill').forEach(b => {
    const active = b.dataset.mode === expandMode;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
  if ($('expandPrompt')) $('expandPrompt').textContent = meta.headBtn;
  if ($('runExpand')) $('runExpand').textContent = meta.runBtn;
  if ($('expandInstruction')) $('expandInstruction').placeholder = meta.placeholder;
  document.querySelector('.expand-toolbar')?.classList.toggle('is-edit-mode', expandMode === 'edit');
  if (focusInput && expandMode === 'edit' && $('expandInstruction')) {
    $('expandInstruction').focus();
  }
}

document.querySelectorAll('#expandModes .mode-pill').forEach(btn => {
  btn.onclick = () => {
    expandMode = btn.dataset.mode || 'custom';
    syncExpandModeUI(true);
    setExpandStatus('');
  };
});
syncExpandModeUI(false);
if ($('expandInstruction')) {
  $('expandInstruction').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.isComposing) {
      e.preventDefault();
      runExpand();
    }
  });
}
if ($('stopExpand')) $('stopExpand').onclick = () => { if (expandAbort) expandAbort.abort(); };

async function loadSamplers() {
  try {
    const data = await api('/api/samplers');
    if ($('sampler') && Array.isArray(data.samplers)) {
      $('sampler').replaceChildren();
      for (const s of data.samplers) {
        const o = document.createElement('option');
        o.value = s.id; o.textContent = s.label;
        $('sampler').append(o);
      }
    }
    if ($('scheduler') && Array.isArray(data.schedulers)) {
      $('scheduler').replaceChildren();
      for (const s of data.schedulers) {
        const o = document.createElement('option');
        o.value = s.id; o.textContent = s.label;
        $('scheduler').append(o);
      }
    }
  } catch (error) { /* ignore if backend older */ }
}

(async () => {
  await loadSamplers();
  try {
    const l = await api('/api/lora');
    const dl = $('loraList');
    dl.replaceChildren();
    for (const n of l.items) { const o = document.createElement('option'); o.value = n; dl.append(o); }
  } catch (error) { /* LoRA 清单拉不到不阻塞界面 */ }
})();
pollSys();
setInterval(pollSys, 5000);
let layoutSave = null;
let layoutSaveQueue = Promise.resolve();
window.mossLayout.onchange = () => {
  clearTimeout(layoutSave);
  if (!cid) return;
  const target = cid;
  layoutSave = setTimeout(() => {
    if (target !== cid) return;
    const snapshot = window.mossLayout.snapshot();
    layoutSaveQueue = layoutSaveQueue.catch(() => {}).then(() => api(`/api/conversations/${target}`, {method: 'PATCH', body: JSON.stringify({layout: snapshot})}))
      .catch(error => { $('layoutStatus').textContent = '保存失败：' + error.message; });
  }, 900);
};
function status(id, message) { const el = $(id); if (el) el.textContent = message; }
async function list() {
  const {items} = await api('/api/conversations');
  const current = items.find(item => item.id === cid);
  if (current) currentTitle = current.title;
  $('conversations').replaceChildren();
  for (const item of items) {
    const row = document.createElement('div'); row.className = 'conversationRow';
    const button = document.createElement('button');
    button.className = 'conversation' + (item.id === cid ? ' selected' : '');
    button.textContent = item.title;
    button.onclick = async () => { try { await savePrompt(); await load(item.id); } catch (error) { showError(error); } };
    const remove = document.createElement('button');
    remove.className = 'conversationDelete'; remove.textContent = '×';
    remove.title = '删除工作簇'; remove.setAttribute('aria-label', '删除工作簇：' + item.title);
    remove.onclick = async () => {
      if (!confirm(`将永久删除工作簇“${item.title}”和其中未锁定的画作，不可恢复。确定？`)) return;
      remove.disabled = true;
      try {
        await window.mossWorkspace.beforeDelete(item.id);
        await api(`/api/works/${item.id}`, {method: 'DELETE'});
        await window.mossWorkspace.deleted(item.id);
      } catch (error) { showError(error); remove.disabled = false; }
    };
    row.append(button, remove); $('conversations').append(row);
  }
}
function showError(error) {
  const message = error.message || String(error);
  setExpandStatus(message, true);
  status('mediaStatus', message);
}
async function load(id) {
  clearTimeout(layoutSave);
  await window.mossStudio?.flush();
  const data = await api(`/api/conversations/${id}`);
  cid = id;
  currentTitle = data.title;
  localStorage.setItem('moss-conversation', id);
  $('prompt').value = data.prompt;
  window.mossLayout.load(data.layout);
  window.mossStudio?.load(data.terms);
  result = null; $('preview').hidden = true; $('preview').removeAttribute('src'); $('resultActions').hidden = true;
  await list();
}
async function create() {
  const data = await post('/api/conversations', {title: '新画作'});
  await load(data.id);
}
async function savePrompt() {
  clearTimeout(layoutSave);
  await layoutSaveQueue;
  await window.mossStudio?.flush();
  if (!cid) await create();
  return api(`/api/conversations/${cid}`, {method: 'PATCH', body: JSON.stringify({prompt: $('prompt').value, layout: window.mossLayout.snapshot(), ...(window.mossStudio ? {terms: window.mossStudio.snapshot()} : {})})});
}
if ($('webSearchToggle')) {
  $('webSearchToggle').checked = localStorage.getItem('moss-web-search') === '1';
  $('webSearchToggle').onchange = () => {
    localStorage.setItem('moss-web-search', $('webSearchToggle').checked ? '1' : '0');
  };
}
async function runExpand() {
  if (busy) return;
  const draft = $('prompt').value.trim();
  const instruction = $('expandInstruction')?.value.trim() || '';
  if (expandMode === 'edit') {
    if (!draft) {
      setExpandStatus('请先在上方提示词框输入或保留待微调的内容', true);
      $('prompt').focus();
      return;
    }
    if (!instruction) {
      setExpandStatus('请先在微调指令框填写修改要求（例如：换衣服、改发色、换背景）', true);
      $('expandInstruction')?.focus();
      return;
    }
  } else if (!draft && !instruction) {
    setExpandStatus('请先输入画面描述或补充要求', true);
    return;
  }
  busy = true;
  expandAbort = new AbortController();
  $('expandPrompt').disabled = true;
  if ($('runExpand')) $('runExpand').disabled = true;
  if ($('stopExpand')) $('stopExpand').hidden = false;
  const modeLabel = expandMode === 'edit' ? '指令微调' : '自定义方向推演';
  setExpandStatus(`${modeLabel}中…`);
  if ($('customThoughtBox')) {
    $('customThoughtBox').hidden = true;
    $('customThoughtBox').open = false;
  }
  if ($('customThoughtText')) $('customThoughtText').textContent = '';
  const original = $('prompt').value;
  try {
    await savePrompt();
    const current = cid;
    if (original.trim()) pushPromptHistory(original);
    let webSourcesCount = 0;
    const webSearch = Boolean($('webSearchToggle') && $('webSearchToggle').checked);
    setExpandStatus(webSearch ? '🌐 联网检索并准备扩写…' : '');
    const resp = await fetch('/api/expand_stream', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      signal: expandAbort.signal,
      body: JSON.stringify({
        conversation_id: current,
        mode: expandMode,
        draft,
        instruction,
        web_search: webSearch,
        terms: window.mossStudio ? window.mossStudio.snapshot() : {},
      }),
    });
    if (!resp.ok) {
      const errText = await resp.text();
      let errMsg = `HTTP ${resp.status}`;
      try { errMsg = JSON.parse(errText).error || errMsg; } catch {}
      throw new Error(errMsg);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buf = '', acc = '', gotOutput = false;
    const handleSsePart = part => {
      const line = part.trim();
      if (!line.startsWith('data:')) return;
      let payload = null;
      try { payload = JSON.parse(line.slice(5).trim()); } catch { return; }
      if (payload.error) throw new Error(payload.error);
      if (payload.stage === 'searching') {
        const qTxt = payload.queries && payload.queries.length ? `: ${payload.queries.join(' / ')}` : '';
        setExpandStatus(`🌐 联网检索中${qTxt}…`);
      } else if (payload.stage === 'thinking') {
        setExpandStatus(`按自定义方向推演中…（已思考 ${payload.thought_chars || 0} 字，不写入提示词）`);
      } else if (payload.stage === 'writing') {
        setExpandStatus('推演完成，正在输出纯提示词…');
      }
      if (payload.chunk) {
        acc += payload.chunk;
        gotOutput = true;
        if (cid === current) $('prompt').value = acc;
      }
      if (payload.done) {
        if (Array.isArray(payload.web_sources)) webSourcesCount = payload.web_sources.length;
        if (payload.prompt) {
          gotOutput = true;
          if (cid === current) $('prompt').value = payload.prompt;
        }
        if (payload.thought && $('customThoughtBox') && $('customThoughtText')) {
          $('customThoughtText').textContent = payload.thought;
          $('customThoughtBox').open = false;
          $('customThoughtBox').hidden = false;
        }
      }
    };
    while (true) {
      const {value, done} = await reader.read();
      if (done) {
        buf += decoder.decode();
        if (buf.trim()) handleSsePart(buf);
        break;
      }
      buf += decoder.decode(value, {stream: true});
      const parts = buf.split('\n\n');
      buf = parts.pop();
      for (const part of parts) handleSsePart(part);
    }
    if (!gotOutput && !$('prompt').value.trim()) {
      $('prompt').value = original;
    }
    if (cid === current) {
      if (original.trim()) window.mossStudio?.captureOriginalOnce(original);
      await savePrompt();
    }
    const srcNote = webSourcesCount > 0 ? `（参考 ${webSourcesCount} 条联网结果）` : '';
    if (expandMode === 'edit') {
      if ($('expandInstruction')) $('expandInstruction').value = '';
      const shortInst = instruction.length > 40 ? instruction.slice(0, 40) + '…' : instruction;
      setExpandStatus(`指令微调已完成：${shortInst}${srcNote}`);
    } else if (expandMode === 'custom') {
      setExpandStatus(`自定义方向扩写已完成（思考过程已自动剥离）${srcNote}。`);
    } else {
      setExpandStatus('提示词已就绪，可继续微调或直接生图。');
    }
  } catch (error) {
    if (error.name === 'AbortError') {
      setExpandStatus('已停止扩写，保留当前内容。');
      if (!$('prompt').value.trim()) $('prompt').value = original;
    } else {
      if (!$('prompt').value.trim()) $('prompt').value = original;
      setExpandStatus(error.message || String(error), true);
    }
  } finally {
    busy = false;
    expandAbort = null;
    $('expandPrompt').disabled = false;
    if ($('runExpand')) $('runExpand').disabled = false;
    if ($('stopExpand')) $('stopExpand').hidden = true;
  }
}
function showResult(name, folder = 'renders') {
  result = name;
  $('preview').src = `/api/gallery/${name.replace('.png', '')}/thumbnail`;
  $('preview').classList.add('resultThumbnail');
  $('preview').onclick = () => window.mossMedia.openImage(name.replace('.png', '')).catch(showError);
  $('preview').hidden = false;
  $('resultActions').hidden = false;
  $('download').href = `/api/images/${folder}/${name}`;
}
const stages = {queued:'排队中',loading_text:'加载文本编码器',encoding:'编码提示词',encoded:'预填充已保存',loading_dit:'加载绘图模型',sampling:'正在采样',decoding:'解码图像',finished:'整理结果',complete:'完成'};
async function poll() {
  if (!active) return;
  try {
    const job = await api(`/api/jobs/${active}`);
    status('genStatus', `${stages[job.stage] || job.stage} · seed ${job.seed}${job.stage === 'sampling' ? ` · ${job.step || 0}/${job.total}` : ''}${job.cache_hit ? ' · 复用预填充' : ''}`);
    $('progress').value = job.stage === 'sampling' ? 15 + 75 * (job.step || 0) / job.total : job.status === 'complete' ? 100 : 5;
    if (job.status === 'running') { setTimeout(poll, 1800); return; }
    if (job.status === 'complete') { showResult(job.image); await window.mossMedia?.refresh(); }
    else status('genStatus', job.error || job.status);
    active = null;
    localStorage.removeItem('moss-job');
    $('generate').disabled = false;
    $('cancel').disabled = true;
  } catch (error) { status('genStatus', `连接中断，正在重连：${error.message}`); setTimeout(poll, 5000); }
}
$('generate').onclick = async () => {
  $('generate').disabled = true;
  try {
    await savePrompt();
    const body = {conversation_id: cid, slg: $('slg').checked};
    if ($('sampler')) body.sampler = $('sampler').value || 'auto';
    if ($('scheduler')) body.scheduler = $('scheduler').value || 'auto';
    if (window.mossStudio) body.terms = window.mossStudio.snapshot();
    for (const key of ['prompt','negative']) body[key] = $(key).value;
    for (const key of ['width','height','seed','steps','cfg','shift']) body[key] = Number($(key).value);
    if (window.mossLayout.enabled()) body.layout = window.mossLayout.snapshot();
    const job = await post('/api/generate', body);
    active = job.id;
    localStorage.setItem('moss-job', active);
    $('log').href = `/api/jobs/${active}/log`;
    $('log').hidden = false;
    $('cancel').disabled = false;
    poll();
  } catch (error) { status('genStatus', error.message); $('generate').disabled = false; }
};
$('cancel').onclick = async () => { try { if (active) await post(`/api/jobs/${active}/cancel`, {}); } catch (error) { status('genStatus', error.message); } };
$('expandPrompt').onclick = () => runExpand();
if ($('runExpand')) $('runExpand').onclick = () => runExpand();
$('settings').onclick = async () => {
  try {
    const cfg = await api('/api/config'), health = await api('/api/health');
    $('baseUrl').value = cfg.base_url; setModels([cfg.model, 'deepseek-flash'], cfg.model); $('key').value = '';
    $('settingsStatus').textContent = /(^|[^a-z0-9])pro([^a-z0-9]|$)/i.test(cfg.model) ? '原模型为 Pro，请选择非 Pro 模型后保存。' : '';
    $('key').placeholder = cfg.has_api_key ? '已保存；留空保持原有 key' : '填写 API key';
    $('teCpuResident').checked = Boolean(cfg.te_cpu_resident);
    $('ditResident').checked = Boolean(cfg.dit_resident);
    $('breakPrompt').value = cfg.break_prompt || '';
    defaultCustomThinking = cfg.default_custom_thinking || '';
    if ($('customThinking')) $('customThinking').value = cfg.custom_thinking_prompt || defaultCustomThinking;
    $('animeQuality').value = cfg.anime_quality || '';
    $('animeNegative').value = cfg.anime_negative || '';
    applyAnime(Boolean(cfg.anime_terms));
    try {
      const scan = await api('/api/scan/dit');
      const cur = (cfg.models || {}).dit || '';
      $('ditPick').replaceChildren();
      const auto = document.createElement('option');
      auto.value = ''; auto.textContent = '出厂默认';
      auto.title = scan.default || '未设置';
      $('ditPick').append(auto);
      for (const m of scan.items) {
        const o = document.createElement('option');
        o.value = m.path;
        const name = m.name.replace(/\.safetensors$/i, '');
        o.textContent = (name.length > 38 ? name.slice(0, 35) + '…' : name) + ' · ' + m.size_mb + 'MB';
        o.title = m.path;
        $('ditPick').append(o);
      }
      $('ditPick').value = cur;
    } catch (error) { $('ditPick').replaceChildren(); }
    $('teStatus').textContent = health.te.running ? `TE 已常驻 CPU · PID ${health.te.pid}` : 'TE 未驻留；开启后在下一次未命中预填充的任务中加载。';
    $('dialog').showModal();
  } catch (error) { showError(error); }
};
function setModels(models, selected) {
  $('model').replaceChildren();
  for (const name of [...new Set(models)].filter(name => name && !/(^|[^a-z0-9])pro([^a-z0-9]|$)/i.test(name))) {
    const option = document.createElement('option'); option.value = option.textContent = name;
    $('model').append(option);
  }
  if ([...$('model').options].some(option => option.value === selected)) $('model').value = selected;
}
$('deepseekPreset').onclick = () => {
  if ($('baseUrl').value.replace(/\/$/, '') !== 'https://api.deepseek.com/v1') $('key').value = '';
  $('baseUrl').value = 'https://api.deepseek.com/v1'; setModels(['deepseek-flash'], 'deepseek-flash');
  $('settingsStatus').textContent = '请填写 DeepSeek key，再获取可用模型；预设为 Flash，排除 Pro。';
};
$('fetchModels').onclick = async () => {
  $('fetchModels').disabled = true; $('settingsStatus').textContent = '正在验证接口并获取非 Pro 模型…';
  try {
    const data = await post('/api/models', {base_url: $('baseUrl').value, api_key: $('key').value.trim()});
    setModels(data.items, $('model').value);
    $('settingsStatus').textContent = `接口验证成功，${data.items.length} 个非 Pro 模型；选择后点击保存。`;
  } catch (error) { $('settingsStatus').textContent = error.message; }
  finally { $('fetchModels').disabled = false; }
};
$('closeSettings').onclick = () => $('dialog').close();
if ($('resetCustomThinking')) {
  $('resetCustomThinking').onclick = () => {
    if ($('customThinking')) $('customThinking').value = defaultCustomThinking;
    $('settingsStatus').textContent = '已恢复默认思考方向，点击「保存」生效。';
  };
}
$('saveSettings').onclick = async () => {
  try {
    const cfg = {base_url:$('baseUrl').value, model:$('model').value,
                 te_cpu_resident:$('teCpuResident').checked,
                 dit_resident:$('ditResident').checked,
                 custom_thinking_prompt:$('customThinking') ? $('customThinking').value.trim() : '',
                 break_prompt:$('breakPrompt').value.trim(),
                 anime_quality:$('animeQuality').value.trim(),
                 anime_negative:$('animeNegative').value.trim()};
    if ($('key').value.trim()) cfg.api_key = $('key').value.trim();
    await post('/api/config', cfg);
    await post('/api/model_pick', {dit: $('ditPick').value});
    await refreshDit();
    $('key').value = ''; $('dialog').close();
  } catch (error) { status('settingsStatus', error.message); }
};
$('releaseTe').onclick = async () => {
  try { await post('/api/te/release', {}); $('teStatus').textContent = 'TE 内存已释放；开关保持不变。'; }
  catch (error) { status('settingsStatus', error.message); }
};
window.mossWorkspace = {
  create: async () => { await savePrompt(); await create(); },
  save: savePrompt,
  refresh: list,
  current: () => ({id: cid, title: currentTitle}),
  open: async id => { await savePrompt(); await load(id); },
  beforeDelete: async id => { if (cid === id) { await savePrompt(); clearTimeout(layoutSave); } },
  deleted: async id => {
    if (cid === id) {
      cid = null; localStorage.removeItem('moss-conversation');
      const {items} = await api('/api/conversations');
      if (items.length) await load(items[0].id); else await create();
    }
    else await list();
  },
  imageDeleted: name => {
    if (result === name) { result = null; $('preview').hidden = true; $('preview').removeAttribute('src'); $('resultActions').hidden = true; }
  },
  use: async item => {
    await savePrompt();
    if (item.conversation_id) await load(item.conversation_id); else await create();
    for (const key of ['negative', 'width', 'height', 'seed', 'steps', 'cfg', 'shift', 'sampler', 'scheduler']) if (item.case[key] !== undefined && $(key)) $(key).value = item.case[key];
    if (!item.case.layout) $('prompt').value = item.case.prompt_pure || item.case.base_prompt || item.case.prompt;
    window.mossStudio?.load(item.case.terms);
    window.mossLayout.load(item.case.layout);
    $('slg').checked = item.case.slg;
    showResult(item.name, item.locked ? 'keeps' : 'renders');
    await savePrompt();
  }
};
function applyAccel(on, hint) {
  const mossquid = !on && samplingProfile === 'mossquid';
  $('accelToggle').checked = on;
  for (const id of ['steps', 'cfg', 'slg']) {
    $(id).disabled = on;
    $(id).title = on ? '加速档：由服务端强制 4 步 / CFG 1' : '';
  }
  if (mossquid) {
    if (priorCfg === null) priorCfg = $('cfg').value;
    $('cfg').value = '2.5';
    $('cfg').disabled = true;
    $('cfg').title = 'MOSSquid 作者推荐预设';
    if (Number($('steps').value) < 25) $('steps').value = '25';
  } else if (priorCfg !== null) {
    $('cfg').value = priorCfg;
    priorCfg = null;
  }
  $('steps').min = mossquid ? '25' : '1';
  $('accelHint').textContent = hint || (on
    ? '已开启 · 服务端强制 4 步（定制 sigmas）/ CFG 1，摸底后记得关'
    : mossquid ? 'MOSSquid 质量档 · ER SDE / SGM Uniform · 至少 25 步 / CFG 2.5'
    : '开启后服务端强制 4 步（eDMD+LADD 定制 sigmas）/ CFG 1，适合快速出图与构图摸底，即点即生效');
}
$('accelToggle').onchange = async () => {
  const want = $('accelToggle').checked;
  try {
    await post('/api/config', {accel: want});
    applyAccel(want);
  } catch (error) {
    applyAccel(!want, error.message);
  }
};
function applyAnime(on, hint) {
  $('animeTerms').checked = on;
  $('animeHint').textContent = hint || (on
    ? '已开启 · 质量词前置 + 负面整串替换（词表在「设置」里改）'
    : '正面前置质量词 + 负面词整串替换，配二次元底座开启');
}
$('animeTerms').onchange = async () => {
  const want = $('animeTerms').checked;
  try {
    await post('/api/config', {anime_terms: want});
    applyAnime(want);
  } catch (error) {
    applyAnime(!want, error.message);
  }
};
(async () => {
  try {
    const health = await api('/api/health');
    const modelPath = health.models?.dit?.path || '';
    const modelLabel = /_sft_/i.test(modelPath) ? 'MOSS SFT' : /_base_/i.test(modelPath) ? 'MOSS Base' : 'MOSS';
    status('health', health.ok ? `${modelLabel} · 模型就绪` : '模型缺失，请检查服务配置');
    try { const cfg0 = await api('/api/config'); applyAccel(Boolean(cfg0.accel)); applyAnime(Boolean(cfg0.anime_terms)); } catch (error) { /* 开关回退为服务端实际值，下次交互再同步 */ }
    if (cid) { try { await load(cid); } catch { await create(); } } else await create();
    active = health.active || localStorage.getItem('moss-job');
    if (active) { $('generate').disabled = true; $('cancel').disabled = false; $('log').href = `/api/jobs/${active}/log`; $('log').hidden = false; poll(); }
  } catch (error) { showError(error); }
})();
