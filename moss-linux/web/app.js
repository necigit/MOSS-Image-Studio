const $ = id => document.getElementById(id);
let cid = localStorage.getItem('moss-conversation'), result = null, active = null, busy = false;
let currentTitle = '当前画册';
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
applyTheme(localStorage.getItem('moss-theme') || 'light');
if ($('btnTheme')) $('btnTheme').onclick = () => applyTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light');

const EXPAND_MODE_META = {
  story: {runBtn:'导演扩写', placeholder:'补充要求（可选），如侧逆光、近景'},
  custom: {
    runBtn: '🧭 定向扩写',
    placeholder: '补充方向（可选），回车执行',
  },
  edit: {
    runBtn: '✎ 微调',
    placeholder: '必填，如「只改成雨夜」',
  },
};

function setExpandStatus(message, isError = false) {
  const el = $('expandStatus');
  if (el) {
    el.textContent = message;
    el.classList.toggle('is-error', Boolean(isError && message));
  }
}

const defaultPromptHint = $('prompt').placeholder;
function syncExpandModeUI(focusInput = false) {
  $('prompt').placeholder = expandMode === 'story'
    ? '写一句画面构想或背景故事，让导演安排构图、光影和动作…' : defaultPromptHint;
  const meta = EXPAND_MODE_META[expandMode] || EXPAND_MODE_META.custom;
  document.querySelectorAll('#expandModes .mode-pill').forEach(b => {
    const active = b.dataset.mode === expandMode;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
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
    window.mossStudio.setLoras(l);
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
  const button=$('currentAlbum');
  button.textContent=current ? currentTitle : '临时画册';
  button.title=current ? '打开画册 · '+currentTitle : '打开临时画册';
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
  if(data.temporary)localStorage.removeItem('moss-conversation');
  else localStorage.setItem('moss-conversation', id);
  $('prompt').value = data.prompt;
  window.mossLayout.load(data.layout);
  window.mossStudio?.load(data.terms);
  if (data.draft?.story && data.prompt === data.draft.caption)
    window.mossStudio?.restoreOriginalCache(data.draft.story);
  result = null; $('preview').hidden = true; $('preview').removeAttribute('src'); $('resultActions').hidden = true;
  await list();
}
async function create() {
  const data = await post('/api/conversations', {title: '新画册'});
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

const visionSlots = [null, null];
let pendingVisionSlot = -1;
let visionEnabled = localStorage.getItem('moss-vision-enabled') !== '0';
let visionAssetsCache = [];

function syncVisionSwitchUI() {
  if ($('visionEnabled')) $('visionEnabled').checked = visionEnabled;
  if ($('expandVisionBar')) $('expandVisionBar').classList.toggle('vision-off', !visionEnabled);
  const badge = $('visionCountBadge');
  if (badge) {
    const filled = visionSlots.filter(Boolean).length;
    badge.title = visionEnabled
      ? `已载入 ${filled}/2 张参考图（扩写时发送识图）`
      : '识图开关已关闭：保留槽位图片，暂不发送识图';
  }
}

function setVisionAssetStatus(message, isWarn = false) {
  const el = $('visionAssetStatus');
  if (el) {
    el.textContent = message || '';
    el.classList.toggle('is-warn', Boolean(isWarn && message));
  }
}

function compressVisionImage(file, maxSide = 1024, quality = 0.85) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      try {
        let {naturalWidth: w, naturalHeight: h} = img;
        if (!w || !h) throw new Error('无效图片尺寸');
        const scale = Math.min(1, maxSide / Math.max(w, h));
        const tw = Math.max(1, Math.round(w * scale));
        const th = Math.max(1, Math.round(h * scale));
        const canvas = document.createElement('canvas');
        canvas.width = tw;
        canvas.height = th;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, tw, th);
        ctx.drawImage(img, 0, 0, tw, th);
        resolve(canvas.toDataURL('image/jpeg', quality));
      } catch (err) {
        reject(err);
      } finally {
        URL.revokeObjectURL(url);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error('无法解析所选图片'));
    };
    img.src = url;
  });
}

