(() => {
  const element = id => document.getElementById(id);
  const panel = element('layoutPanel');
  const board = element('layoutBoard');
  const boxes = element('layoutBoxes');
  const summary = element('layoutSummary');
  const toggle = element('layoutEnabled');
  const cards = element('layoutCards');
  const selectedPanel = element('regionEditor');
  const sliderFields = ['x', 'y', 'width', 'height'];
  let state, gesture = null, version = 0, skipClick = false;
  const clone = value => JSON.parse(JSON.stringify(value));
  const limit = (value, minimum, maximum) => Math.max(minimum, Math.min(maximum, value));
  const snap = value => Math.round(value / 5) * 5;
  function fresh() {
    return {enabled: false, selected: 0, cards: [], draft: {width: Number(element('width').value), height: Number(element('height').value), bbox_coord_space: 'abs', bbox_format: 'xyxy', summary: {caption: '', canvas: 'single'}, items: []}};
  }
  function changed() {
    version++;
    element('layoutStatus').textContent = '草稿未编译；生成时自动校验。';
    element('layoutCompiled').textContent = '';
    if (window.mossLayout?.onchange) window.mossLayout.onchange();
  }
  function updateMode() {
    panel.hidden = !state.enabled;
    toggle.checked = state.enabled;
    element('captionPanel').hidden = state.enabled;
    element('width').disabled = state.enabled;
    element('height').disabled = state.enabled;
    element('layoutWidth').value = state.draft.width;
    element('layoutHeight').value = state.draft.height;
  }
  function geometry() {
    const item = state.draft.items[state.selected];
    if (!item) return;
    const [left, top, right, bottom] = item.bbox;
    return {x: (left + right) / 2 / state.draft.width * 100,
      y: (top + bottom) / 2 / state.draft.height * 100,
      width: (right - left) / state.draft.width * 100,
      height: (bottom - top) / state.draft.height * 100};
  }
  function setGeometry(values) {
    const width = state.draft.width, height = state.draft.height;
    const sizeX = limit(Math.round(values.width / 100 * width), 1, width);
    const sizeY = limit(Math.round(values.height / 100 * height), 1, height);
    const left = limit(Math.round(values.x / 100 * width - sizeX / 2), 0, width - sizeX);
    const top = limit(Math.round(values.y / 100 * height - sizeY / 2), 0, height - sizeY);
    state.draft.items[state.selected].bbox = [left, top, left + sizeX, top + sizeY];
  }
  function draw() {
    board.style.aspectRatio = `${state.draft.width} / ${state.draft.height}`;
    boxes.replaceChildren();
    for (let index = 0; index < state.draft.items.length; index++) {
      const item = state.draft.items[index], card = state.cards[index];
      const box = document.createElement('button');
      box.type = 'button';
      box.className = 'regionBox' + (state.selected === index ? ' selected' : '') + (!card.enabled ? ' regionDisabled' : '');
      box.dataset.index = index;
      box.setAttribute('aria-label', `选择区域 ${index + 1} ${card.name}`);
      const [left, top, right, bottom] = item.bbox;
      Object.assign(box.style, {left: `${left / state.draft.width * 100}%`, top: `${top / state.draft.height * 100}%`, width: `${(right - left) / state.draft.width * 100}%`, height: `${(bottom - top) / state.draft.height * 100}%`});
      const label = document.createElement('span');
      label.className = 'regionLabel';
      label.textContent = `${index + 1} · ${card.name}${card.locked ? ' 🔒' : ''}`;
      box.append(label);
      if (state.selected === index && !card.locked) {
        const handle = document.createElement('span');
        handle.className = 'regionHandle';
        handle.dataset.resize = 'true';
        box.append(handle);
      }
      box.onclick = event => {
        if (element('layoutPlacement').value === 'new') return;
        event.stopPropagation(); skipClick = false; select(index);
      };
      boxes.append(box);
    }
    const values = geometry();
    if (values) for (const field of sliderFields) {
      element(`region-${field}`).value = Math.round(values[field]);
      element(`region-${field}-value`).value = Math.round(values[field]);
      element(`region-${field}`).disabled = element(`region-${field}-value`).disabled = state.cards[state.selected].locked;
    }
    element('layoutSize').textContent = `${state.draft.width} × ${state.draft.height} · 抽象坐标 0–100，点击按 5 格吸附`;
    window.mossResolution?.sync(Number(element('width').value), Number(element('height').value));
  }
  function renderCards() {
    cards.replaceChildren();
    for (let index = 0; index < state.cards.length; index++) {
      const card = state.cards[index], button = document.createElement('button');
      button.type = 'button';
      button.className = 'regionTab' + (index === state.selected ? ' selected' : '');
      button.textContent = `${index + 1} · ${card.name}${card.enabled ? '' : '（停用）'}`;
      button.setAttribute('aria-pressed', String(index === state.selected));
      button.onclick = () => select(index);
      cards.append(button);
    }
  }
  function select(index) {
    state.selected = index;
    version++;
    const item = state.draft.items[index], card = state.cards[index];
    selectedPanel.hidden = !item;
    if (item) {
      element('regionName').value = card.name;
      element('regionType').value = item.label;
      element('regionCaption').value = item.caption;
      element('regionText').value = item.text || '';
      element('regionTextField').hidden = item.label !== 'text';
      element('regionOn').checked = card.enabled;
      element('regionLock').checked = card.locked;
    }
    renderCards(); draw();
  }
  function load(value) {
    state = value ? clone(value) : fresh();
    version++;
    summary.value = state.draft.summary.caption;
    element('layoutCompiled').textContent = '';
    element('layoutStatus').textContent = '';
    if (state.enabled) {
      element('width').value = state.draft.width;
      element('height').value = state.draft.height;
    }
    updateMode(); select(state.selected || 0);
  }
  toggle.onchange = () => {
    state.enabled = toggle.checked;
    if (state.enabled) {
      if (!state.draft.items.length) {
        state.draft.width = Number(element('width').value);
        state.draft.height = Number(element('height').value);
      }
      if (!summary.value.trim()) {
        summary.value = state.draft.summary.caption = element('prompt').value;
      }
      element('width').value = state.draft.width;
      element('height').value = state.draft.height;
    }
    changed(); updateMode(); draw();
  };
  summary.oninput = () => { state.draft.summary.caption = summary.value; changed(); };
  function addRegion() {
    if (state.cards.length >= 16) { element('layoutStatus').textContent = '最多 16 个区域。'; return; }
    const width = state.draft.width, height = state.draft.height;
    state.draft.items.push({label: 'object', caption: '', bbox: [Math.round(width * .15), Math.round(height * .15), Math.round(width * .65), Math.round(height * .75)]});
    state.cards.push({name: `区域 ${state.cards.length + 1}`, enabled: true, locked: false});
    changed(); select(state.cards.length - 1);
    element('regionCaption').focus({preventScroll: true});
  }
  element('addRegion').onclick = addRegion;
  function place(event) {
    if (skipClick) { skipClick = false; return; }
    const bounds = board.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const x = limit(snap((event.clientX - bounds.left) / bounds.width * 100), 0, 100);
    const y = limit(snap((event.clientY - bounds.top) / bounds.height * 100), 0, 100);
    if (element('layoutPlacement').value === 'new' || !state.cards.length) {
      if (state.cards.length >= 16) { element('layoutStatus').textContent = '最多 16 个区域。'; return; }
      addRegion();
    }
    if (state.cards[state.selected].locked) { element('layoutStatus').textContent = '本区域已锁定，请先解锁。'; return; }
    const preset = element('regionSizePreset').value;
    const sizes = {small: [25, 30], medium: [40, 55], large: [65, 80]};
    const current = geometry();
    const [width, height] = sizes[preset] || [current.width, current.height];
    setGeometry({x, y, width, height}); changed(); draw();
    element('regionCaption').focus({preventScroll: true});
  }
  board.onclick = place;
  element('regionSizePreset').onchange = () => {
    if (!state.cards.length || state.cards[state.selected].locked) return;
    const sizes = {small: [25, 30], medium: [40, 55], large: [65, 80]};
    const chosen = sizes[element('regionSizePreset').value];
    if (!chosen) return;
    setGeometry({...geometry(), width: chosen[0], height: chosen[1]}); changed(); draw();
  };
  element('layoutExample').onclick = () => {
    if (state.cards.length && !confirm('用左右分区示例替换当前画布草稿？')) return;
    const width = state.draft.width, height = state.draft.height;
    state.draft.summary.caption = 'A minimalist studio still life on an ivory background, one red apple on the left and one blue ceramic cup on the right. Soft daylight and clear separation between objects.';
    state.draft.items = [
      {label: 'object', caption: 'One red apple with a brown stem, smooth red skin and a soft contact shadow.', bbox: [Math.round(width * .08), Math.round(height * .25), Math.round(width * .45), Math.round(height * .85)]},
      {label: 'object', caption: 'One blue ceramic cup with a single curved handle, glossy blue glaze and a soft contact shadow.', bbox: [Math.round(width * .55), Math.round(height * .25), Math.round(width * .92), Math.round(height * .85)]}];
    state.cards = [{name: '红苹果', enabled: true, locked: false}, {name: '蓝杯子', enabled: true, locked: false}];
    summary.value = state.draft.summary.caption;
    changed(); select(0);
  };
  element('regionName').oninput = event => { state.cards[state.selected].name = event.target.value; changed(); renderCards(); draw(); };
  element('regionCaption').oninput = event => { state.draft.items[state.selected].caption = event.target.value; changed(); };
  element('regionType').onchange = event => {
    const item = state.draft.items[state.selected]; item.label = event.target.value;
    if (item.label === 'text') item.text = item.text || ''; else delete item.text;
    changed(); select(state.selected);
  };
  element('regionText').oninput = event => { state.draft.items[state.selected].text = event.target.value; changed(); };
  element('regionOn').onchange = event => { state.cards[state.selected].enabled = event.target.checked; changed(); renderCards(); draw(); };
  element('regionLock').onchange = event => { state.cards[state.selected].locked = event.target.checked; changed(); draw(); };
  element('deleteRegion').onclick = () => {
    if (!confirm(`删除区域“${state.cards[state.selected].name}”？`)) return;
    state.cards.splice(state.selected, 1); state.draft.items.splice(state.selected, 1);
    changed(); select(Math.max(0, state.selected - 1));
  };
  for (const field of sliderFields) for (const suffix of ['', '-value']) {
    element(`region-${field}${suffix}`)[suffix ? 'onchange' : 'oninput'] = event => {
      if (state.cards[state.selected].locked) return;
      const value = Number(event.target.value);
      if (!Number.isFinite(value)) return;
      const values = geometry(); values[field] = Math.round(value);
      setGeometry(values); changed(); draw();
    };
  }
  board.onpointerdown = event => {
    skipClick = false;
    if (element('layoutPlacement').value === 'new') return;
    const box = event.target.closest('.regionBox');
    if (!box) return;
    const index = Number(box.dataset.index);
    const resize = Boolean(event.target.dataset.resize);
    select(index);
    if (state.cards[index].locked) return;
    event.preventDefault();
    gesture = {x: event.clientX, y: event.clientY, index, resize, bbox: [...state.draft.items[index].bbox], bounds: board.getBoundingClientRect()};
    board.setPointerCapture(event.pointerId);
  };
  board.onpointermove = event => {
    if (!gesture) return;
    const dx = Math.round(snap((event.clientX - gesture.x) / gesture.bounds.width * 100) / 100 * state.draft.width);
    const dy = Math.round(snap((event.clientY - gesture.y) / gesture.bounds.height * 100) / 100 * state.draft.height);
    const [left, top, right, bottom] = gesture.bbox;
    if (gesture.resize) state.draft.items[gesture.index].bbox = [left, top, limit(right + dx, left + 1, state.draft.width), limit(bottom + dy, top + 1, state.draft.height)];
    else {
      const moveX = limit(dx, -left, state.draft.width - right), moveY = limit(dy, -top, state.draft.height - bottom);
      state.draft.items[gesture.index].bbox = [left + moveX, top + moveY, right + moveX, bottom + moveY];
    }
    changed(); draw();
  };
  board.onpointerup = () => { skipClick = Boolean(gesture); gesture = null; };
  board.onpointercancel = () => { gesture = null; skipClick = true; };
  function resize(width, height) {
    if (!Number.isInteger(width) || !Number.isInteger(height) || Math.min(width, height) < 256 || width % 16 || height % 16 || width * height > 2097152) {
      element('layoutStatus').textContent = '尺寸须为 16 的倍数，每边至少 256，最多 2M 像素。'; return false;
    }
    if (state.cards.some(card => card.locked)) { element('layoutStatus').textContent = '请先解锁区域，再切换比例或像素档位。'; return false; }
    for (const item of state.draft.items) item.bbox = item.bbox.map((value, index) => (index < 2 ? Math.floor : Math.ceil)(value * (index % 2 ? height / state.draft.height : width / state.draft.width)));
    state.draft.width = width; state.draft.height = height;
    element('width').value = width; element('height').value = height;
    element('layoutWidth').value = width; element('layoutHeight').value = height;
    changed(); draw(); return true;
  }
  element('resizeLayout').onclick = () => resize(Number(element('layoutWidth').value), Number(element('layoutHeight').value));
  element('compileLayout').onclick = async () => {
    const previous = version;
    try {
      const response = await window.mossApi.post('/api/layout/compile', {layout: snapshot(), width: state.draft.width, height: state.draft.height});
      if (version !== previous) return;
      element('layoutCompiled').textContent = response.prompt;
      element('layoutStatus').textContent = '官方格式校验通过；生成时服务端会重新编译。';
    } catch (error) { element('layoutStatus').textContent = error.message; }
  };
  element('expandRegion').onclick = async () => {
    const button = element('expandRegion'), previous = version, index = state.selected;
    button.disabled = true;
    element('layoutStatus').textContent = '只扩写当前区域，位置与文字原文保持不变…';
    try {
      const response = await window.mossApi.post('/api/layout/expand', {layout: snapshot(), index, conversation_id: window.mossWorkspace?.current().id});
      if (version !== previous) throw new Error('区域已修改，未覆盖新草稿；请重新扩写。');
      state.draft.items[index].caption = response.caption;
      changed(); select(index);
      element('layoutStatus').textContent = '当前区域扩写完成。';
    } catch (error) { element('layoutStatus').textContent = error.message; }
    finally { button.disabled = false; }
  };
  function snapshot() { return clone(state); }
  window.mossLayout = {load, snapshot, resize, enabled: () => state.enabled, onchange: null};
  load(null);
})();
