(() => {
  const $=id=>document.getElementById(id), {api,post}=window.mossApi;
  const endpoint='/api/albums';
  const busy=new Set(['starting','planning','expanding','encoding','waiting','rendering']);
  let mode='shelf', current=null, filter='all', page=1, timer, serial=0, editing=null, source=null, sending=false;
  function node(tag, text, cls) {
    const el=document.createElement(tag); el.textContent=text;
    if(cls) el.className=cls;
    return el;
  }
  function button(label,action) {
    const el=node('button',label);el.type='button';el.onclick=action;return el;
  }
  function cover(id) {
    if(!id) return node('span','✧','empty-cover');
    const image=document.createElement('img');
    image.alt='';image.loading='lazy';image.src='/api/gallery/'+id+'/thumbnail';
    return image;
  }
  function report(err) {
    $('albumError').textContent=err.message||String(err);
  }
  const picked=new Map();
  let selecting=false, visible=[], activeGrid=null, operation=false;
  const tools=node('div','','album-row');
  tools.id='pictureSelection';
  const toggle=button('多选',()=>{selecting=!selecting;picked.clear();paint();});
  const all=button('选本页',()=>{
    const deselect=visible.every(i=>picked.has(i.id));
    for(const item of visible)deselect?picked.delete(item.id):picked.set(item.id,item);
    paint();
  });
  const clear=button('清空',()=>{picked.clear();paint()});
  const manage=button('管理',()=>selectionMenu());
  manage.className='primary';
  tools.append(toggle,all,clear,manage);
  function resetSelection(){
    picked.clear();selecting=false;activeGrid=null;visible=[];tools.remove();
  }
  function paint(){
    toggle.textContent=selecting?'退出多选':'多选';
    for(const b of [all,clear,manage])b.hidden=!selecting;
    all.textContent=visible.length&&visible.every(i=>picked.has(i.id))?'取消本页':'选本页';
    manage.disabled=!picked.size||operation;
    manage.textContent='管理所选 · '+picked.size;
    if(!activeGrid)return;
    activeGrid.classList.toggle('choosing',selecting);
    for(const el of activeGrid.querySelectorAll('[data-pick-id]')){
      if(selecting)el.setAttribute('aria-pressed',String(picked.has(el.dataset.pickId)));
      else el.removeAttribute('aria-pressed');
    }
  }
  function bindGrid(grid,items){
    activeGrid=grid;visible=items;
    grid.before(tools);
    for(const [i,el] of [...grid.querySelectorAll('.thumbnailButton')].entries()){
      el.dataset.pickId=items[i].id;
    }
    if(!grid.dataset.multi){
      grid.dataset.multi='true';
      grid.addEventListener('click',e=>{
        if(!selecting||grid!==activeGrid)return;
        const el=e.target.closest('[data-pick-id]');
        if(!el)return;
        e.preventDefault();e.stopImmediatePropagation();
        const item=visible.find(i=>i.id===el.dataset.pickId);
        if(!item)return;
        picked.has(item.id)?picked.delete(item.id):picked.set(item.id,item);
        paint();
      },true);
    }
    paint();
  }
  function selectionMenu(){
    const items=[...picked.values()];
    if(!items.length||operation)return;
    const count=items.length, ids=items.map(i=>i.id).sort();
    const own=items.every(i=>!i.ref);
    async function apply(op,target){
      if(operation)return;
      const data={op,items:items.map(({id,owner})=>({id,owner})),target};
      if(op==='delete'){
        if(!confirm('永久删除这 '+count+' 张原图及参数？此操作无法撤销。'))return;
        data.confirm=ids;
      }
      operation=true;paint();
      try{
        await post('/api/gallery/bulk',data);
        if(op==='delete')for(const id of ids)window.mossWorkspace.imageDeleted(id+'.png');
        menu.close();picked.clear();selecting=false;
        if(mode==='detail')await refresh();else await window.mossMedia.refresh();
      }finally{operation=false;paint()}
    }
    async function targets(op){
      const {items:books}=await api(endpoint);
      choose(op==='move'?'移动原图':'引用到画册','已选 '+count+' 张。引用不会复制文件。');
      for(const a of books)if(items.some(i=>i.owner!==a.id))option(a.name,()=>apply(op,a.id));
      if(op==='move'&&items.some(i=>i.owner))option('未分类',()=>apply(op,null));
      if(!choices.children.length)$('choiceHint').textContent='暂无其他普通画册。';
    }
    choose('已选 '+count+' 张',own?'锁定的原图不会被永久删除。':'引用可移出本册，不能从这里删除原图。');
    for(const [op,label] of [['star','收藏'],['unstar','取消收藏'],['lock','锁定'],['unlock','解锁']])
      option(label,()=>apply(op));
    if(own)option('移动到…',()=>targets('move'));
    if(!items.some(i=>i.private))option('引用到…',()=>targets('link'));
    if(items.every(i=>i.ref))option('移出本册引用',()=>apply('unlink',current.id));
    if(own&&!items.some(i=>i.locked))option('永久删除所选…',()=>apply('delete'),true);
  }


  function setMode(next) {
    resetSelection();
    clearTimeout(timer);serial++;mode=next;
    $('albumError').textContent='';
    const grid=['all','locked','stars','loose'].includes(mode);
    $('galleryOriginal').hidden=!grid;
    $('looseFilter').hidden=!['all','loose'].includes(mode);
    $('albumDetail').hidden=mode!=='detail';
    $('albumShelf').hidden=!['shelf','temp'].includes(mode);
    $('tempNote').hidden=mode!=='temp';
    for(const b of document.querySelectorAll('[data-gallery]'))
      b.setAttribute('aria-pressed',String(mode===b.dataset.gallery||(mode==='loose'&&b.id==='albumAll')));
    $('albumHome').setAttribute('aria-pressed',String(mode==='shelf'));
    $('albumTemp').setAttribute('aria-pressed',String(mode==='temp'));
    $('gallery').replaceChildren();
  }
  function again(fn) {
    clearTimeout(timer);
    if(!$('galleryPage').hidden)timer=setTimeout(fn,2500);
  }
  async function shelf(temporary=false) {
    if($('galleryPage').hidden)return;
    setMode(temporary?'temp':'shelf');current=null;$('albumShelf').replaceChildren();
    const token=serial;
    try{
      const {items}=await api(endpoint+(temporary?'?temporary=1':''));
      if(serial!==token)return;
      const list=$('albumShelf');list.replaceChildren();
      if(!items.length)list.append(node('p',temporary?'暂无临时画册。':'从新建画册开始创作。'));
      for(const a of items) {
        const card=button('',()=>open(a.id));
        card.append(cover(a.cover),node('strong',a.name),node('span',a.count+' 张'+(a.fixed?' · 主题抽卡':'')+(a.id===window.mossWorkspace.current().id?' · 当前':'')));
        if(a.batch && a.batch.status!=='finished')card.append(node('small',a.batch.message));
        list.append(card);
      }
      if(items.some(a=>busy.has(a.batch?.status)))again(()=>shelf(temporary));
    }catch(e){report(e);}
  }
  async function open(id) {
    setMode('detail');current=null;filter='all';page=1;
    $('albumDetail').hidden=true;
    $('albumPictures').replaceChildren();delete $('albumPictures').dataset.signature;
    noteLinks.clear();$('albumNote').value='';$('albumAmount').value=5;$('albumLog').open=false;
    await refresh(id,true);
  }
  async function refresh(id=current?.id,init=false) {
    if(!id||mode!=='detail'||$('galleryPage').hidden)return;
    if(sending){again(()=>refresh(id,init));return;}
    const token=++serial;
    try {
      const a=await api(endpoint+'/'+id);
      if(token!==serial)return;
      $('albumError').textContent='';
      show(a,init);
    }catch(e){if(token===serial){report(e);again(()=>refresh(id,init));}}
  }
  const engine=$('albumEngine');
  function batchEngine() {
    if(engine.value!=='follow')return engine.value;
    if(!window.mossTE)return null;
    return window.mossTE.enabled()?'te':'api';
  }
  function engineInfo() {
    const value=batchEngine(), follow=engine.value==='follow';
    $('albumEngineInfo').textContent='主题抽卡（测试中） · '+(follow?'跟随主页 · ':'')+(!value?'请选择扩写方式':value==='te'
      ?'离线 TE · 本地规划和扩写，沿用附加微调。'
      :'在线 API · 预览和扩写会调用接口，可能计费。');
  }
  engine.onchange=engineInfo;
  function show(a,init=false) {
    if(mode!=='detail')return;
    current=a;$('albumDetail').hidden=false;
    const b=a.batch, active=busy.has(b?.status), held=active||['paused','ready'].includes(b?.status);
    $('albumName').textContent=a.name;
    $('albumCount').textContent=a.count+' 张 · '+a.pixels+'M · '+(a.ratio==='auto'?'自动构图':a.ratio);
    $('albumBrief').textContent=a.fixed;
    $('albumBatch').hidden=held||!a.fixed;
    $('batchLinks').hidden=!a.fixed;
    $('albumBrief').hidden=!a.fixed;
    $('albumEdit').textContent=a.fixed?'主题条件':'开启主题抽卡';
    $('albumContinue').textContent=window.mossWorkspace.current().id===a.id?'返回创作':'继续创作';
    $('albumManage').disabled=false;
    if(!a.fixed)$('albumCount').textContent=a.count+' 张';
    $('albumHome').setAttribute('aria-pressed',String(!a.temporary));
    $('albumTemp').setAttribute('aria-pressed',String(a.temporary));
    $('albumFilters').querySelector('[data-show=last]').hidden=!b;
    if(!b&&filter==='last')filter='all';
    if (b && held) $('albumLog').open=b.status==='ready'||$('albumLog').open;
    $('albumEdit').disabled=held;
    if(init || $('batchLinks').dataset.frozen!==String(held)) {
      $('batchLinks').dataset.frozen=String(held);
      linkBar('batchLinks',held?a.settings.terms:null);
    }
    if(init){
      engine.value='follow';
      $('albumPixels').value=a.pixels;$('albumRatio').value=a.ratio;
      if(b)$('albumAmount').value=b.count;
    }
    engineInfo();
    $('albumProgress').hidden=!b;
    if(b) {
      $('albumState').textContent=(b.engine==='te'?'离线 TE':'在线 API')+' · '+b.done+'/'+b.count+' · '+b.message+(b.failed?' · '+b.failed+' 张失败':'');
      $('albumMeter').max=b.count;$('albumMeter').value=b.done+b.failed;
      $('albumPause').hidden=!active;
      $('albumResume').hidden=!held||active;
      $('albumResume').textContent=b.status==='ready'?'按计划生成':'继续';
      $('albumCancel').hidden=!held;
      $('albumRetry').hidden=!b.failed||held||b.status!=='finished';
      const u=b.usage, hit=u.prompt_cache_hit_tokens, miss=u.prompt_cache_miss_tokens;
      $('albumUsage').textContent=b.engine==='te'?'本地 '+(u.local_calls||0)+' 次 · 复用 '+(u.reuse||0)+' 次':(u.calls||0)+' 次请求'+(hit+miss>0?' · 输入缓存命中 '+Math.round(100*hit/(hit+miss))+'%':'');
      const list=$('albumShots');list.replaceChildren();
      if(b.note)list.append(node('li','本轮要求 · '+b.note,'batch-note'));
      for(const r of b.rows)list.append(node('li',r.ratio+' · '+r.idea+' · '+({pending:r.encoded?'已编码':'待处理',encoding:'TE 编码',rendering:'DiT 渲染',complete:'已完成',failed:r.error||'失败'})[r.status]));
    }
    renderImages();
    if(active)again(()=>refresh());
  }
  function renderImages() {
    const a=current;
    const ids=new Set((a.batch?.rows||[]).map(r=>r.job));
    const pics=a.pictures.filter(id=>filter==='last'?ids.has(id):filter==='stars'?a.stars.includes(id):true);
    for(const b of $('albumFilters').querySelectorAll('button'))b.setAttribute('aria-pressed',String(filter===b.dataset.show));
    const grid=$('albumPictures');
    const pages=Math.max(1,Math.ceil(pics.length/12));
    page=Math.min(page,pages);
    const signature=JSON.stringify([a.id,page,filter,pages,pics.slice(12*(page-1),12*page),a.stars,a.owned,a.locked,a.owners]);
    if(grid.dataset.signature===signature)return;
    grid.dataset.signature=signature;grid.replaceChildren();
    if(!pics.length)grid.append(node('p',filter==='all'?'暂无作品。继续创作或从画廊引用图片。':'这里还没有作品。'));
    for(const id of pics.slice(12*(page-1),12*page)){
      const card=node('article','','album-picture');
      const image=button('',()=>window.mossMedia.openImage(id).catch(report));
      image.className='thumbnailButton';image.setAttribute('aria-label','查看大图');image.append(cover(id));
      const actions=node('div','','album-row');
      const star=button(a.stars.includes(id)?'★ 收藏中':'☆ 收藏',()=>act('star',{job:id}));
      const more=button('•••',()=>pictureMenu(a,id));
      more.setAttribute('aria-label','管理画作');
      if(!a.owned.includes(id)||a.locked.includes(id))
        card.append(node('small',(!a.owned.includes(id)?'引用 ':'')+(a.locked.includes(id)?'已锁定':''),'ownership'));
      actions.append(star,more);card.append(image,actions);grid.append(card);
    }
    const available=new Set(a.pictures);
    for(const id of picked.keys())if(!available.has(id))picked.delete(id);
    bindGrid(grid,pics.slice(12*(page-1),12*page).map(id=>({id,owner:a.owners?.[id]??(a.owned.includes(id)?a.id:null),
      ref:!a.owned.includes(id),locked:a.locked.includes(id),private:a.temporary})));
    const pager=$('albumPages');pager.replaceChildren();
    if(pages>1){
      if(page>1)pager.append(button('上一页',()=>{page--;renderImages();}));
      pager.append(node('span',page+' / '+pages));
      if(page<pages)pager.append(button('下一页',()=>{page++;renderImages();}));
    }
  }
  async function act(op,extra={}) {
    if(sending||!current)return;
    const token=++serial;
    sending=true;clearTimeout(timer);$('albumError').textContent='';
    try{
      const a=await post(endpoint+'/'+current.id,{op,...extra});
      if(token!==serial)return;
      if(['start','plan'].includes(op)){noteLinks.clear();$('albumNote').value='';picked.clear();paint();filter='last';page=1;}
      show(a);
    }catch(e){if(token===serial){report(e);if(busy.has(current.batch?.status))again(()=>refresh());}}
    finally{sending=false;}
  }
  function options(a) {
    const {name,fixed,vary,optional,pixels,ratio,reference}=a;
    return {name,fixed,vary,optional,pixels,ratio,reference};
  }
  const noteLinks=new Map();
  $('albumNote').oninput=()=>{
    const refs=new Set(Array.from($('albumNote').value.matchAll(/@(\d{1,2})(?!\d)/g),m=>Number(m[1])));
    for(const n of noteLinks.keys())if(!refs.has(n))noteLinks.delete(n);
    for(const p of window.mossStudio.cast())if(refs.has(p.slot)&&!noteLinks.has(p.slot))noteLinks.set(p.slot,p.key);
  };
  function start(op) {
    if(!current)return;
    const count=Number($('albumAmount').value);
    if(!Number.isInteger(count)||count<1||count>20)return report(new Error('张数须为 1–20 的整数'));
    for(const [slot,key] of noteLinks)if(!window.mossStudio.cast().some(p=>p.active&&p.slot===slot&&p.key===key))
      return report(new Error('本轮要求中的人物已变更，请删除旧编号后重新选择'));
    if(changedCast(current))return report(new Error('人物编号已变更，请打开主题条件核对并保存'));
    const selected=batchEngine();
    if(!selected)return report(new Error('扩写开关尚未加载，请手动选择本批扩写方式'));
    act(op,{...options(current),engine:selected,settings:linkedSettings(current.settings),note:$('albumNote').value,count,pixels:$('albumPixels').value,ratio:$('albumRatio').value});
  }
  function settings() {
    const result={terms:window.mossStudio.snapshot(),slg:$('slg').checked};
    for(const field of ['steps','cfg','shift'])result[field]=Number($(field).value);
    for(const field of ['negative','sampler','scheduler'])result[field]=$(field)?.value||'';
    return result;
  }
  function settingsInfo() {
    const s=$('themeSettings').checked?settings():editing?.settings||source?.case||{};
    const items=(s.terms?.items||[]).filter(i=>!['lora','character'].includes(i.kind));
    $('themeSettingsInfo').textContent=(items.length?items.map(t=>t.key).join(' · '):'未选词条')+' · '+(s.steps||50)+' 步（加速优先）';
  }
  function linkedSettings(base) {
    const current=window.mossStudio.snapshot(), terms=base?.terms||{};
    const shared=i=>i.kind==='lora'||i.kind==='character';
    const items=[...(terms.items||[]).filter(i=>!shared(i)),...current.items.filter(shared)];
    return {...base,terms:{...terms,enabled:current.enabled,include_work:current.include_work,full_tags:current.full_tags,items}};
  }
  let themeTarget='themeFixed';
  for(const id of ['themeFixed','themeVary','themeOptional','themeReference'])
    $(id).addEventListener('focus',()=>{themeTarget=id;});
  function linkBar(id, frozen=null) {
    const bar=$(id), terms=frozen||window.mossStudio.snapshot();
    const sorted=terms.items.slice().sort((a,b)=>a.slot-b.slot);
    const cast=frozen ? sorted.filter(i=>i.kind==='character'&&i.weight&&terms.enabled).map(i=>({
      slot:i.slot,title:String(i.slot).padStart(2,'0')+' · '+(i.name||i.key)
    })) : window.mossStudio.cast().filter(p=>p.active);
    const models=sorted.filter(i=>i.kind==='lora');
    bar.replaceChildren(node('small',frozen?'本批已固定':'跟随权重区 · LoRA '+models.length+'/10'));
    for(const i of models){
      const name=i.key.split('/').pop().replace(/\.safetensors$/i,'');
      const tag=node('span','L'+(i.slot||'?')+' '+name+' ×'+i.weight);
      tag.title=i.key;bar.append(tag);
    }
    if(!frozen&&id==='batchLinks')bar.append(button('权重区',()=>$('cartEntry').click()));
    if(!frozen&&id==='batchLinks')bar.append(button('知识库',()=>$('kbEntry').click()));
    if(!cast.length)return;
    const line=node('div','','cast-chips');
    for(const p of cast){
      const alias='@'+String(p.slot).padStart(2,'0');
      const label='@'+p.title;
      if(frozen){line.append(node('span',label));continue;}
      const b=button(label,()=>{
        const field=$(id==='themeLinks'?themeTarget:'albumNote');
        field.setRangeText(alias,field.selectionStart,field.selectionEnd,'end');
        field.focus();field.dispatchEvent(new Event('input'));
      });
      b.title=label;line.append(b);
    }
    bar.append(line);
  }
  function changedCast(a) {
    const old=a?.settings?.terms?.items||[], active=window.mossStudio.cast();
    const fixed=[a?.fixed,a?.vary,a?.optional,a?.reference].join(' ');
    return old.some(i=>i.kind==='character'&&[...fixed.matchAll(/@(\d{1,2})(?!\d)/g)]
      .some(m=>Number(m[1])===i.slot) && !active.some(p=>p.active&&p.slot===i.slot&&p.key===i.key));
  }
  function edit(a=null,item=null) {
    editing=a;source=item;
    $('albumHeading').textContent=item?'以这张为方向':a?'主题条件':'新建主题';
    $('themeName').value=a?.name||'';
    $('themeFixed').value=a?.fixed||(item?'保持参考描述中的主体身份、服装和画风':'');
    $('themeVary').value=a?.fixed?a.vary:'每张变化动作、姿势、互动、景别与镜头角度';
    $('themeOptional').value=a?.optional||'';
    $('themeReference').value=a?.reference||item?.case.prompt_pure||item?.case.prompt||'';
    $('themeSettings').checked=!a?.fixed&&!item;
    $('albumSources').open=!!item;
    $('branchChoices').hidden=!item;
    for(const box of $('branchChoices').querySelectorAll('input'))box.checked=['人物与服饰','光影与画风'].includes(box.value);
    $('themeError').textContent='';
    themeTarget='themeFixed';
    linkBar('themeLinks');
    if(changedCast(a))$('themeError').textContent='人物编号已变更，保存后将采用上方人物';
    settingsInfo();$('albumForm').showModal();
  }
  $('themeSettings').onchange=settingsInfo;
  $('branchChoices').onchange=()=>{
    const choices=[...$('branchChoices').querySelectorAll('input')];
    const fields=checked=>choices.filter(b=>b.checked===checked).map(b=>b.value).join('、');
    $('themeFixed').value='保持参考描述中的'+(fields(true)||'主题');
    $('themeVary').value=fields(false)?'变化'+fields(false):'微调局部细节';
  };
  $('albumImport').onclick=()=>{
    const l=window.mossLayout.snapshot();
    const parts=[l.scene,...l.cards];
    const captions=[l.draft.summary,...l.draft.items].map((item,i)=>parts[i]?.enabled===false?'':(l.scene?.useResult&&parts[i]?.result)||item.caption);
    $('themeReference').value=(l.enabled?captions.filter(Boolean).join('\n'):$('prompt').value).slice(0,8000);
  };
  $('albumFacts').onclick=()=>{
    const l=window.mossLayout.snapshot();
    const facts=[l.scene,...l.cards].filter(c=>c?.enabled!==false&&!c.skip&&c.facts).map(c=>(c.name||'整体画面')+' · '+c.facts);
    if(!facts.length){$('themeError').textContent='当前画布还没有可用的识图结果';return;}
    $('themeError').textContent='';
    $('themeReference').value=facts.join('\n').slice(0,8000);
  };
  $('themeEditor').onsubmit=async e=>{
    e.preventDefault();
    const a=editing,item=source;
    const body={op:'save',name:$('themeName').value,fixed:$('themeFixed').value,vary:$('themeVary').value,
      optional:$('themeOptional').value,reference:$('themeReference').value,
      pixels:a?.pixels||String(Number($('pixelBudget').value)/1048576),ratio:a?.ratio||'auto'};
    if($('themeSettings').checked)body.settings=settings();
    else if(item)body.settings=Object.fromEntries(['negative','steps','shift','cfg','terms','sampler','scheduler','slg'].map(k=>[k,item.case[k]]));
    if(!body.settings && !a)body.settings={steps:50,cfg:3,shift:5,slg:true,terms:{items:[]}};
    body.settings=linkedSettings(body.settings||a?.settings||{});
    if(changedCast(a)&&!confirm('原人物编号已变更，确认使用当前权重区的人物重新绑定？'))return;
    if(body.settings.terms.items.length>64){
      $('themeError').textContent='权重区总数超过 64 项，请先移除部分词条';return;
    }
    $('themeSave').disabled=true;
    try{
      const saved=await post(endpoint+(a?'/'+a.id:''),body);
      if(item)await post(endpoint+'/'+saved.id,{op:'add',job:item.job});
      $('albumForm').close();
      if($('galleryPage').hidden)await window.mossMedia.showGallery();
      await window.mossWorkspace.refresh();
      await open(saved.id);
    }catch(error){$('themeError').textContent=error.message;}
    finally{$('themeSave').disabled=false;}
  };
  $('albumClose').onclick=()=>$('albumForm').close();
  const menu=$('albumCollect'), choices=$('collectList');
  function choose(title,hint=''){
    $('choiceTitle').textContent=title;
    $('choiceHint').textContent=hint;
    choices.replaceChildren();
    if(!menu.open)menu.showModal();
  }
  function option(label,run,danger=false){
    const el=button(label,async()=>{
      if(menu.hasAttribute('aria-busy'))return;
      menu.setAttribute('aria-busy','true');
      try {await run();}
      catch(e){
        if(menu.open)$('choiceHint').textContent=e.message;
        else report(e);
      }finally{menu.removeAttribute('aria-busy');}
    });
    if(danger)el.className='danger';
    choices.append(el);
    return el;
  }
  async function createAlbum(temporary){
    const name=prompt('画册名称',temporary?'临时画册':'新画册')?.trim();
    if(!name)return;
    const a=await post('/api/conversations',{title:name,temporary});
    menu.close();
    await window.mossWorkspace.open(a.id);
    await window.mossMedia.show('workspace');
  }
  $('albumNew').onclick=()=>{
    choose('新建画册','普通画册也可以随时开启主题抽卡。临时画册只在临时页展示，可手动清理。');
    option('空白画册',()=>createAlbum(false));
    option('主题抽卡',()=>{menu.close();edit();});
    option('临时画册',()=>createAlbum(true));
  };
  $('albumContinue').onclick=async()=>{
    try{
      await window.mossWorkspace.open(current.id);
      await window.mossMedia.show('workspace');
    }catch(e){report(e);}
  };
  $('currentAlbum').onclick=async()=>{
    try{
      const id=window.mossWorkspace.current().id;
      if(!id)return;
      await window.mossMedia.show('gallery');
      await open(id);
    }catch(e){report(e);}
  };
  $('albumManage').onclick=()=>{
    const a=current, url=endpoint+'/'+a.id;
    choose(a.name,'复制会带上底稿、画布、权重和主题条件，跳过图片与批次记录。');
    option('重命名',async()=>{
      const name=prompt('画册名称',a.name)?.trim();
      if(!name)return;
      show(await post(url,{op:'rename',name}));
      menu.close();
      await window.mossWorkspace.refresh();
    });
    option('复制创作条件',async()=>{
      const copy=await post(url,{op:'clone'});
      menu.close();await open(copy.id);
    });
    if(busy.has(a.batch?.status)||['paused','ready'].includes(a.batch?.status))return;
    option('删除画册…',async()=>{
      await window.mossWorkspace.beforeDelete(a.id);
      const info=await post(url,{op:'impact'});
      choose('删除「'+a.name+'」', '底稿和主题条件会删除。锁定的 '+info.locked+' 张转入未分类，引用的 '+info.linked+' 张原图不受影响。'+
        (info.shared?'有 '+info.shared+' 张可删除作品也被其他画册引用。':'')+
        (a.temporary?'保留的图片将出现在普通画廊。':''));
      const discard=async policy=>{
        const purge=policy==='purge';
        if(!confirm(purge?'永久删除画册及 '+info.purge+' 张原图？其他画册中的对应引用也会移除。':'删除画册并将本册 '+info.owned+' 张原图转入未分类？'))return;
        const result=await post(url,{op:'delete',policy,token:info.token});
        menu.close();
        for(const j of result.deleted)window.mossWorkspace.imageDeleted(j+'.png');
        await window.mossWorkspace.deleted(a.id);
        await shelf(a.temporary);
      };
      option('只删画册，保留 '+info.owned+' 张原图',()=>discard('keep'));
      if(info.purge)option('同时永久删除 '+info.purge+' 张未锁定原图',()=>discard('purge'),true);
    },true);
  };
  function pictureMenu(a,id){
    const own=a.owned.includes(id);
    choose(own?'本册原图':'引用作品',own?'移动后，原图归目标画册管理。':'移出只会取消引用，原图仍归原画册。');
    if(!a.temporary)option('设为封面',async()=>{await act('cover',{job:id});menu.close();});
    if(own)option('移动到…',()=>move({job:id,conversation_id:a.id}));
    else option('移出引用',async()=>{await act('remove',{job:id});menu.close();});
  }
  async function move(item){
    const {items}=await api(endpoint);
    choose('移动原图','归属将转到目标画册。移出临时画册的作品会在普通画廊显示。');
    const change=async target=>{
      await post('/api/gallery/'+item.job+'/move',{owner:item.conversation_id,target});
      menu.close();$('imageModal').close();
      await window.mossMedia.refresh();
    };
    for(const a of items)if(a.id!==item.conversation_id)option(a.name,()=>change(a.id));
    if(item.conversation_id)option('未分类',()=>change(null));
    if(!choices.children.length)$('choiceHint').textContent='请先新建画册。';
  }
  $('albumEdit').onclick=()=>edit(current);
  $('albumHome').onclick=()=>shelf(false);
  $('albumTemp').onclick=()=>shelf(true);
  for(const b of document.querySelectorAll('[data-gallery]')){
    b.onclick=()=>window.mossMedia.showGallery(b.dataset.gallery).catch(report);
  }

  $('albumStart').onclick=()=>start('start');
  $('albumPlan').onclick=()=>start('plan');
  $('albumPause').onclick=()=>act('pause');
  $('albumResume').onclick=()=>act('resume');
  $('albumRetry').onclick=()=>act('retry');
  $('albumCancel').onclick=()=>{if(confirm('取消剩余任务？已生成的作品会保留。'))act('cancel');};
  $('albumFilters').onclick=e=>{if(e.target.dataset.show){picked.clear();paint();filter=e.target.dataset.show;page=1;renderImages();}};
  $('collectClose').onclick=()=>$('albumCollect').close();
  async function collect(item){
    const dialog=$('albumCollect'), list=$('collectList');
    choose('引用到画册','引用不会复制文件。原图删除后，引用会同时移除。');
    try{
      const {items}=await api(endpoint);
      list.append(button('＋ 以这张为方向，新建主题',()=>{
        dialog.close();$('imageModal').close();edit(null,item);
      }));
      for(const a of items)list.append(button(a.name,async()=>{
        try{await post(endpoint+'/'+a.id,{op:'add',job:item.job});dialog.close();$('modalStatus').textContent='已加入 '+a.name;refresh();}
        catch(e){list.prepend(node('p',e.message));}
      }));
    }catch(e){list.append(node('p',e.message));}
  }
  window.mossAlbums={collect,move,bindGrid,reset:setMode,update:()=>{
    if(['all','locked','stars','loose'].includes(mode))return false;
    if(mode==='shelf'||mode==='temp')shelf(mode==='temp');
    else { $('batchLinks').removeAttribute('data-frozen'); refresh(); }
    return true;
  }};
})();