function renderVisionSlots() {
  const container = $('visionSlots');
  if (!container) return;
  const nodes = container.querySelectorAll('.vision-slot');
  nodes.forEach((slotEl, idx) => {
    const item = visionSlots[idx];
    slotEl.replaceChildren();
    slotEl.classList.toggle('empty', !item);
    slotEl.classList.toggle('filled', Boolean(item));
    if (!item) {
      const addBtn = document.createElement('button');
      addBtn.type = 'button';
      addBtn.className = 'vision-add-btn';
      addBtn.textContent = `+ 参考图 ${idx + 1}`;
      addBtn.onclick = () => {
        pendingVisionSlot = idx;
        if ($('visionFileInput')) $('visionFileInput').click();
      };
      slotEl.append(addBtn);
    } else {
      const thumb = document.createElement('img');
      thumb.className = 'vision-thumb';
      thumb.src = item.previewUrl || item.dataUrl;
      thumb.alt = `参考图 ${idx + 1}`;
      thumb.title = '点击替换该参考图';
      thumb.onclick = () => {
        pendingVisionSlot = idx;
        if ($('visionFileInput')) $('visionFileInput').click();
      };

      const meta = document.createElement('div');
      meta.className = 'vision-meta';
      const top = document.createElement('div');
      top.className = 'vision-meta-top';
      const badge = document.createElement('span');
      badge.className = 'vision-badge';
      badge.textContent = `图${idx + 1}` + (item.name ? ` · ${item.name.slice(0, 14)}` : '');
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'vision-del';
      delBtn.textContent = '×';
      delBtn.title = `移除参考图 ${idx + 1}`;
      delBtn.onclick = () => {
        visionSlots[idx] = null;
        renderVisionSlots();
      };
      top.append(badge, delBtn);

      const noteInput = document.createElement('input');
      noteInput.type = 'text';
      noteInput.className = 'vision-note';
      noteInput.maxLength = 100;
      noteInput.placeholder = '参考内容';
      noteInput.setAttribute('aria-label', '参考图 ' + (idx + 1) + ' 的用途');
      noteInput.value = item.note || '';
      noteInput.oninput = () => {
        if (visionSlots[idx]) visionSlots[idx].note = noteInput.value;
      };

      meta.append(top, noteInput);
      slotEl.append(thumb, meta);
    }
  });
  const filledCount = visionSlots.filter(Boolean).length;
  if ($('visionClearAll')) $('visionClearAll').hidden = filledCount === 0;
  if ($('visionCountBadge')) {
    $('visionCountBadge').textContent = `${filledCount}/2`;
    $('visionCountBadge').classList.toggle('has-img', filledCount > 0);
  }
  syncVisionSwitchUI();
  if ($('visionAssetModal')?.open) renderVisionAssetGrid();
}

function formatAssetBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function renderVisionAssetGrid() {
  const grid = $('visionAssetGrid');
  if (!grid) return;
  grid.replaceChildren();
  if ($('visionAssetEmpty')) $('visionAssetEmpty').hidden = visionAssetsCache.length > 0;
  for (const asset of visionAssetsCache) {
    const card = document.createElement('div');
    card.className = 'vision-asset-card';

    const wrap = document.createElement('div');
    wrap.className = 'vision-asset-thumb-wrap';
    wrap.title = anchorSink ? '引用到当前区域' : '点击引用到识图槽（默认图1 → 图2）';
    wrap.onclick = () => quoteAssetToSlot(asset);

    const img = document.createElement('img');
    img.className = 'vision-asset-thumb';
    img.src = asset.url;
    img.alt = asset.name;
    img.loading = 'lazy';
    wrap.append(img);

    const mountedSlots = [];
    if (!anchorSink && visionSlots[0]?.assetName === asset.name) mountedSlots.push('图1');
    if (!anchorSink && visionSlots[1]?.assetName === asset.name) mountedSlots.push('图2');
    if (mountedSlots.length) {
      const tag = document.createElement('span');
      tag.className = 'vision-asset-slot-tag';
      tag.textContent = mountedSlots.join('+');
      wrap.append(tag);
    }

    const info = document.createElement('div');
    info.className = 'vision-asset-info';
    info.textContent = `${asset.name} · ${formatAssetBytes(asset.size)}`;
    info.title = asset.name;

    const foot = document.createElement('div');
    foot.className = 'vision-asset-foot';
    const useBtn = document.createElement('button');
    useBtn.type = 'button';
    useBtn.className = 'vision-asset-use';
    useBtn.textContent = '＋ 引用';
    useBtn.onclick = () => quoteAssetToSlot(asset);

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'vision-asset-del';
    delBtn.textContent = '删除';
    delBtn.onclick = () => deleteVisionAsset(asset);

    foot.append(useBtn, delBtn);
    card.append(wrap, info, foot);
    grid.append(card);
  }
}

