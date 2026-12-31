// Single-image offline expansion. No provider settings, vision assets or fallback path.
(() => {
  const $ = id => document.getElementById(id);
  const pref = 'moss-text-engine';
  const toggle = $('teSwitch'), size = $('teLength'), chips = $('tePeople');
  let offline = localStorage.getItem(pref) === 'te';
  let focused = $('prompt');
  for (const field of [$('prompt'), $('expandInstruction')]) {
    field.addEventListener('focus', () => { focused = field; });
  }
  function selection() {
    const terms = mossStudio.snapshot();
    const items = terms.enabled ? terms.items.filter(p => p.kind === 'character' && p.weight > 0)
      .map(({kind, key, slot, weight}) => ({kind, key, slot, weight})) : [];
    return {items, full_tags: !!terms.full_tags};
  }
  function syncPeople(people) {
    chips.replaceChildren();
    if (!offline) return;
    const enabled = people.filter(p => p.active);
    $('teHint').textContent = enabled.length
      ? enabled.length+' 人'+($('fullTags').checked ? ' · 含外观' : '') : '只读文字与已启用的人物';
    for (const p of enabled) {
      const number = '@'+String(p.slot).padStart(2,'0');
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = '@'+p.title;
      button.title = '插入 '+number+' 到上次编辑的位置';
      button.onclick = () => {
        if (busy) return;
        const index = focused.selectionStart, end = focused.selectionEnd;
        const prefix = /\d$/.test(focused.value.slice(0,index)) ? ' ' : '';
        const suffix = /^\d/.test(focused.value.slice(end)) ? ' ' : '';
        focused.setRangeText(prefix+number+suffix,index,end,'end');
        focused.focus();
        focused.dispatchEvent(new Event('input',{bubbles:true}));
      };
      chips.append(button);
    }
  }
  function update() {
    toggle.setAttribute('aria-checked',String(offline));
    toggle.querySelector('span').textContent = offline ? '离线 TE' : '在线 API';
    toggle.title = offline ? '切换为在线 API' : '切换为离线 TE';
    $('plainTools').classList.toggle('te-active',offline);
    size.hidden = $('teInfo').hidden = !offline;
    syncPeople(mossStudio.cast());
  }
  toggle.onclick = () => {
    if (busy) return;
    offline = !offline;
    localStorage.setItem(pref, offline ? 'te' : 'api');
    update();
    setExpandStatus(offline ? '离线扩写沿用附加微调，不联网、不识图。' : '已切回在线扩写。');
  };
  function lock(working) {
    toggle.disabled = size.disabled = working;
    for (const button of document.querySelectorAll('#expandModes [data-mode]')) button.disabled = working;
  }
  async function expand({mode, draft, instruction, signal, revision}) {
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), x=>x.toString(16).padStart(2,'0')).join('');
    const terms = selection();
    const started = Date.now();
    const cancel = () => post('/api/te-lab/cancel',{id}).catch(()=>{});
    signal.addEventListener('abort', cancel, {once:true});
    const tick = () => setExpandStatus('离线 TE · 加载与扩写中 '+Math.floor((Date.now()-started)/1000)+' 秒');
    tick();
    const timer = setInterval(tick,1000);
    try {
      const result = await api('/api/te-lab/expand', {method:'POST',signal,
        body:JSON.stringify({id,mode,text:draft,focus:instruction,length:size.value,terms})});
      if (JSON.stringify(terms)!==JSON.stringify(selection())) throw new Error('人物选择已变化，保留当前原稿。');
      const note = ['离线 TE',result.seconds+' 秒',...(result.warnings||[])].join(' · ');
      return {edited:result.prompt,captionRevision:revision,extraNote:' · '+note};
    } finally {
      clearInterval(timer);
      signal.removeEventListener('abort',cancel);
    }
  }
  window.mossTE = {enabled:()=>offline, expand, syncPeople, lock};
  update();
})();
