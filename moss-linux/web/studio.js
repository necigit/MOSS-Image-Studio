(() => {
  const element = id => document.getElementById(id);
  const loraWeight = value => Math.max(-4, Math.min(4, Number(value) || 0));
  let state = {items: [], enabled: true, include_work: true, full_tags: false};
  let kind = 'character', page = 1, kbPages = 1, version = 0, saveTimer = null, saveQueue = Promise.resolve();
  let original = null;
  let labelMap = {};   // 'kind:key' -> {name, thumb}（preview 接口校准，服务端权威）
  let library = {}, inBin = false;
  function itemLabel(item) {
    const fallback = labelMap[item.kind + ':' + item.key] || {name: item.name || item.key, thumb: item.thumb || ''};
    if (item.kind !== 'lora') return fallback;
    const key = item.key;
    return {name: library.removed?.includes(key) ? '已移出调度库 · ' + key : library.info?.[key]?.title || fallback.name,
      thumb: library.previews?.[key] || fallback.thumb};
  }
  const labels = {character: '角色', artist: '画师', style: '风格', term: '自定义词条', lora: 'LoRA'};
  const thumbnailUrl = (kind, thumb) => kind === 'lora' ? thumb : '/api/kb/thumb?p=' + encodeURIComponent(thumb);
  const snapshot = () => JSON.parse(JSON.stringify(state));
  const error = message => {
    element('termsStatus').textContent = message;
    if (message) element('mediaStatus').textContent = message;
  };
  function headline() {
    const chars = state.items.filter(item => item.kind === 'character' && item.weight > 0 && item.gender);
    const f = chars.filter(c => c.gender === 'female').length;
    const m = chars.filter(c => c.gender === 'male').length;
    const o = chars.filter(c => c.gender !== 'female' && c.gender !== 'male').length;
    const people = chars.length ? ` · ${f}女${m}男${o ? o + '其他' : ''}` : '';
    element('selectedTermCount').textContent = state.items.length ? `已选 ${state.items.length} 项${people} · ${state.enabled ? '启用' : '停用'}` : '未选词条';
  }
  const rows = new WeakMap();
  const folded = new Set();
  const number = n => String(n).padStart(2,'0');
  const characters = () => state.items.filter(i=>i.kind==='character');
  const loras=()=>state.items.filter(i=>i.kind==='lora');
  function assignSlots(people,limit) {
    const used=new Set();
    for (const p of people) {
      if (Number.isInteger(p.slot) && p.slot>0 && p.slot<=limit && !used.has(p.slot)) used.add(p.slot);
      else delete p.slot;
    }
    for (const p of people) if (!p.slot) {
      let n=1;
      while (used.has(n)) n++;
      if (n>limit) break;
      p.slot=n; used.add(n);
    }
  }
  function cast() {
    return characters().filter(i=>i.slot).sort((a,b)=>a.slot-b.slot).map(i=>{
      const lab=itemLabel(i);
      return {key:i.key, slot:i.slot, title:number(i.slot)+' · '+lab.name,
        image:lab.thumb ? thumbnailUrl('character',lab.thumb) : '', active:state.enabled && i.weight>0};
    });
  }
  function updatePeople() {
    const people=cast(), selected=new Set(characters().map(i=>i.key)), total=selected.size;
    const count=element('personCount');
    count.textContent='人物 '+total+' / 20'+(total>=20?' · 请先移除再添加':'');
    count.hidden=!['character','lora'].includes(kind);
    if (kind==='lora') {
      const picked=loras();
      count.textContent='LoRA '+picked.length+' / 10'+(picked.length>=10?' · 请先移除再添加':'');
      for(const button of element('kbList').querySelectorAll('[data-lora]')) {
        const match=picked.find(i=>i.key===button.dataset.lora);
        button.disabled=!match && picked.length>=10;
        if(match?.slot)button.dataset.slot='L'+match.slot;else delete button.dataset.slot;
      }
    }
    if (kind==='character') {
      for (const button of element('kbList').querySelectorAll('[data-character]')) {
        const p=people.find(i=>i.key===button.dataset.character);
        button.disabled=!p && total>=20 && !selected.has(button.dataset.character);
        if (p) button.dataset.slot=number(p.slot); else delete button.dataset.slot;
      }
    }
    window.mossLayout?.setPeople?.(people);
  }
  function groupRows(list, add) {
    for (const [title,kinds] of [['LoRA',['lora']],['人物',['character']],['画风',['artist','style']],['自定义词条',['term']]]) {
      const entries=state.items.filter(i=>kinds.includes(i.kind));
      if (!entries.length) continue;
      if (title==='人物'||title==='LoRA') entries.sort((a,b)=>a.slot-b.slot);
      const section=document.createElement('details'), header=document.createElement('summary');
      section.className='weight-group';
      section.open=!folded.has(title);
      header.textContent=title+' · '+entries.length+(title==='人物'?' / 20':title==='LoRA'?' / 10':'');
      section.append(header);
      section.ontoggle=()=>{if(section.isConnected) section.open?folded.delete(title):folded.add(title);};
      const grid=document.createElement('div');
      grid.className='weight-grid';
      for (const item of entries) add(item,grid);
      section.append(grid);
      list.append(section);
    }
  }

  function renderCart() {
    assignSlots(characters(),20); assignSlots(loras(),10); updatePeople();
    const list = element('cartList'); list.replaceChildren();
    element('termsEnabled').checked = state.enabled;
    state.include_work = true;
    element('fullTags').checked = state.full_tags;
    headline();
    element('cartCount').textContent = state.items.length ? `已加载 ${state.items.length} 条条件${state.enabled ? '' : '（停用）'}` : '未加载条件';
    if (!state.items.length) { list.textContent = '购物车空，去知识库点选，或加入自定义词条。'; return; }
    groupRows(list, (item,group) => {
      const card = document.createElement('div'); card.className = 'cart-item';
      const title = document.createElement('div'); title.className = 'ct';
      const lab = itemLabel(item);
      if (lab.thumb) { const im = document.createElement('img'); im.className = 'cthumb'; im.src = thumbnailUrl(item.kind, lab.thumb); im.loading = 'lazy'; im.alt = ''; title.append(im); }
      const tx = document.createElement('span'); tx.textContent = lab.name; title.append(tx);
      const kindTag = document.createElement('span'); kindTag.className = 'ck-kind'; kindTag.textContent = item.kind==='character' ? (item.slot ? number(item.slot) : '超限') : labels[item.kind] || item.kind;
      if (item.kind==='character') kindTag.dataset.person='';
      if (item.kind==='lora') kindTag.textContent=item.slot?'L'+item.slot:'超限';
      const actions = document.createElement('div'); actions.className = 'cops';
      if (item.kind === 'lora') {   // LoRA 预留：强度可输入（weight 即强度，随条目持久化）
        const strength = document.createElement('input');
        strength.type = 'number'; strength.min = '-4'; strength.max = '4'; strength.step = '0.05';
        strength.value = item.weight; strength.setAttribute('aria-label', item.key + ' LoRA 强度');
        strength.onchange = () => {
          item.weight = loraWeight(strength.value);
          strength.value = item.weight; changed();
        };
        actions.append(strength);
      }
      const remove = document.createElement('button'); remove.textContent = '×'; remove.setAttribute('aria-label', '移除词条 ' + item.key);
      remove.onclick = () => { state.items = state.items.filter(entry => entry !== item); renderCart(); changed(); };
      actions.append(remove); card.append(title, kindTag, actions); group.append(card); rows.set(item,card);
    });
  }
  function changed() {
    countVersion++; clearTimeout(saveTimer); element('termsPreview').textContent = '';
    clearTimeout(countTimer); countTimer = setTimeout(updateCounts, 600);   // 人数统计实时校准（服务端权威）
    const target = window.mossWorkspace?.current().id;
    if (!target) return;
    saveTimer = setTimeout(() => {
      const saved = snapshot();
      saveQueue = saveQueue.catch(() => {}).then(() => window.mossApi.api(`/api/conversations/${target}`, {method: 'PATCH', body: JSON.stringify({terms: saved})})).catch(failure => error('保存失败：' + failure.message));
    }, 500);
  }
  let countTimer = null, countVersion = 0;
  function refreshLabels() {   // 就地更新标题/缩略图，不动滑条（避免打断拖拽）
    state.items.forEach((item, i) => {
      const row = rows.get(item); if (!row) return;
      const t = row.querySelector('.ct'); if (!t) return;
      const lab = itemLabel(item);
      const span = t.querySelector('span');
      if (span && span.textContent !== lab.name) span.textContent = lab.name;
      if (lab.thumb && !t.querySelector('.cthumb')) {
        const im = document.createElement('img'); im.className = 'cthumb';
        im.src = thumbnailUrl(item.kind, lab.thumb); im.loading = 'lazy'; im.alt = '';
        t.prepend(im);
      }
    });
  }
  async function updateCounts() {
    const v = ++countVersion;
    try {
      const data = await window.mossApi.post('/api/kb/preview', {prompt: '', terms: snapshot()});
      if (v !== countVersion || !state.items.length) return;
      if (Array.isArray(data.labels)) {
        labelMap = {};
        for (const lab of data.labels) labelMap[lab.kind + ':' + lab.key] = {name: lab.name, thumb: lab.thumb};
        refreshLabels(); updatePeople();
      }
      const c = data.counts || {};
      if ((c.female || 0) + (c.male || 0) + (c.other || 0)) {
        element('selectedTermCount').textContent = `已选 ${state.items.length} 项 · ${c.female}女${c.male}男${c.other ? ' ' + c.other + '其他' : ''} · ${state.enabled ? '启用' : '停用'}`;
      }
    } catch (failure) { /* 静默：下次变更再校准 */ }
  }
  async function flush() { clearTimeout(saveTimer); await saveQueue; }
  function currentGender() { return element('kbGenderBtn').dataset.v || ''; }
  function openPick(title, rows, onPick){
    const modal=element('kbPickModal'), list=element('kbPickList'), search=element('kbPickSearch');
    element('kbPickTitle').textContent=title; search.value=''; modal.hidden=false;
    const render=()=>{ const q=search.value.trim().toLowerCase(); list.replaceChildren();
      for(const [value,label] of rows){ if(q && !label.toLowerCase().includes(q)) continue;
        const row=document.createElement('button'); row.type='button';
        row.style.cssText='display:block;width:100%;text-align:left;padding:8px 10px;border:0;background:transparent;color:inherit;cursor:pointer;border-radius:6px';
        row.textContent=label;
        row.onmouseenter=()=>row.style.background='rgba(128,128,128,.15)'; row.onmouseleave=()=>row.style.background='transparent';
        row.onclick=()=>{ modal.hidden=true; onPick(value,label); }; list.append(row); } };
    search.oninput=render; render(); search.focus();
  }
  element('kbPickClose').onclick=()=>element('kbPickModal').hidden=true;
  element('kbPickModal').addEventListener('click',e=>{ if(e.target===element('kbPickModal')) element('kbPickModal').hidden=true; });
  const GENDER_ROWS=[['','全部性别'],['female','女性'],['male','男性'],['other','其他']];
  const genderButton = element('kbGenderBtn');
  genderButton.onclick = () => openPick('性别', GENDER_ROWS, (value, label) => {
    genderButton.dataset.v = value;
    genderButton.textContent = label + ' ▾';
    page = 1;
    loadKB();
  });
  // ---- 作品系列：全量弹窗（与 nai5 同款；搜索 + 滚动） ----
  let seriesExact = '';
  let familyRows = null;
  async function loadFamilies() {
    if (familyRows) return familyRows;
    const rows = await window.mossApi.api('/api/kb/families');
    familyRows = Array.isArray(rows) ? rows.filter(row => Array.isArray(row) && row[0]) : [];
    return familyRows;
  }
  function syncSeriesButton() {
    const button = element('kbSeriesPick');
    if (seriesExact) {
      const row = (familyRows || []).find(item => item[0] === seriesExact);
      button.textContent = `${row ? (row[1] || row[0]) : seriesExact} · 更换`;
      button.title = `当前：${seriesExact}（系列精确过滤）`;
      return;
    }
    button.textContent = '全部作品 ▾';
    button.title = '打开作品系列列表（可搜索）';
  }
  async function renderFamilyList(filter) {
    const list = element('kbFamilyList'); list.replaceChildren();
    const count = element('kbFamilyCount'); count.textContent = '加载中…';
    let rows;
    try { rows = await loadFamilies(); }
    catch (failure) { count.textContent = failure.message; return; }
    const q = String(filter || '').trim().toLowerCase();
    const matches = rows.filter(row => !q || row[0].toLowerCase().includes(q) || String(row[1] || '').toLowerCase().includes(q));
    const all = document.createElement('button');
    all.type = 'button'; all.className = 'kb-fam-item' + (seriesExact ? '' : ' active');
    all.textContent = '全部作品系列';
    all.onclick = () => { seriesExact = ''; element('kbFamilyPop').close(); page = 1; syncSeriesButton(); loadKB(); };
    list.append(all);
    for (const row of matches) {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'kb-fam-item' + (row[0] === seriesExact ? ' active' : '');
      item.title = `${row[0]} · ${row[2]} 条`;
      const name = document.createElement('b'); name.textContent = row[1] || row[0];
      const meta = document.createElement('span'); meta.textContent = `${row[0]} · ${row[2]} 条`;
      item.append(name, meta);
      item.onclick = () => {
        seriesExact = row[0];
        element('kbFamilyPop').close();
        page = 1; syncSeriesButton(); loadKB();
      };
      list.append(item);
    }
    if (!matches.length) { const empty = document.createElement('div'); empty.className = 'kb-fam-item'; empty.textContent = '无匹配系列'; list.append(empty); }
    count.textContent = `${matches.length} 个系列`;
  }
  element('kbSeriesPick').onclick = () => {
    const pop = element('kbFamilyPop');
    element('kbFamilyQ').value = '';
    if (!pop.open) pop.showModal();
    element('kbSeriesPick').setAttribute('aria-expanded', 'true');
    renderFamilyList('');
    element('kbFamilyQ').focus();
  };
  element('kbFamilyClose').onclick = () => element('kbFamilyPop').close();
  element('kbFamilyPop').addEventListener('close', () => element('kbSeriesPick').setAttribute('aria-expanded', 'false'));
  element('kbFamilyPop').addEventListener('click', event => {
    if (event.target !== element('kbFamilyPop')) return;
    const rect = element('kbFamilyPop').getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) element('kbFamilyPop').close();
  });
  element('kbFamilyQ').oninput = () => renderFamilyList(element('kbFamilyQ').value);
  syncSeriesButton();
  const kbPageSize = () => window.innerWidth >= 1360 ? 40 : window.innerWidth >= 960 ? 36 : 16;
  function versionGroup(card, versions, makeCard, selected) {
    if (!versions?.length) return card;
    const group=document.createElement("div");
    group.style.cssText="min-width:0;display:flex;flex-direction:column;gap:4px";
    const panel=document.createElement("details"), label=document.createElement("summary");
    label.style.cssText="cursor:pointer;padding:7px 10px;font-size:13px;line-height:1.5";
    label.textContent="服装与版本 · "+versions.length;
    panel.style.cssText="min-width:0;max-width:100%";
    panel.append(label);
    for(const row of versions){
      const child=makeCard(row);
      const suffix=(row.slug||row.key).split("_(").slice(1).map(s=>s.replace(/\)$/,"").replaceAll("_"," "));
      const title=document.createElement("strong");
      title.textContent=suffix.join(" · ")||row.key||row.slug;
      title.style.cssText="display:block;overflow-wrap:anywhere;font-size:13px";
      if(!row.trigger?.includes("("+suffix[0]+")"))child.querySelector(".kb-body").prepend(title);
      child.style.cssText="width:100%;margin-bottom:4px";
      panel.append(child);
      if(selected(row))panel.open=true;
    }
    card.style.width="100%";
    group.append(card,panel);
    return group;
  }
  async function loadKB() {
    const current = ++version;
    element('kbStatus').textContent = '检索中…';
    const character = kind === 'character';
    const pageSize = kbPageSize();
    const parameters = new URLSearchParams({kind, page, page_size: pageSize, q: element('kbSearch').value,
      gender: character ? currentGender() : '',
      series_exact: character ? seriesExact : ''});
    try {
      let data;
      if (kind === 'lora') {
        const listing = await window.mossApi.api('/api/lora');
        const query = element('kbSearch').value.trim().toLocaleLowerCase();
        const rows = listing.items.filter(name => matchesLora(listing, name, query));
        const pages = Math.max(1, Math.ceil(rows.length / pageSize));
        const selectedPage = Math.min(page, pages);
        data = {available: true, page: selectedPage, pages, total: rows.length,
          items: rows.slice((selectedPage - 1) * pageSize, selectedPage * pageSize).map(name => ({
            kind: 'lora', key: name, name_zh: listing.info?.[name]?.title || name.split('/').pop().replace(/\.safetensors$/i, ''), trigger: '', thumb: listing.previews?.[name] || '',
            tags: [listing.info?.[name]?.base, name.includes('/') ? name.slice(0, name.lastIndexOf('/')) : 'MOSS LoRA']
          }))};
      } else data = await window.mossApi.api('/api/kb/browse?' + parameters);
      if (current !== version) return;
      page = data.page;
      kbPages = data.pages || 1;
      element('kbPageLabel').textContent = `${page} / ${data.pages} 页 · ${data.total} 项`;
      element('kbPrevious').disabled = page <= 1; element('kbNext').disabled = page >= data.pages;
      element('kbList').replaceChildren();
      element('kbList').scrollTop = 0;
      function makeCard(item) {
        const card = document.createElement('button'); card.className = 'kb-item';
        card.title = item.key;
        if (item.kind==='character') card.dataset.character=item.key;
        if (item.kind==='lora') card.dataset.lora=item.key;
        const selected = () => state.items.some(entry => entry.kind === item.kind && entry.key === item.key);
        card.classList.toggle('selected', selected()); card.setAttribute('aria-pressed', String(selected()));
        const thumb = item.thumb ? document.createElement('img') : document.createElement('div');
        thumb.className = item.thumb ? 'kb-thumb' : 'kb-thumb-ph';
        if (item.thumb) { thumb.src = thumbnailUrl(item.kind, item.thumb); thumb.loading = 'lazy'; thumb.decoding = 'async'; thumb.alt = item.name_zh || item.key; thumb.onerror = () => { thumb.hidden = true; }; }
        else thumb.textContent = item.kind === 'lora' ? 'LoRA' : (item.name_zh || item.key)[0];
        const body = document.createElement('div'); body.className = 'kb-body';
        const name = document.createElement('div'); name.className = 't';
        name.textContent = item.kind === 'lora' ? (item.name_zh || item.key) : (item.trigger || item.name_zh || item.key);
        const translated = document.createElement('div'); translated.className = 'zh';
        translated.textContent = (item.name_zh && item.name_zh !== name.textContent) ? item.name_zh : '';
        const details = document.createElement('div'); details.className = 'tags'; details.textContent = [item.copyright_zh || item.copyright, ...(item.tags || []).slice(0, 8)].filter(Boolean).join(' · ');
        body.append(name, translated, details); card.append(thumb, body);
        card.onclick = () => {
          if (selected()) state.items = state.items.filter(entry => entry.kind !== item.kind || entry.key !== item.key);
          else if (item.kind==='lora' && loras().length>=10) {element('kbStatus').textContent='最多选择 10 个 LoRA';return;}
          else if (item.kind==='character' && characters().length>=20) {element('kbStatus').textContent='最多选择 20 位人物';return;}
          else if (state.items.length < 64) state.items.push({kind: item.kind, key: item.key, weight: 1, gender: item.gender || '', name: item.name_zh || '', thumb: item.thumb || ''});
          else { element('kbStatus').textContent = '最多选择 64 项'; return; }
          card.classList.toggle('selected', selected()); card.setAttribute('aria-pressed', String(selected())); renderCart(); changed();
        };
        return card;
      }
      for (const item of data.items) {
        const selected = v => state.items.some(i => i.kind === 'character' && i.key === v.key);
        element('kbList').append(versionGroup(makeCard(item), item.versions, makeCard, selected));
      }
      updatePeople();
      element('kbStatus').textContent = kind === 'lora'
        ? (data.items.length ? '点击选择 / 取消；强度在「权重区」调整。同名 .txt 扳机词在生成时自动注入。仅扫描 MOSS LoRA，非其他模型通用。' : '未找到匹配的 MOSS LoRA；请检查搜索词或 models/lora 目录。')
        : data.available ? (data.items.length ? '' : '没有命中，换个关键词试试') : '共享知识库未挂载或没有索引；仍可使用自定义词条。';
    } catch (failure) { if (current === version) element('kbStatus').textContent = failure.message; }
  }
  for (const tab of document.querySelectorAll('.kb-tab')) tab.onclick = () => {
    kind = tab.dataset.kind; page = 1;
    for (const other of document.querySelectorAll('.kb-tab')) other.classList.toggle('active', other === tab);
    genderButton.hidden = kind !== 'character';
    if (element('kbFamilyPop').open) element('kbFamilyPop').close();
    if (element('kbSeriesWrap')) element('kbSeriesWrap').hidden = kind !== 'character'; loadKB();
  };
  genderButton.hidden = kind !== 'character';
  if (element('kbSeriesWrap')) element('kbSeriesWrap').hidden = kind !== 'character';
  let searchTimer;
  element('kbSearch').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { page = 1; loadKB(); }, 300); };
  for (const [name, offset] of [['kbPrevious', -1], ['kbNext', 1]]) element(name).onclick = () => { page += offset; loadKB(); };
  element('kbJumpGo').onclick = () => {
    const target = parseInt(element('kbJumpInput').value, 10);
    if (!target || target < 1) { element('kbStatus').textContent = '请输入有效页码'; return; }
    if (target > kbPages) { element('kbStatus').textContent = `共 ${kbPages} 页，超出范围`; return; }
    page = target; loadKB();
  };
  element('kbJumpInput').onkeydown = event => { if (event.key === 'Enter') element('kbJumpGo').click(); };
  for (const [id, key] of [['termsEnabled', 'enabled'], ['fullTags', 'full_tags']]) element(id).onchange = () => { state[key] = element(id).checked; renderCart(); changed(); };
  element('clearTerms').onclick = () => { state.items = []; renderCart(); changed(); };
  element('addTerm').onclick = () => {
    const key = element('customTerm').value.trim();
    if (!key || key.length > 200 || state.items.length >= 64) { error('请输入 1–200 字词条，最多 64 项'); return; }
    if (!state.items.some(item => item.kind === 'term' && item.key === key)) state.items.push({kind: 'term', key, weight: 1});
    element('customTerm').value = ''; renderCart(); changed();
  };
  element('addLora').onclick = () => {
    const key = element('customLora').value.trim();
    const weight = loraWeight(element('loraStrength').value);
    if (!key || key.length > 200 || state.items.length >= 64) { error('请输入 1–200 字 LoRA 名，最多 64 项'); return; }
    const hit = state.items.find(item => item.kind === 'lora' && item.key === key);
    if(!hit && loras().length>=10){error('最多选择 10 个 LoRA，请先移除再添加');return;}
    if (hit) hit.weight = weight;
    else state.items.push({kind: 'lora', key, weight});
    element('customLora').value = ''; element('loraStrength').value = 1; renderCart(); changed();
  };
  element('previewTerms').onclick = async () => {
    try { const data = await window.mossApi.post('/api/kb/preview', {prompt: element('prompt').value, terms: snapshot(), conversation_id: window.mossWorkspace.current().id}); element('termsPreview').textContent = data.prompt; error(''); }
    catch (failure) { error(failure.message); }
  };
  function ratio() {
    window.mossResolution.apply();
  }
  element('aspectRatio').onchange = ratio; element('pixelBudget').onchange = ratio;
  element('restoreOriginal').onclick = () => {
    if (original !== null && confirm('用扩写前原文覆盖当前底稿？')) {
      element('prompt').value = original;
      window.mossWorkspace?.save?.().catch(() => {});
    }
  };
  element('newDrawing').onclick = async () => {
    try { await window.mossWorkspace.create(); await window.mossMedia.show('workspace'); }
    catch (failure) { error(failure.message); }
  };
  function matchesLora(data, key, query) {
    const row = data.info?.[key];
    return !query || [key, row?.title, row?.base].join(' ').toLocaleLowerCase().includes(query);
  }
  function setLoras(data) {
    library = data;
    element('loraList').replaceChildren(...data.items.map(key => new Option(data.info?.[key]?.title || key, key)));
    refreshLabels();
  }
  function renderLocal() {
    const query = element('loraFilter').value.trim().toLocaleLowerCase();
    const keys = (inBin ? library.removed : library.items) || [];
    const rows = element('loraRows');
    rows.replaceChildren();
    element('loraBin').textContent = inBin ? '返回列表' : '回收站';
    element('loraScan').hidden = inBin;
    const matches = keys.filter(key => matchesLora(library, key, query));
    element('loraReport').textContent = matches.length + ' 项 · ' + (inBin ? '只从调度库移除，磁盘文件保留' : '未提供触发词时不会自动猜测');
    for (const key of matches) {
      const row = library.info?.[key];
      const details = document.createElement('details');
      const head = document.createElement('summary');
      head.textContent = [row?.title || key, row?.base, row && '触发词 ' + row.source].filter(Boolean).join(' · ');
      const path = document.createElement('small');
      path.textContent = key;
      const action = document.createElement('button');
      const restore = inBin;
      action.textContent = restore ? '恢复到调度库' : '移到回收站';
      action.onclick = () => {
        if (!restore && !window.confirm('从调度库移除「' + key + '」？当前权重区也会移除该项。文件保留，可在回收站恢复。')) return;
        updateLocal(restore ? 'restore' : 'remove', key);
      };
      details.append(head, path);
      if (row?.words) {
        const words = document.createElement('p');
        words.textContent = '触发词 · ' + row.words;
        details.append(words);
      }
      details.append(action);
      rows.append(details);
    }
  }
  async function updateLocal(action, key) {
    const report = element('loraReport');
    report.textContent = '正在更新本地信息…';
    element('loraRows').replaceChildren();
    element('loraScan').disabled = element('loraBin').disabled = element('loraInfoOpen').disabled = true;
    try {
      const data = await window.mossApi.post('/api/lora/local', {action, key});
      if (action === 'remove' && state.items.some(x => x.kind === 'lora' && x.key === key)) {
        state.items = state.items.filter(x => x.kind !== 'lora' || x.key !== key);
        renderCart(); changed();
      }
      setLoras(data);
      renderLocal();
    } catch (failure) {
      report.textContent = failure.message;
    } finally {
      element('loraScan').disabled = element('loraBin').disabled = element('loraInfoOpen').disabled = false;
    }
  }
  element('loraInfoOpen').onclick = () => {
    inBin = false;
    element('loraFilter').value = '';
    element('loraInfo').showModal();
    updateLocal('scan');
  };
  element('loraInfoClose').onclick = () => element('loraInfo').close();
  element('loraScan').onclick = () => updateLocal('scan');
  element('loraFilter').oninput = renderLocal;
  element('loraBin').onclick = () => { inBin = !inBin; element('loraFilter').value = ''; renderLocal(); };
  window.mossStudio = {
    setLoras,
    snapshot, flush, loadKB, cast,
    leaveKB: () => { version++; clearTimeout(searchTimer); element('kbList').replaceChildren(); },
    load: value => { clearTimeout(saveTimer); state = {enabled: true, include_work: true, full_tags: false, ...value, items:(value?.items||[]).map(i=>({...i}))}; original = null; element('originalPromptBox').hidden = true; element('termsPreview').textContent = ''; renderCart(); updateCounts(); },
    captureOriginal: () => { original = element('prompt').value; element('originalPromptText').textContent = original; element('originalPromptBox').hidden = false; },
    captureOriginalOnce: value => {
      if (original !== null) return;
      original = value;
      element('originalPromptText').textContent = value;
      element('originalPromptBox').hidden = false;
    },
    restoreOriginalCache: value => {
      if (original === null) {
        original = value;
        element('originalPromptText').textContent = value;
        element('originalPromptBox').hidden = false;
      }
    }
  };
  renderCart();
})();