let anchorSink = null;
window.mossAnchors = {
  async save(file) {
    const data_url = await compressVisionImage(file);
    const res = await post('/api/vision/assets',{data_url});
    if(!res.items?.[0]) throw new Error('图片保存失败');
    return res.items[0];
  },
  choose(sink) {anchorSink=sink;openVisionAssetModal();}
};
$('visionAssetModal').addEventListener('close',()=>{anchorSink=null;});
function quoteAssetToSlot(asset) {
  if(anchorSink){anchorSink(asset);anchorSink=null;$('visionAssetModal').close();return;}
  let slotIdx = -1;
  if (!visionSlots[0]) slotIdx = 0;
  else if (!visionSlots[1]) slotIdx = 1;
  else {
    const warn = '⚠️ 识图槽位已满（图1/图2 均已占用），请先移除其一后再引用！';
    setVisionAssetStatus(warn, true);
    setExpandStatus(warn, true);
    return;
  }
  visionSlots[slotIdx] = {
    assetName: asset.name,
    previewUrl: asset.url,
    dataUrl: '',
    note: '',
    name: asset.name,
  };
  if ($('expandVisionBar')) $('expandVisionBar').open = true;
  renderVisionSlots();
  const msg = slotIdx === 0
    ? `已引用 ${asset.name} 到参考图 1`
    : `参考图 1 已占用，已将 ${asset.name} 引用到参考图 2`;
  setVisionAssetStatus(msg, false);
  if (!busy) setExpandStatus(msg);
}

async function deleteVisionAsset(asset) {
  if (!confirm(`确定从资产库永久删除「${asset.name}」？`)) return;
  try {
    const res = await api(`/api/vision/assets/${encodeURIComponent(asset.name)}`, {method: 'DELETE'});
    for (let i = 0; i < 2; i++) {
      if (visionSlots[i]?.assetName === asset.name) visionSlots[i] = null;
    }
    visionAssetsCache = Array.isArray(res.assets)
      ? res.assets
      : visionAssetsCache.filter(a => a.name !== asset.name);
    renderVisionSlots();
    renderVisionAssetGrid();
    setVisionAssetStatus(`已从资产库删除：${asset.name}`, false);
  } catch (error) {
    setVisionAssetStatus(error.message || String(error), true);
  }
}

async function refreshVisionAssets() {
  const res = await api('/api/vision/assets');
  visionAssetsCache = Array.isArray(res.items) ? res.items : [];
  renderVisionAssetGrid();
}

async function openVisionAssetModal() {
  if (!$('visionAssetModal')) return;
  setVisionAssetStatus('加载资产库…', false);
  $('visionAssetModal').showModal();
  try {
    await refreshVisionAssets();
    setVisionAssetStatus(`共 ${visionAssetsCache.length} 张参考图`, false);
  } catch (error) {
    setVisionAssetStatus(error.message || String(error), true);
  }
}

