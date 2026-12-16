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
  const snap = value => Math.round(value);
  function fresh() {
    return {enabled: false, selected: 0, cards: [], draft: {width: Number(element('width').value), height: Number(element('height').value), bbox_coord_space: 'abs', bbox_format: 'xyxy', summary: {caption: '', canvas: 'single'}, items: []}};
  }
  function changed(dirty=true) {
    if (dirty && state.scene?.result) state.scene.outdated=true;
    if (!batch && dirty) element('queueStatus').textContent='';
    if (state.scene) element('resultNotice').hidden=!(state.scene.useResult && state.scene.outdated);
    version++;
    element('layoutStatus').textContent = '';
    element('layoutCompiled').textContent = '';
    if (window.mossLayout?.onchange) window.mossLayout.onchange();
  }
  function updateMode() {
    panel.hidden = !state.enabled;
    element('plainTools').hidden = state.enabled;
    element('modeBoard').setAttribute('aria-pressed',String(state.enabled));
    element('modePrompt').setAttribute('aria-pressed',String(!state.enabled));
    element('selectedTermCount').hidden = state.enabled;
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
    board.style.setProperty('--ratio',state.draft.width/state.draft.height);
    board.style.aspectRatio = `${state.draft.width} / ${state.draft.height}`;
    boxes.replaceChildren();
    for (let index = 0; index < state.draft.items.length; index++) {
      const item = state.draft.items[index], card = state.cards[index];
      if (card.free) continue;
      const box = document.createElement('button');
      const portrait=actor(card)?.image;
      if (card.asset || portrait) {
        const img = document.createElement('img');
        img.src=card.asset?thumb(card.asset):portrait;img.alt='';img.draggable=false;
        img.onerror=()=>{img.hidden=true;box.title='图片已失效，请重新引用';};
        box.append(img);
      }
      box.type = 'button';
      box.className = 'regionBox' + (!whole && state.selected === index ? ' selected' : '') + (!card.enabled ? ' regionDisabled' : '');
      box.dataset.index = index;
      box.setAttribute('aria-label', `选择区域 ${index + 1} ${card.name}`);
      const [left, top, right, bottom] = item.bbox;
      Object.assign(box.style, {left: `${left / state.draft.width * 100}%`, top: `${top / state.draft.height * 100}%`, width: `${(right - left) / state.draft.width * 100}%`, height: `${(bottom - top) / state.draft.height * 100}%`});
      const label = document.createElement('span');
      label.className = 'regionLabel';
      label.textContent = `${actor(card) ? titleOf(card) : (index+1)+" · "+card.name}${card.locked ? ' 🔒' : ''}`;
      box.append(label);
      if (!whole && state.selected === index && !card.locked) {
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
    element('layoutSize').textContent = `${state.draft.width} × ${state.draft.height} · 抽象坐标 0–100，按 1% 吸附`;
    window.mossResolution?.sync(Number(element('width').value), Number(element('height').value));
  }
  const ui = element;
  let whole = true, session = 0, batch = null, uploadTarget, uploading = false;
  const types = {character:'人物', object:'物体', environment:'环境', element:'通用元素', text:'文字'};
  const uid = () => Array.from(crypto.getRandomValues(new Uint32Array(3)), x => x.toString(36)).join('-');
  const current = () => whole ? state.scene : state.cards[state.selected];
  const subject = card => card === state.scene ? state.draft.summary : state.draft.items[state.cards.indexOf(card)];
  const references = () => [state.scene, ...state.cards];
  const status = message => { ui('layoutStatus').textContent = message; };
  let undo=null;
  const stages=new WeakMap();
  const thumb = name => '/api/layout/thumb/' + encodeURIComponent(name);
  let roster=new Map();
  const actor = card => roster.get(card.person);
  const titleOf = card => actor(card)?.title || card.name || types[card.role];
  const placed = p => state.cards.some(c=>c.person===p.key);
  const available = () => [...roster.values()].filter(p=>p.active&&!placed(p));
  function setPeople(people) {
    const before=roster;
    if (before.size===people.length && people.every(p=>{
      const prev=before.get(p.key);
      return prev && prev.slot===p.slot && prev.active===p.active && prev.image===p.image && prev.title===p.title;
    })) return;
    roster=new Map(people.map(p=>[p.key,p]));
    for (const card of state.cards) {
      if (!card.person) continue;
      const old=before.get(card.person), p=actor(card);
      if (!p) {
        delete card.person; if(card.result)state.scene.useResult=false; touch(card);
      } else if (old && old.active!==p?.active) touch(card);
    }
    if (state.enabled) {
      ui('layoutCompiled').textContent='';
      refreshPicker(); draw(); renderCards();
      ui('anchorTitle').textContent=whole?'整体画面':titleOf(current());
    }
  }
  function refreshPicker() {
    const c=current(), p=actor(c);
    ui('personPicker').hidden=whole||c.role!=='character';
    ui('pickPerson').textContent=p?p.title+(p.active?'':' · 停用'):'自定义人物 · 选择角色';
    ui('personChoices').hidden=true;
    ui('pickPerson').setAttribute('aria-expanded','false');
    const add=ui('placePeople'), count=available().length;
    add.hidden=!count;
    add.textContent='放入未使用人物 · '+count;
    const ref=ui('relationPerson');
    ref.replaceChildren(new Option('@ 人物',''));
    for (const person of roster.values()) {
      if (person.active && state.cards.some(c=>c.person===person.key && c.enabled))
        ref.add(new Option(person.title,String(person.slot)));
    }
    ref.hidden=ref.options.length===1;
  }
  ui('pickPerson').onclick=()=>{
    const list=ui('personChoices');
    list.hidden=!list.hidden;
    ui('pickPerson').setAttribute('aria-expanded', String(!list.hidden));
    if (list.hidden) return;
    list.replaceChildren();
    function choice(label, image, action) {
      const b=document.createElement('button');
      b.type='button'; b.textContent=label; b.onclick=action;
      if (image) {
        const img=new Image(); img.loading='lazy';img.src=image;img.alt='';
        img.onerror=()=>img.remove(); b.prepend(img);
      }
      list.append(b);
    }
    choice('自定义人物','',()=>bindPerson(null));
    for (const p of roster.values())
      choice(p.title+(placed(p)?' · 已使用':'')+(p.active?'':' · 停用'),p.image,()=>bindPerson(p));
    choice('＋ 前往知识库','',()=>{refreshPicker();ui('kbEntry').click();});
  };
  function bindPerson(p) {
    const c=current();
    if (p?.key===c.person) {refreshPicker();return;}
    if (p && (subject(c).caption.trim() || c.result) && c.person &&
        !confirm('更换人物会保留原描述，请检查旧人物特征。继续？')) return;
    if (p) c.person=p.key; else delete c.person;
    if(c.result)state.scene.useResult=false;
    touch(c);select(state.selected);
  }
  function linkRelation(scene,text) {
    scene.relation=text;
    const links={};
    for (const m of text.matchAll(/@(\d{1,2})(?!\d)/g)) {
      const n=Number(m[1]), key=scene.links?.[n] || [...roster.values()].find(p=>p.slot===n)?.key;
      if (key) links[n]=key;
    }
    scene.links=links;
  }
  ui('relationPerson').onchange=e=>{
    const field=ui('sceneRelation'), n=e.target.value;
    if (!n) return;
    field.setRangeText('@'+n.padStart(2,'0'),field.selectionStart,field.selectionEnd,'end');
    field.dispatchEvent(new Event('input'));field.focus();e.target.value='';
  };
  ui('placePeople').onclick=()=>{
    const pending=available(), room=32-state.cards.length;
    if (pending.length>room) {status('剩余区域不足，请先释放画布空间');return;}
    if (!pending.length) return;
    const {width,height}=state.draft;
    const cols=pending.length<=3 ? pending.length : Math.min(pending.length, Math.max(1,Math.round(Math.sqrt(pending.length*width/height*1.45))));
    const rows=Math.ceil(pending.length/cols);
    for(const [i,p] of pending.entries()){
      const c=addRegion('character',null,null,true);
      c.person=p.key;
      const row=Math.floor(i/cols), across=Math.min(cols,pending.length-row*cols);
      setGeometry({x:50+(i%cols-(across-1)/2)*100/cols, y:(row+.5)*100/rows,
        width:Math.min(58,90/cols), height:86/rows});
    }
    changed();select(state.selected,false);
  };

  function touch(card) {
    stages.delete(card);
    changed();
  }
  function badge(card) {
    return stages.get(card) || (card.asset ? (card.skip ? '已跳过' : card.facts ? '已识图' : '待识图') : '');
  }
  function renderCards() {
    cards.replaceChildren();
    for (const [i, card] of references().entries()) {
      const b = document.createElement('button');
      b.className = 'regionTab' + (card === current() ? ' selected' : '');
      b.textContent = [i ? titleOf(card) : '整体画面', card.enabled === false ? '停用' : badge(card)].filter(Boolean).join(' · ');
      b.setAttribute('aria-pressed', String(card === current()));
      b.onclick = () => select(i-1);
      cards.append(b);
    }
    ui('boardEmpty').hidden = state.cards.some(c => !c.free);
    ui('retryRegions').hidden=!!batch || !scans().some(c=>stages.get(c)==='失败');
    ui('scanAll').hidden=!!batch||!scans().length;
    ui('stopRegions').hidden=!batch;
    for(const id of ['expandBoard','scanOne','scanAll','retryRegions','undoBoard'])
      ui(id).disabled=!!batch||uploading;
    ui('anchorStatus').textContent=badge(current());
  }
  function select(index, open=true) {
    whole = index < 0 || !state.cards.length;
    if (!whole) state.selected = index;
    const card = current(), item = subject(card);
    if (open) {
      panel.classList.add('editing');
      ui('anchorPanel').scrollTop = 0;
    }
    ui('sceneFields').hidden = !whole;
    selectedPanel.hidden = ui('regionOptions').hidden = whole;
    ui('anchorTitle').textContent = whole ? '整体画面' : titleOf(card);
    refreshPicker();
    ui('anchorNote').value = card.note || '';
    ui('anchorClear').hidden = ui('anchorThumb').hidden = !card.asset;
    if (card.asset) ui('anchorThumb').src = thumb(card.asset);
    else ui('anchorThumb').removeAttribute('src');
    ui('anchorPick').textContent = card.asset ? '替换图片' : '添加参考图';
    renderResults();
    summary.value = state.draft.summary.caption;
    ui('sceneRelation').value = state.scene.relation || '';
    if (!whole) {
      ui('regionName').value = card.name;
      ui('regionType').value = card.role;
      ui('regionCaption').value = item.caption;
      ui('regionText').value = item.text || '';
      ui('regionTextField').hidden = item.label !== 'text';
      ui('regionCaption').placeholder = ({text:'字体、颜色和排版，原文单独填写',element:'例如一根带金色尖端的白羽毛，保留数量和特征'})[card.role] || '描述这个区域，或用参考图扩写';
      ui('regionOn').checked = card.enabled;
      ui('regionLock').checked = card.locked;
      ui('elementScope').hidden = card.role !== 'element';
      ui('elementPinned').checked = !card.free;
      ui('scopeHint').textContent = card.free ? '融入整体，保留数量与特征' : '拖动框定位';
      ui('geometryOptions').hidden = ui('lockWrap').hidden = !!card.free;
    }
    renderCards(); draw();
    if (open) {
      const selected=cards.querySelector('.selected');
      cards.scrollLeft=Math.max(0,selected.offsetLeft-cards.firstElementChild.offsetLeft-cards.firstElementChild.offsetWidth-8);
      cards.scrollTop=selected.offsetTop-cards.firstElementChild.offsetTop;
    }
  }
  function load(value) {
    session++; gesture=null; stop();undo=null;
    state = value ? clone(value) : fresh();
    state.scene ||= {};
    state.cards.forEach((card,i) => {card.uid ||= uid(); card.role ||= state.draft.items[i].label;});
    version++;
    status(''); ui('layoutCompiled').textContent = ''; ui('queueStatus').textContent = '';
    if (state.enabled) {
      ui('width').value = state.draft.width;
      ui('height').value = state.draft.height;
    }
    panel.classList.remove('editing');
    updateMode(); select(state.cards.length ? state.selected : -1, false);
  }
  toggle.onchange = () => {
    state.enabled = toggle.checked;
    if (state.enabled) {
      if (!state.cards.length) {
        state.draft.width = Number(ui('width').value);
        state.draft.height = Number(ui('height').value);
      }
      ui('width').value = state.draft.width;
      ui('height').value = state.draft.height;
    } else { session++; stop(); ui('queueStatus').textContent=''; panel.classList.remove('editing'); }
    changed(false); updateMode(); select(whole ? -1 : state.selected, false);
  };
  ui('modeBoard').onclick = () => { if (!toggle.checked) toggle.click(); };
  ui('modePrompt').onclick = () => { if (toggle.checked) toggle.click(); };
  ui('closeAnchor').onclick = () => panel.classList.remove('editing');
  function bind(id, change) {
    ui(id).oninput = event => {
      const c = current();
      change(c,subject(c),event.target.value);
      touch(c); renderCards();
    };
  }
  bind('layoutSummary', (c,item,v) => {item.caption=v;});
  bind('sceneRelation', (c,item,v) => {linkRelation(c,v);});
  bind('anchorNote', (c,item,v) => {c.note=v;});
  bind('regionCaption', (c,item,v) => {item.caption=v;});
  bind('regionText', (c,item,v) => {item.text=v;});
  bind('regionName', (c,item,v) => {c.name=v; ui('anchorTitle').textContent=titleOf(c); draw();});
  function addRegion(role='object', point, asset, defer=false) {
    if (state.cards.length >= 32) {status('最多 32 个区域');return;}
    const index=state.cards.length;
    const card={uid:uid(), name:types[role]+' '+(index+1), role, enabled:true,locked:false,free:role==='element'};
    if (asset) card.asset=asset;
    const item={label:['element','environment'].includes(role)?'object':role, caption:'',bbox:[0,0,1,1]};
    if (role==='text') item.text='';
    state.cards.push(card);state.draft.items.push(item);state.selected=index;
    const x= index===0 && !asset ? 50 : [25,75,50][index%3];
    setGeometry({x:point?.x ?? x,y:point?.y ?? (role==='text'?15:50),width:role==='text'?75:role==='element'?18:40,height:role==='text'?16:role==='element'?18:60});
    if (!defer) {changed(); select(index);}
    return card;
  }
  ui('addRegion').onclick = () => addRegion();
  ui('elementAdd').onclick = () => addRegion('element');
  ui('textAdd').onclick = () => addRegion('text');
  ui('elementPinned').onchange = e => {
    const c=current();c.free=!e.target.checked;c.locked=false;touch(c);select(state.selected);
  };
  ui('regionType').onchange = e => {
    const c=current(), item=subject(c), role=e.target.value;
    if (item.text && role!=='text' && !confirm('切换类型将清除文字原文，继续？')) {e.target.value=c.role;return;}
    if (c.name===types[c.role]+' '+(state.selected+1)) c.name=types[role]+' '+(state.selected+1);
    if(role!=='character') delete c.person;
    c.role=role;c.free=role==='element';clearScan(c);
    if(c.result)state.scene.useResult=false;
    if(c.free)c.locked=false;
    item.label=['element','environment'].includes(role)?'object':role;
    if (role==='text') item.text ||= ''; else delete item.text;
    touch(c); select(state.selected);
  };
  ui('regionOn').onchange = e => {const c=current(); c.enabled=e.target.checked;touch(c);refreshPicker();renderCards();draw();};
  ui('regionLock').onchange = e => {current().locked=e.target.checked;changed();draw();};
  ui('deleteRegion').onclick = () => {
    if(!confirm('删除这个区域？资产库原图会保留。'))return;
    state.cards.splice(state.selected,1);state.draft.items.splice(state.selected,1);
    state.selected=Math.max(0,state.selected-1);changed();select(state.cards.length ? state.selected : -1);
  };

  function place(event) {
    if (skipClick) { skipClick = false; return; }
    const bounds = board.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const x = limit(snap((event.clientX - bounds.left) / bounds.width * 100), 0, 100);
    const y = limit(snap((event.clientY - bounds.top) / bounds.height * 100), 0, 100);
    if (state.cards.length && element('layoutPlacement').value==='move' && (whole || current().free || (window.innerWidth<960 && panel.classList.contains('editing')))) {
      panel.classList.remove('editing');return;
    }
    if (element('layoutPlacement').value === 'new' || !state.cards.length) {
      if (state.cards.length >= 32) { element('layoutStatus').textContent = '最多 32 个区域。'; return; }
      addRegion();
    }
    if (state.cards[state.selected].locked) { element('layoutStatus').textContent = '本区域已锁定，请先解锁。'; return; }
    const preset = element('regionSizePreset').value;
    const sizes = {small: [25, 30], medium: [40, 55], large: [65, 80]};
    const current = geometry();
    const [width, height] = sizes[preset] || [current.width, current.height];
    setGeometry({x, y, width, height}); changed(); draw();
    select(state.selected);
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
    if ((state.cards.length || state.scene.result || state.draft.summary.caption) && !confirm('用左右分区示例替换当前画布草稿？')) return;
    const width = state.draft.width, height = state.draft.height;
    stop();undo=null;state.scene={};
    state.draft.summary.caption = 'Minimalist studio still life on ivory, soft daylight and gentle shadows.';
    state.draft.items = [
      {label: 'object', caption: 'One red apple with a brown stem, smooth red skin and a soft contact shadow.', bbox: [Math.round(width * .08), Math.round(height * .25), Math.round(width * .45), Math.round(height * .85)]},
      {label: 'object', caption: 'One blue ceramic cup with a single curved handle, glossy blue glaze and a soft contact shadow.', bbox: [Math.round(width * .55), Math.round(height * .25), Math.round(width * .92), Math.round(height * .85)]}];
    state.cards = [{name: '红苹果', enabled: true, locked: false}, {name: '蓝杯子', enabled: true, locked: false}];
    state.cards.forEach(c=>{c.role='object';c.uid=uid();});
    state.selected=0; changed(); select(0);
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
    select(index,false);
    if (state.cards[index].locked) {select(index);skipClick=true;return;}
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
    gesture.moved=!!(dx||dy); changed(); draw();
  };
  board.onpointerup = () => { skipClick = Boolean(gesture); if(gesture && !gesture.moved) select(gesture.index); gesture = null; };
  board.onpointercancel = () => { gesture = null; skipClick = true; };
  function resize(width, height) {
    if (!Number.isInteger(width) || !Number.isInteger(height) || Math.min(width, height) < 256 || width % 16 || height % 16 || Math.max(width,height)>4096 || width * height > 4194304) {
      element('layoutStatus').textContent = '尺寸须为 16 的倍数，每边至少 256，最多 4M 像素。'; return false;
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
      const response = await window.mossApi.post('/api/layout/compile', {layout: snapshot(), terms:window.mossStudio?.snapshot(), width: state.draft.width, height: state.draft.height});
      if (version !== previous) return;
      element('layoutCompiled').textContent = response.prompt;
      element('layoutStatus').textContent = '官方格式校验通过；生成时服务端会重新编译。';
    } catch (error) { element('layoutStatus').textContent = error.message; }
  };
  function attach(card, name) {
    if (!references().includes(card)) return;
    if (name) card.asset=name; else delete card.asset;
    clearScan(card);touch(card);
    if (card===current()) select(whole?-1:state.selected);
    else {draw();renderCards();}
  }
  function pick(target) {
    uploadTarget=target;
    ui('anchorInput').multiple=!target;
    ui('anchorInput').click();
  }
  ui('anchorThumb').onerror=()=>{ui('anchorThumb').hidden=true;status('参考图失效，请重新引用或解除引用');};
  ui('anchorPick').onclick=()=>pick(current());
  ui('anchorAdd').onclick=()=>pick(null);
  ui('anchorClear').onclick=()=>attach(current(),null);
  ui('anchorLibrary').onclick=()=>{
    const target=current();
    window.mossAnchors.choose(asset=>attach(target,asset.name));
  };
  async function upload(files, target, point) {
    if (uploading || !state.enabled) return;
    const run=session;
    uploading=true;renderCards();
    try {
      for (const file of files) {
        if (!file.type.startsWith('image/')) continue;
        if (!target && state.cards.length >= 32) {status('最多 32 个区域');break;}
        status('保存参考图…');
        const asset=await window.mossAnchors.save(file);
        if (run!==session || !state.enabled) return;
        if (target) {attach(target,asset.name);break;}
        addRegion('character',point,asset.name);
        point=null;
      }
      if(run===session)status('');
    } catch(e) {if(run===session)status(e.message);}
    finally {uploading=false;renderCards();}
  }
  ui('anchorInput').onchange=e=>{
    upload(Array.from(e.target.files),uploadTarget);e.target.value='';
  };
  board.ondragover=e=>{e.preventDefault();board.classList.add('dropping');};
  board.ondragleave=()=>board.classList.remove('dropping');
  board.ondrop=e=>{
    e.preventDefault(); board.classList.remove('dropping');
    const r=board.getBoundingClientRect();
    upload(Array.from(e.dataTransfer.files),null,{x:100*(e.clientX-r.left)/r.width,y:100*(e.clientY-r.top)/r.height});
  };
  document.addEventListener('paste',e=>{
    if (!state.enabled || panel.closest('[hidden]') || document.querySelector('dialog[open]'))return;
    const files=Array.from(e.clipboardData?.files||[]).filter(f=>f.type.startsWith('image/'));
    if (files.length) {e.preventDefault();upload(files,ui('anchorPanel').contains(e.target)?current():null);}
  });
  const activeCards=()=>references().filter(c=>c.enabled!==false);
  const scans=()=>activeCards().filter(c=>c.asset&&!c.skip);
  function scanSpec(c) {
    return {asset:c.asset, role:c.role||'scene', scanKey:c.scanKey, facts:!!c.facts};
  }
  function clearScan(c) {
    delete c.facts;delete c.scanKey;delete c.skip;delete c.done;
  }
  function renderResults() {
    const c=current(), s=state.scene;
    ui('scanOne').hidden=ui('omitScan').hidden=!c.asset;
    ui('scanOne').textContent=c.facts?'重新识图':'识图';
    ui('skipScan').checked=!!c.skip;
    ui('observations').hidden=!c.facts;
    ui('observedText').textContent=c.facts||'';
    ui('boardOutput').hidden=c.result===undefined;
    ui('resultText').value=c.result||'';
    ui('useOutput').hidden=s.result===undefined;
    ui('resultNotice').hidden=!(s.useResult&&s.outdated);
    ui('useResult').checked=!!s.useResult;
    ui('undoBoard').hidden=!undo;
    ui('boardMode').value=s.mode||'custom';
    ui('boardSearch').checked=!!s.search;
    ui('boardInstruction').value=s.direction||'';
    ui('boardInstruction').placeholder=s.mode==='edit'?'填写整体微调要求':'补充方向（可选）';
    ui('expandBoard').textContent=s.mode==='edit'?'整体微调':'整体扩写';
  }
  function stop() {
    if (batch) {batch.cancel=true; ui('queueStatus').textContent='当前请求结束后停止';}
  }
  function keep(job) {
    return job.session===session && state.enabled && !job.cancel;
  }
  function applyOutput(data) {
    const enabled=state.cards.map((c,i)=>[c,'R'+(i+1)]).filter(([c])=>c.enabled!==false);
    if (!data.summary?.trim() || Object.keys(data.captions||{}).length!==enabled.length ||
        enabled.some(([,id])=>!data.captions[id]?.trim())) throw new Error('扩写结果不完整，已保留原结果');
    undo={scene:state.scene, use:state.scene.useResult, values:activeCards().map(c=>[c,c.result])};
    state.scene.result=data.summary;
    state.scene.useResult=true;state.scene.outdated=false;
    for(const [c,id] of enabled)c.result=data.captions[id];
    changed(false); renderResults();
    ui('boardOutput').open=true;
  }
  ui('undoBoard').onclick=()=>{
    if (!undo || state.scene!==undo.scene) return;
    for(const [c,value] of undo.values)c.result=value;
    state.scene.useResult=undo.use;state.scene.outdated=true;undo=null;
    ui('queueStatus').textContent='已还原上次扩写前的结果';
    changed();renderResults();
  };
  ui('useResult').onchange=e=>{state.scene.useResult=e.target.checked;changed(false);};
  ui('resultText').oninput=e=>{current().result=e.target.value;changed(false);};
  ui('boardMode').onchange=e=>{state.scene.mode=e.target.value;changed(false);renderResults();};
  ui('boardSearch').onchange=e=>{state.scene.search=e.target.checked;changed(false);};
  ui('boardInstruction').oninput=e=>{state.scene.direction=e.target.value;changed();};
  ui('boardInstruction').onkeydown=e=>{
    if(e.key==='Enter'&&!e.isComposing){e.preventDefault();ui('expandBoard').click();}
  };
  ui('skipScan').onchange=e=>{
    const c=current();c.skip=e.target.checked;touch(c);renderCards();
  };
  async function run(targets, expand=false, force=false) {
    if (batch || uploading) return;
    if (expand && state.scene.mode==='edit'&&!state.scene.direction?.trim()) {
      status('请填写微调指令');ui('boardInstruction').focus();return;
    }
    const job={session,cancel:false};
    const progress=ui('queueStatus'), post=window.mossApi.post;
    const specs=targets.map(scanSpec);
    if (expand) {
      const missing=state.draft.items.findIndex((item,i)=>state.cards[i].enabled!==false &&
        item.label==='text'&&!item.text?.trim());
      if(missing>=0){status('请填写第 '+(missing+1)+' 区的文字原文');select(missing);return;}
    }
    const terms=window.mossStudio?.snapshot();
    const unchanged=()=>JSON.stringify(terms)===JSON.stringify(window.mossStudio?.snapshot());
    let expected=version, complete=0, errors=[];
    batch=job;status('');renderCards();
    progress.textContent=targets.length?'检查参考图…':'准备扩写…';
    try {
      const pending=!targets.length||force ? targets.map((_,i)=>i) :
        (await post('/api/layout/pending',{cards:specs})).pending;
      if(!keep(job))return;
      for (const c of targets) stages.delete(c);
      const valid=i=>references().includes(targets[i])&&targets[i].enabled!==false&&
        targets[i].asset===specs[i].asset&&(targets[i].role||'scene')===specs[i].role&&!targets[i].skip;
      for (const i of pending) if(valid(i)) stages.set(targets[i],'排队');
      for (const [n,i] of pending.entries()) {
        if(!keep(job))return;
        const c=targets[i];
        if(!valid(i))continue;
        const name=c===state.scene?'整体画面':titleOf(c);
        stages.set(c,'识图中');renderCards();
        progress.textContent='识图 '+(n+1)+' / '+pending.length+' · '+name;
        try {
          const result=await post('/api/layout/scan',{...specs[i],force});
          if(job.session!==session || !state.enabled)return;
          if(!valid(i))continue;
          c.facts=result.facts;c.scanKey=result.scanKey;
          stages.delete(c);complete++;changed();expected++;
          if(c===current())renderResults();
        } catch(e) {
          if(!keep(job))return;
          if(!valid(i))continue;
          stages.set(c,'失败');errors.push(name+' · '+e.message);
        }
      }
      if(!keep(job))return;
      if(errors.length)throw new Error(errors[0]+'。可重试或在对应区域勾选跳过识图');
      if(!expand) {
        progress.textContent=complete?'已识别 '+complete+' 张':'已复用识图结果';
        return;
      }
      if(expected!==version||!unchanged())throw new Error('画布或词条有修改，请重新扩写');
      progress.textContent='正在整体扩写…';
      const data=await post('/api/layout/whole',{layout:snapshot(),terms});
      if(!keep(job))return;
      if(expected!==version||!unchanged())throw new Error('画布或词条有修改，未覆盖当前内容');
      applyOutput(data);
      progress.textContent='已完成 · 整体画面和 '+Object.keys(data.captions).length+' 个区域';
    }catch(e){
      if(keep(job)){progress.textContent='';status(e.message);}
    }finally{
      for(const c of targets)if(['排队','识图中'].includes(stages.get(c)))stages.delete(c);
      batch=null;renderCards();
      if(job.session===session&&job.cancel)progress.textContent='已停止';
    }
  }
  ui('scanOne').onclick=()=>{
    const c=current();if(c.skip){c.skip=false;changed();renderResults();}
    run([c],false,!!c.facts);
  };
  ui('scanAll').onclick=()=>run(scans());
  ui('retryRegions').onclick=()=>run(scans().filter(c=>stages.get(c)==='失败'));
  ui('stopRegions').onclick=stop;
  ui('expandBoard').onclick=()=>run(scans(),true);


  function snapshot() { return clone(state); }
  window.mossLayout = {setPeople, load, snapshot, resize, enabled: () => state.enabled, pending: () => !!batch || uploading, onchange: null};
  load(null);
})();
