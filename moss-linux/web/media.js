(() => {
  const element = id => document.getElementById(id);
  const {api, post} = window.mossApi;
  let view = 'workspace', imagePage = 1, scope = "all", selected = null;
  let galleryVersion = 0, modalVersion = 0;
  // MOSS writes static RGB PNGs. Copy the encoded pixels verbatim, omitting
  // ancillary metadata and any data following IEND. Never fall back to the original.
  function cleanPng(buffer) {
    const view = new DataView(buffer);
    if (view.byteLength < 45 || view.getUint32(0) !== 0x89504e47 || view.getUint32(4) !== 0x0d0a1a0a)
      throw new Error('无法识别 PNG，未下载');
    const chunks = [new Uint8Array(buffer, 0, 8)];
    let pixels = false;
    for (let offset = 8; offset + 12 <= view.byteLength;) {
      const size = view.getUint32(offset);
      const type = String.fromCharCode(...new Uint8Array(buffer, offset + 4, 4));
      if (size > view.byteLength - offset - 12 || (offset === 8 && (type !== 'IHDR' || size !== 13))) break;
      if (type === 'acTL') throw new Error('仅支持静态 PNG，未下载');
      if (['IHDR', 'PLTE', 'tRNS', 'IDAT', 'IEND'].includes(type))
        chunks.push(new Uint8Array(buffer, offset, size + 12));
      if (type === 'IDAT') pixels = true;
      if (type === 'IEND') {
        if (pixels && !size) return new Blob(chunks, {type: 'image/png'});
        break;
      }
      offset += size + 12;
    }
    throw new Error('PNG 数据不完整，未下载');
  }

  const cleanKey = 'moss.cleanDownload';
  const downloads = ['download', 'largeDownload'].map(element);
  function syncDownloads(clean) {
    for (const link of downloads) {
      link.hidden = clean;
      element(link.id + 'Clean').hidden = !clean;
      element(link.id + 'Toggle').checked = clean;
    }
  }
  for (const link of downloads) {
    element(link.id + 'Toggle').onchange = event => {
      const clean = event.target.checked;
      syncDownloads(clean);
      try { localStorage.setItem(cleanKey, clean ? '1' : '0'); } catch {}
    };
    const button = element(link.id + 'Clean');
    button.onclick = async () => {
      const url = link.getAttribute('href');
      if (!url || button.disabled) return;
      button.disabled = true;
      try {
        const response = await fetch(url);
        if (!response.ok) throw new Error('读取图片失败，未下载');
        const file = cleanPng(await response.arrayBuffer());
        const save = document.createElement('a');
        save.download = 'MOSS-clean.png';
        save.href = URL.createObjectURL(file);
        save.click();
        setTimeout(() => URL.revokeObjectURL(save.href), 30000);
      } catch (error) {
        alert('清洗失败，已取消下载。' + error.message);
      } finally {
        button.disabled = false;
      }
    };
  }
  try { syncDownloads(localStorage.getItem(cleanKey) === '1'); } catch { syncDownloads(false); }
  window.addEventListener('storage', e => {
    if (e.key === cleanKey) syncDownloads(e.newValue === '1');
  });


  function message(text) { element('mediaStatus').textContent = text; }
  function pager(prefix, data) {
    element(prefix + 'PageLabel').textContent = `${data.page} / ${data.pages} 页 · ${data.total} ${prefix === 'gallery' ? '张' : '簇'}`;
    element(prefix + 'Previous').disabled = data.page <= 1;
    element(prefix + 'Next').disabled = data.page >= data.pages;
  }
  function thumbnail(id, name) {
    const button = document.createElement('button');
    button.className = 'thumbnailButton';
    button.setAttribute('aria-label', '查看大图 ' + name);
    const image = document.createElement('img');
    image.src = `/api/gallery/${id}/thumbnail`;
    image.alt = name;
    image.loading = 'lazy'; image.decoding = 'async';
    button.append(image);
    button.onclick = () => openImage(id).catch(error => message(error.message));
    return button;
  }
  async function loadGallery() {
    if(window.mossAlbums?.update())return;
    const version = ++galleryVersion;
    const parameters = new URLSearchParams({page: imagePage});
    parameters.set('filter',scope);
    const data = await api('/api/gallery?' + parameters);
    if (version !== galleryVersion || view !== 'gallery' || element('galleryOriginal').hidden) return;
    imagePage = data.page;
    element('gallery').replaceChildren();
    for (const item of data.items) {
      const card = document.createElement('article'); card.className = 'imageCard';
      card.append(thumbnail(item.id, item.title));
      const title = document.createElement('div'); title.className = 'mediaCaption';
      title.textContent = `${item.title} · ${item.width}×${item.height}`;
      card.append(title); element('gallery').append(card);
    }
    element('galleryEmpty').hidden = data.items.length > 0;
    window.mossAlbums?.bindGrid?.(element('gallery'),data.items.map(i=>({id:i.id,owner:i.conversation_id??null,locked:i.locked})));
    pager('gallery', data);
  }
  async function show(next) {
    if (next !== view) await window.mossWorkspace.save();
    view = next;
    document.body.dataset.view = next;
    element('workspaceMain').hidden = next !== 'workspace';
    element('galleryPage').hidden = next !== 'gallery';
    element('kbPage').hidden = next !== 'kb'; element('cartPage').hidden = next !== 'cart';
    for (const name of ['gallery', 'kb', 'cart']) {
      element(name + 'Entry').setAttribute('aria-pressed', String(name === next));
    }
    element('drawEntry').setAttribute('aria-pressed', String(next === 'workspace'));
    if (next === 'kb') await window.mossStudio?.loadKB(); else window.mossStudio?.leaveKB();
    message('');
    if (next === 'gallery') await loadGallery();
    else element('gallery').replaceChildren();
  }
  async function showGallery(filter='all') {
    scope = filter; imagePage = 1;
    window.mossAlbums.reset(filter);
    await show('gallery');
  }
  async function openImage(id) {
    const version = ++modalVersion;
    const item = await api('/api/gallery/' + id);
    if (version !== modalVersion) return;
    selected = item;
    // 提示词展示位只放本体（prompt_pure：无质量词/LoRA 扳机词/词条包装/附加微调）；
    // 旧 sidecar 无该字段时回落 case.prompt（含包装，属历史数据）
    const pure = item.case.prompt_pure || item.case.prompt;
    const folder = item.locked ? 'keeps' : 'renders';
    element('largeImage').src = `/api/images/${folder}/${item.name}`;
    element('largeImage').alt = pure;
    element('imageParameters').textContent = pure;
    element('imageFavorite').textContent=item.favorite?'★ 已收藏':'☆ 收藏';
    element('imageCollect').hidden=!!item.temporary;
    element('largeDownload').href = element('largeImage').src;
    element('modalStatus').textContent = '';
    const lockBtn = element('imageLock');
    lockBtn.textContent = item.locked ? '🔓 解锁' : '🔒 锁定';
    element('imageDelete').hidden = Boolean(item.locked);
    const modal = element('imageModal');
  if (!modal.open) {
    try { modal.showModal(); }
    catch (error) {
      // 部分环境 showModal 抛错导致点击无反应：退化为 open 属性 + 固定定位浮层
      modal.setAttribute('open', '');
      modal.style.position = 'fixed'; modal.style.inset = '0'; modal.style.margin = 'auto';
      modal.style.zIndex = '9999'; modal.style.maxWidth = '96vw'; modal.style.maxHeight = '96vh';
    }
  }
  }
  function closeImage() { element('imageModal').close(); }
  element('imageModal').addEventListener('close', () => {
    modalVersion++; selected = null;
    element('largeImage').removeAttribute('src');
    element('largeImage').alt = '';
    element('imageParameters').textContent = '';
    element('largeDownload').removeAttribute('href');
  });
  element('closeImage').onclick = closeImage;
  element('copyPrompt').onclick = async () => {
    const text = element('imageParameters').textContent;
    if (!text) return;
    try { await navigator.clipboard.writeText(text); element('modalStatus').textContent = '提示词已复制'; }
    catch (error) {
      const ta = document.createElement('textarea');
      ta.value = text; document.body.append(ta); ta.select();
      try { document.execCommand('copy'); element('modalStatus').textContent = '提示词已复制'; }
      catch (fallbackError) { element('modalStatus').textContent = '复制失败，请手动全选复制'; }
      ta.remove();
    }
  };
  element('imageCollect').onclick = () => { if(selected)window.mossAlbums.collect(selected); };
  element('imageLock').onclick = async () => {
    if (!selected) return;
    const item = selected, want = !item.locked;
    if (!want && !confirm('解锁后画作回到常规画廊，可被删除。确定解锁？')) return;
    try {
      await api('/api/gallery/' + selected.job + '/lock', {method: 'POST', body: JSON.stringify({lock: want})});
      const preview = element('download');
      if (preview.getAttribute('href')?.endsWith('/' + item.name)) {
        const folder = want ? 'keeps' : 'renders';
        preview.href = '/api/images/' + folder + '/' + item.name;
        element('preview').src = preview.href;
      }
      closeImage(); await refresh();
    } catch (error) { element('modalStatus').textContent = error.message; }
  };
  element('imageDelete').onclick = async () => {
    if (!selected || !confirm('将永久删除此画作，不可恢复。确定？')) return;
    const item = selected;
    try {
      await api('/api/gallery/' + item.job, {method: 'DELETE'});
      window.mossWorkspace.imageDeleted(item.name);
      closeImage(); await refresh();
    } catch (error) { element('modalStatus').textContent = error.message; }
  };
  element('imageEdit').onclick = async () => {
    if (!selected) return;
    try { await window.mossWorkspace.use(selected); closeImage(); await show('workspace'); }
    catch (error) { element('modalStatus').textContent = error.message; }
  };
  async function refresh() {
    if (view === 'gallery') await loadGallery();
  }
  for (const name of ['gallery', 'kb', 'cart']) element(name + 'Entry').onclick = () => {
    if(name==='gallery')window.mossAlbums.reset('shelf');
    show(name).catch(error => message(error.message));
  };
  element('drawEntry').onclick = () => show('workspace').catch(error => message(error.message));
  for (const [direction, step] of [['Previous', -1], ['Next', 1]]) {
    element('gallery'+direction).onclick = () => {
      imagePage += step;
      refresh().catch(error => message(error.message));
    };
  }
  element('imageFavorite').onclick = async () => {
    const item=selected;
    if(!item)return;
    try {
      const result=await window.mossApi.post('/api/gallery/'+item.job+'/favorite',{favorite:!item.favorite});
      if(item!==selected)return;
      item.favorite=result.favorite;
      element('imageFavorite').textContent=item.favorite?'★ 已收藏':'☆ 收藏';
      await refresh();
    }catch(error){element('modalStatus').textContent=error.message;}
  };
  element('imageMove').onclick = () => {
    if(selected)window.mossAlbums.move(selected).catch(error=>element('modalStatus').textContent=error.message);
  };
  window.mossMedia = {show, showGallery, openImage, refresh};
})();