async function setVisionFiles(fileList, targetSlot = -1) {
  const files = [...(fileList || [])].filter(f => f && (!f.type || f.type.startsWith('image/')));
  if (!files.length) return;
  let nextSlot = targetSlot;
  let lastAssigned = -1;
  for (const file of files.slice(0, 2)) {
    let slotIdx = nextSlot;
    if (slotIdx < 0 || slotIdx > 1) {
      slotIdx = visionSlots[0] ? 1 : 0;
    }
    const dataUrl = await compressVisionImage(file);
    let saved = null;
    try {
      const res = await post('/api/vision/assets', {data_url: dataUrl});
      saved = (res.items || [])[0] || null;
      if (Array.isArray(res.assets)) visionAssetsCache = res.assets;
    } catch (error) { /* 落盘失败时保留本地 Base64 兜底 */ }
    visionSlots[slotIdx] = {
      assetName: saved?.name || '',
      previewUrl: saved?.url || dataUrl,
      dataUrl,
      note: visionSlots[slotIdx]?.note || '',
      name: file.name || saved?.name || '',
    };
    lastAssigned = slotIdx + 1;
    nextSlot = slotIdx === 0 ? 1 : -1;
  }
  if (lastAssigned > 0 && $('expandVisionBar')) $('expandVisionBar').open = true;
  renderVisionSlots();
  if (lastAssigned > 0 && !busy) {
    setExpandStatus(
      visionEnabled
        ? `已载入参考图 ${lastAssigned} 并存入资产库（点击扩写生效）`
        : `已载入参考图 ${lastAssigned} 并存入资产库（当前识图开关已关闭）`,
    );
  }
}

if ($('visionSlots')) {
  syncVisionSwitchUI();
  renderVisionSlots();
  $('visionSwitchWrap')?.addEventListener('click', e => e.stopPropagation());
  $('visionEnabled')?.addEventListener('click', e => e.stopPropagation());
  $('visionEnabled')?.addEventListener('change', () => {
    visionEnabled = Boolean($('visionEnabled').checked);
    localStorage.setItem('moss-vision-enabled', visionEnabled ? '1' : '0');
    syncVisionSwitchUI();
    if (!busy) {
      setExpandStatus(visionEnabled ? '已开启扩写识图' : '已关闭扩写识图（参考图保留在槽位，不会发送）');
    }
  });
  $('visionLibBtn')?.addEventListener('click', e => {
    e.preventDefault();
    e.stopPropagation();
    openVisionAssetModal();
  });
  $('visionAssetClose')?.addEventListener('click', () => $('visionAssetModal')?.close());
  $('visionAssetModal')?.addEventListener('click', e => {
    if (e.target === $('visionAssetModal')) $('visionAssetModal').close();
  });
  $('visionAssetUploadBtn')?.addEventListener('click', () => $('visionAssetUploadInput')?.click());
  $('visionAssetUploadInput')?.addEventListener('change', async e => {
    const files = [...(e.target.files || [])].filter(f => f && (!f.type || f.type.startsWith('image/'))).slice(0, 10);
    if (!files.length) return;
    setVisionAssetStatus(`正在压缩并入库 ${files.length} 张图片…`, false);
    try {
      const images = [];
      for (const f of files) images.push({data_url: await compressVisionImage(f)});
      const res = await post('/api/vision/assets', {images});
      visionAssetsCache = Array.isArray(res.assets) ? res.assets : visionAssetsCache;
      renderVisionAssetGrid();
      setVisionAssetStatus(`已成功入库 ${(res.items || []).length} 张参考图`, false);
    } catch (error) {
      setVisionAssetStatus(error.message || String(error), true);
    } finally {
      e.target.value = '';
    }
  });
  $('visionFileInput')?.addEventListener('change', async e => {
    const picked = e.target.files;
    const slot = pendingVisionSlot;
    pendingVisionSlot = -1;
    try {
      await setVisionFiles(picked, picked && picked.length > 1 ? 0 : slot);
    } catch (error) {
      setExpandStatus(error.message || String(error), true);
    } finally {
      e.target.value = '';
    }
  });
  $('visionClearAll')?.addEventListener('click', e => {
    e.preventDefault();
    e.stopPropagation();
    visionSlots[0] = null;
    visionSlots[1] = null;
    renderVisionSlots();
    setExpandStatus('');
  });
  $('expandVisionBar')?.addEventListener('dragover', e => {
    e.preventDefault();
    $('expandVisionBar').classList.add('dragover');
  });
  $('expandVisionBar')?.addEventListener('dragleave', e => {
    if (!$('expandVisionBar').contains(e.relatedTarget)) {
      $('expandVisionBar').classList.remove('dragover');
    }
  });
  $('expandVisionBar')?.addEventListener('drop', async e => {
    if (e.target.closest('.vision-slot')) return;
    e.preventDefault();
    $('expandVisionBar').classList.remove('dragover');
    try {
      await setVisionFiles(e.dataTransfer?.files, -1);
    } catch (error) {
      setExpandStatus(error.message || String(error), true);
    }
  });
  $('visionSlots').querySelectorAll('.vision-slot').forEach((slotEl, idx) => {
    slotEl.addEventListener('dragover', e => {
      e.preventDefault();
      e.stopPropagation();
      slotEl.classList.add('dragover');
    });
    slotEl.addEventListener('dragleave', () => slotEl.classList.remove('dragover'));
    slotEl.addEventListener('drop', async e => {
      e.preventDefault();
      e.stopPropagation();
      slotEl.classList.remove('dragover');
      $('expandVisionBar')?.classList.remove('dragover');
      try {
        await setVisionFiles(e.dataTransfer?.files, idx);
      } catch (error) {
        setExpandStatus(error.message || String(error), true);
      }
    });
  });
  const handleVisionPaste = async e => {
    const items = [...(e.clipboardData?.items || [])];
    const imgFiles = items
      .filter(it => it.kind === 'file' && it.type.startsWith('image/'))
      .map(it => it.getAsFile())
      .filter(Boolean);
    if (!imgFiles.length) return;
    e.preventDefault();
    try {
      await setVisionFiles(imgFiles, -1);
    } catch (error) {
      setExpandStatus(error.message || String(error), true);
    }
  };
  $('prompt')?.addEventListener('paste', handleVisionPaste);
  $('expandInstruction')?.addEventListener('paste', handleVisionPaste);
  $('expandVisionBar')?.addEventListener('paste', handleVisionPaste);
}

async function runExpand() {
  if (busy) return;
  const mode = expandMode;
  const story = mode === 'story';
  let storyResult = null;
  const draft = $('prompt').value.trim();
  const instruction = $('expandInstruction')?.value.trim() || '';
  if (story && (!draft || [...draft].length>2000)) {
    setExpandStatus('请在上方输入 1–2000 字画面描述', true);
    $('prompt').focus();
    return;
  }
  const useVision = Boolean($('visionEnabled') ? $('visionEnabled').checked : visionEnabled);
  const refImages = useVision
    ? visionSlots.filter(Boolean).map(item => (
      item.assetName
        ? {asset_name: item.assetName, note: (item.note || '').trim()}
        : {data_url: item.dataUrl, note: (item.note || '').trim()}
    ))
    : [];
  if (mode === 'edit') {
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
  } else if (!draft && !instruction && !refImages.length) {
    setExpandStatus('请先输入画面描述、补充要求，或开启识图并上传参考图', true);
    return;
  }
  busy = true;
  expandAbort = new AbortController();
  if ($('runExpand')) $('runExpand').disabled = true;
  if ($('stopExpand')) $('stopExpand').hidden = false;
  const modeLabel = story ? '画面导演' : mode === 'edit' ? '指令微调' : '自定义方向推演';
  setExpandStatus(refImages.length ? `👁 正在识图（${refImages.length} 张）并${modeLabel}…` : `${modeLabel}中…`);
  if ($('customThoughtBox')) {
    $('customThoughtBox').hidden = true;
    $('customThoughtBox').open = false;
  }
  if ($('customThoughtText')) $('customThoughtText').textContent = '';
  const current = cid;
  const original = $('prompt').value;
  try {
    await savePrompt();
    if (current !== cid) return;
    if (original.trim()) pushPromptHistory(original);
    let webSourcesCount = 0;
    let visionUsedCount = 0;
    let visionFallback = false;
    const webSearch = Boolean($('webSearchToggle') && $('webSearchToggle').checked);
    setExpandStatus(
      refImages.length
        ? `👁 正在识图（${refImages.length} 张）并准备${webSearch ? '联网' : ''}扩写…`
        : (webSearch ? '🌐 联网检索并准备扩写…' : `${modeLabel}中…`),
    );
    const resp = await fetch('/api/expand_stream', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      signal: expandAbort.signal,
      body: JSON.stringify({
        conversation_id: current,
        mode,
        draft,
        instruction,
        web_search: webSearch,
        vision_enabled: useVision,
        ref_images: refImages,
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
    let buf = '', acc = '', gotOutput = false, webUnavailable = false;
    let edited = '';
    const handleSsePart = part => {
      const line = part.trim();
      if (!line.startsWith('data:')) return;
      let payload = null;
      try { payload = JSON.parse(line.slice(5).trim()); } catch { return; }
      if (payload.error) throw new Error(payload.error);
      if (story) {
        if (payload.message && current === cid) setExpandStatus(payload.message);
        if (payload.done) storyResult = payload;
        return;
      }
      if (payload.stage === 'fallback') {
        visionFallback = true;
        setExpandStatus('⚠️ ' + (payload.message || '识图已降级纯文本扩写'));
      } else if (payload.stage === 'searching') {
        const qTxt = payload.queries && payload.queries.length ? `: ${payload.queries.join(' / ')}` : '';
        setExpandStatus(`🌐 联网检索中${qTxt}…`);
      } else if (payload.stage === 'thinking') {
        setExpandStatus(`整理构图要点…`);
      } else if (payload.stage === 'writing') {
        setExpandStatus('正在写入提示词…');
      }
      // Autosave can run while streaming. Keep partial edits out of the draft.
      if (payload.chunk && mode === 'edit') {
        if (!gotOutput) setExpandStatus('正在微调画面描述…');
        gotOutput = true;
      } else if (payload.chunk) {
        acc += payload.chunk;
        gotOutput = true;
        if (cid === current) $('prompt').value = acc;
      }
      if (payload.done) {
        webUnavailable = Boolean(payload.web_unavailable);
        if (Array.isArray(payload.web_sources)) webSourcesCount = payload.web_sources.length;
        if (payload.vision_used) visionUsedCount = payload.vision_count || refImages.length;
        if (payload.vision_fallback) visionFallback = true;
        if (payload.prompt) {
          gotOutput = true;
          if (mode === 'edit') edited = payload.prompt;
          else if (cid === current) $('prompt').value = payload.prompt;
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
    if (cid !== current) return;
    if (story) {
      if (!storyResult?.prompt || expandAbort.signal.aborted) throw new Error('导演扩写未完整返回，已保留原文');
      if ($('prompt').value !== original || $('expandInstruction').value.trim() !== instruction)
        throw new Error('内容已修改，已保留当前输入');
      const {prompt,story_revision,thought,route,warnings,vision_count,web_sources,web_unavailable} = storyResult;
      const saved = await api('/api/conversations/'+current,{method:'PATCH',body:JSON.stringify({prompt,story_revision})});
      if (current !== cid) return;
      if ($('prompt').value !== original) {await savePrompt(); return;}
      window.mossStudio?.captureOriginal();
      $('prompt').value = saved.prompt;
      $('customThoughtText').textContent = thought;
      $('customThoughtBox').hidden = false;
      setExpandStatus(['导演扩写完成'+(route==='事后空景'?' · 空景':''),vision_count && '识图 '+vision_count+' 张',web_sources.length && '参考 '+web_sources.length+' 条',
                       web_unavailable && '当前接口未启用联网',...warnings].filter(Boolean).join(' · '));
      return;
    }
    if (mode === 'edit') {
      if (!edited.trim()) throw new Error('微调未完整返回，已保留原文。');
      if ($('prompt').value !== original) {
        await savePrompt();
        setExpandStatus('提示词已手动修改，本次微调未覆盖。');
        return;
      }
      $('prompt').value = edited;
    } else if (!gotOutput && !$('prompt').value.trim()) {
      $('prompt').value = original;
    }
    if (original.trim()) window.mossStudio?.captureOriginalOnce(original);
    await savePrompt();
    if (cid !== current) return;
    const visNote = visionUsedCount > 0 ? `（已识图 ${visionUsedCount} 张）` : (visionFallback ? '（⚠️ 识图已降级纯文本）' : '');
    const srcNote = webSourcesCount > 0 ? `（参考 ${webSourcesCount} 条联网结果）` : '';
    const extraNote = visNote + srcNote + (webUnavailable ? ' · 当前接口未启用联网' : '');
    if (mode === 'edit') {
      if ($('expandInstruction')?.value.trim() === instruction) $('expandInstruction').value = '';
      const shortInst = instruction.length > 40 ? instruction.slice(0, 40) + '…' : instruction;
      setExpandStatus(`指令微调已完成：${shortInst}${extraNote}`);
    } else if (mode === 'custom') {
      setExpandStatus(`定向扩写完成${extraNote}。`);
    } else {
      setExpandStatus(`提示词已就绪，可继续微调或直接生图${extraNote}。`);
    }
  } catch (error) {
    if (cid !== current) return;
    if (story) {
      setExpandStatus(error.name === 'AbortError' ? '已停止，原文保留' : error.message, error.name !== 'AbortError');
    } else if (mode === 'edit') {
      const stopped = error.name === 'AbortError';
      setExpandStatus(stopped ? '已停止微调，保留当前内容。' : error.message || String(error), !stopped);
    } else if (error.name === 'AbortError') {
      setExpandStatus('已停止扩写，保留当前内容。');
      if (!$('prompt').value.trim()) $('prompt').value = original;
    } else {
      if (cid === current) $('prompt').value = original;
      setExpandStatus(error.message || String(error), true);
    }
  } finally {
    busy = false;
    expandAbort = null;
    if ($('runExpand')) $('runExpand').disabled = false;
    if ($('stopExpand')) $('stopExpand').hidden = true;
  }
}
$('toPreview').onclick = () => document.querySelector('.output').scrollIntoView({block:'start'});
$('toPrompt').onclick = () => document.querySelector('.compose').scrollIntoView({block:'start'});
function showResult(name, folder = 'renders') {
  result = name;
  const imageUrl = '/api/images/' + folder + '/' + encodeURIComponent(name);
  $('preview').src = imageUrl;
  $('preview').classList.add('resultThumbnail');
  $('preview').onclick = () => window.mossMedia.openImage(name.replace('.png', '')).catch(showError);
  $('preview').hidden = false;
  $('resultActions').hidden = false;
  $('download').href = imageUrl;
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
    if (window.mossLayout.enabled()) {
      if (window.mossLayout.pending()) throw new Error('请等待画布任务完成');
      body.layout = window.mossLayout.snapshot();
    }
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
    $('teStatus').textContent = health.te.running
      ? 'TE 运行中 · ' + (health.te.device === 'cuda' ? 'GPU' : 'CPU') + ' · PID ' + health.te.pid
      : (health.te.enabled ? '下次需要编码时加载并常驻 CPU。' : 'TE 按需加载。');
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
    ? '4 步 · CFG 1'
    : mossquid ? 'MOSSquid 质量档 · ER SDE / SGM Uniform · 至少 25 步 / CFG 2.5'
    : '4 步 · CFG 1 · 快速预览');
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
    ? '正面前置，负面替换 · 官方 Base / SFT 不建议加质量词'
    : '官方 Base / SFT 不建议加质量词');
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
    const {items}=await api('/api/conversations');
    const initial=items.find(item=>item.id===cid)||items[0];
    if(initial)await load(initial.id);else await create();
    active = health.active || localStorage.getItem('moss-job');
    if (active) { $('generate').disabled = true; $('cancel').disabled = false; $('log').href = `/api/jobs/${active}/log`; $('log').hidden = false; poll(); }
  } catch (error) { showError(error); }
})();
