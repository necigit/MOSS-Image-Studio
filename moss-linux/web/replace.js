// This dialog only uses the local library and the current album's revisioned save.
(() => {
  const modal = $('replaceDialog'), editor = $('prompt');
  const clone = obj => JSON.parse(JSON.stringify(obj));
  const snapshot = () => ({id:cid, prompt:editor.value, terms:mossStudio.snapshot(), layout:mossLayout.snapshot()});
  const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  const escaped = s => s.replace(/[.*+?^\x24{}()|[\]\\]/g, '\\$&');
  let tab, before, previous, revision, people, target, selection, timer, version=0, saving=false;
  function notice(msg, error=false) {
    $('replaceNotice').textContent=msg;
    $('replaceNotice').classList.toggle('is-error',error);
  }
  function identity(person) {
    const {text,work}=person.identity;
    const suffix=' ('+work+')';
    const name=work && text.toLowerCase().endsWith(suffix.toLowerCase()) ? text.slice(0,-suffix.length) : text;
    return {name,work,full:work ? name+suffix : name};
  }
  // Offsets are in the original string. Replacement text is always literal.
  function applyEdits(text,edits) {
    const pieces=[];
    let at=0, size=text.length;
    for (const {start,end,value} of edits) {
      size+=value.length-(end-start);
      if(size>40000) return {note:'替换后的提示词过长。'};
      pieces.push(text.slice(at,start),value);
      at=end;
    }
    pieces.push(text.slice(at));
    return {prompt:pieces.join(''),count:edits.length,pieces};
  }
  // Match complete character names and only their attached series. Printed lettering stays literal.
  function personEdit(old, next) {
    const a=identity(old), b=identity(next);
    const ambiguous=people.some(p=>p!==old && identity(p).name.toLowerCase()===a.name.toLowerCase());
    const aliases=[a.name,old.name].filter(Boolean).filter((x,i,all)=>all.indexOf(x)===i).sort((x,y)=>y.length-x.length);
    const work=a.work ? '(?:\\s*\\('+escaped(a.work)+'\\)|\\s+from\\s+'+escaped(a.work)+'(?![\\p{L}\\p{N}_]))' : '';
    const suffix=work ? work+(ambiguous?'':'?') : '';
    const pattern=new RegExp('"(?:[^"\\n]*)"|“[^”\\n]*”|「[^」\\n]*」|『[^』\\n]*』|(?<![\\p{L}\\p{N}_])('+aliases.map(escaped).join('|')+')(?![\\p{L}\\p{N}_])('+suffix+')','giu');
    return text=>{
      const edits=[];
      for(const m of text.matchAll(pattern)){
        if(!m[1] || (ambiguous && !m[2])) continue;
        edits.push({start:m.index,end:m.index+m[0].length,value:!edits.length || m[2] ? b.full : b.name});
      }
      return applyEdits(text,edits);
    };
  }
  function linkedNameChanged(prompt,p) {
    const {name,work}=identity(p);
    const literal=/"[^"\n]*"|“[^”\n]*”|「[^」\n]*」|『[^』\n]*』/g;
    const values=[name,work,p.name].filter(Boolean).map(escaped);
    const check=new RegExp('(?<![\\p{L}\\p{N}_])(?:'+values.join('|')+')(?![\\p{L}\\p{N}_])','giu');
    const mentions=s=>(s.replace(literal,' ').match(check)||[]).map(x=>x.toLowerCase());
    return !same(mentions(before.prompt),mentions(prompt));
  }
  function words() {
    const find=$('findText').value, put=$('putText').value;
    if (!find.trim()) return {note:'查找与原文完全相同的文字，区分大小写。'};
    const boundary=$('wholeWords').checked;
    const pattern=new RegExp((boundary?'(?<![A-Za-z0-9_])':'')+escaped(find)+(boundary?'(?![A-Za-z0-9_])':''),'g');
    const offset=selection && selection.text===find ? selection.start : 0;
    const all=$('allWords').checked;
    const edits=[];
    if (!all && offset) pattern.lastIndex=offset;
    for(const m of before.prompt.matchAll(pattern)){
      edits.push({start:m.index,end:m.index+find.length,value:put});
      if (!all) break;
    }
    if (!edits.length) return {note:'没有匹配的文字。'};
    if (!put || find===put) return {note:'匹配 '+edits.length+' 处，输入新文字查看预览。'};
    const plan=applyEdits(before.prompt,edits);
    if (!plan.prompt) return plan;
    if (before.terms.enabled) for (const p of people) {
      if (p.active && linkedNameChanged(plan.prompt,p))
        return {note:'「'+p.name+'」关联了知识库，请切到「换人物」，避免生图时补回原人物。'};
    }
    return {...plan,note:'将替换 '+plan.count+' 处',label:'替换 '+plan.count+' 处'};
  }
  function swap() {
    const old=people.find(p=>p.key===$('oldPerson').value);
    if (!old || !target) return {note:old?'请选择新人物。':'尚未选择知识库人物。普通人名可直接用「换词」。'};
    const edit=personEdit(old,target), plan=edit(before.prompt);
    if (!plan.prompt) return plan;
    const count=plan.count;
    const {layout,terms}=clone(before);
    const item=terms.items.find(i=>i.kind==='character' && i.key===old.key);
    item.key=target.key;
    item.name=target.name_zh||target.trigger;
    item.gender=target.gender||'';
    item.thumb=target.thumb||'';
    let linked=false;
    for (const card of layout.cards) if (card.person===old.key) {
      card.person=target.key;
      linked=true;
    }
    const links=layout.scene?.links||{};
    for (const slot in links) if (links[slot]===old.key) { links[slot]=target.key; linked=true; }
    if (linked) {
      for (const row of [layout.draft.summary,...layout.draft.items])
        if (row.label!=='text' && row.caption) row.caption=edit(row.caption).prompt || row.caption;
      if (layout.scene.relation) layout.scene.relation=edit(layout.scene.relation).prompt || layout.scene.relation;
      layout.scene.useResult=false;
      if (layout.scene.result) layout.scene.outdated=true;
    }
    const note=(count?'替换 '+count+' 处':'正文无匹配，仅更新绑定')+' · 保留 @'+String(item.slot).padStart(2,'0')+(linked?' · 同步画布并停用旧扩写':'');
    return {...plan,terms,layout:linked?layout:null,note,label:count?'确认换人':'仅换绑定'};
  }
  function preview() {
    if (!modal.open || saving) return;
    const plan=tab==='word'?words():swap();
    const area=$('replacePreview');
    area.replaceChildren(); area.hidden=!plan.count;
    if (plan.count) {
      const fragment=document.createDocumentFragment();
      plan.pieces.forEach((text,i)=>{
        if(i%2===0 || i>399) fragment.append(text);
        else {
          const mark=document.createElement('mark');
          mark.textContent=text;
          fragment.append(mark);
        }
      });
      area.append(fragment);
      const first=area.querySelector('mark');
      area.scrollTop+=first.getBoundingClientRect().top-area.getBoundingClientRect().top-30;
    }
    const invalid=plan.prompt!=null && (!plan.prompt.trim() || [...plan.prompt].length>20000);
    $('doReplace').disabled=revision==null || !plan.prompt || invalid;
    $('doReplace').textContent=plan.label||'应用替换';
    notice(invalid?'替换后须保留 1–20000 字。':plan.note,invalid);
    return plan;
  }
  function setTab(value) {
    tab=value;
    $('wordTab').setAttribute('aria-pressed',tab==='word');
    $('personTab').setAttribute('aria-pressed',tab==='person');
    $('wordFields').hidden=tab!=='word';
    $('personFields').hidden=tab!=='person';
    preview();
  }
  function search() {
    clearTimeout(timer);
    const id=++version, q=$('findPerson').value.trim();
    const list=$('personMatches');
    list.replaceChildren(); target=null; preview();
    if (!q) return;
    timer=setTimeout(async()=>{
      try {
        const data=await api('/api/kb/browse?kind=character&page_size=24&q='+encodeURIComponent(q));
        if (id!==version || !modal.open) return;
        const items=data.items.flatMap(r=>[r,...(r.versions||[])]);
        if (!items.length) list.textContent='未找到人物，试试其他名字。';
        for (const r of items) {
          const btn=document.createElement('button');
          btn.disabled=people.some(p=>p.key===r.key);
          btn.textContent=[r.name_zh||r.trigger,r.copyright_zh||r.identity.work,btn.disabled?'已选':''].filter(Boolean).join(' · ');
          btn.onclick=()=>{
            target=r;
            for(const el of list.children) el.setAttribute('aria-pressed',el===btn);
            preview();
          };
          list.append(btn);
        }
      } catch(e) { if(id===version) notice(e.message,true); }
    },220);
  }
  function reset() {
    previous=null;
    if (modal.open) modal.close();
  }
  window.mossReplace={reset};
  $('localReplace').onclick=async()=>{
    if (busy || saving || !cid || mossLayout.pending()) return setExpandStatus('请等待当前任务结束。',true);
    if (!editor.value.trim()) return setExpandStatus('请先输入提示词。',true);
    const start=editor.selectionStart, text=editor.value.slice(start,editor.selectionEnd);
    selection=text && !/[\r\n]/.test(text)?{start,text}:null;
    before=snapshot(); people=[]; target=null; revision=null;
    $('findText').value=selection?.text||'';
    $('allWords').checked=!selection;
    $('wholeWords').checked=false;
    $('putText').value=$('findPerson').value='';
    $('personMatches').replaceChildren(); $('oldPerson').replaceChildren();
    $('personTab').disabled=$('undoReplace').disabled=$('doReplace').disabled=true;
    modal.showModal(); setTab('word');
    $(selection?'putText':'findText').focus();
    const session=before;
    try {
      const cast=before.terms.items.filter(i=>i.kind==='character');
      const [work,library]=await Promise.all([
        api('/api/conversations/'+before.id),
        cast.length?post('/api/kb/preview',{prompt:'',terms:before.terms}):{labels:[]}
      ]);
      if (!modal.open || session!==before) return;
      revision=work.revision;
      people=library.labels.filter(p=>p.kind==='character');
      for(const p of people){
        const {slot,weight}=cast.find(i=>i.key===p.key);
        p.active=weight>0;
        $('oldPerson').add(new Option('@'+String(slot).padStart(2,'0')+' · '+p.name,p.key));
      }
      $('findPerson').disabled=!people.length;
      $('personNote').textContent=people.length?'同步人物与作品名。发色、衣着和 LoRA 保持原样，请检查旧特征。':'';
      $('personTab').disabled=false;
      $('undoReplace').disabled=!previous || !same(before,previous.after);
      preview();
    } catch(e){ if(session===before)notice(e.message,true); }
  };
  async function commit(undo) {
    if (saving || revision==null || (undo?$('undoReplace'):$('doReplace')).disabled) return;
    const plan=undo?previous.plan:preview();
    if (!undo && $('doReplace').disabled) return;
    if (!plan?.prompt || !same(before,snapshot()) || busy || mossLayout.pending())
      return notice('内容已变更，请重新打开替换。',true);
    saving=true;
    const body={prompt:plan.prompt,local_revision:revision};
    if(plan.terms)body.terms=plan.terms;
    if(plan.layout)body.layout=plan.layout;
    modal.querySelectorAll('button,input,select').forEach(el=>{el.inert=true;});
    try {
      const saved=await api('/api/conversations/'+before.id,{method:'PATCH',body:JSON.stringify(body)});
      if(before.id!==cid) return;
      editor.value=saved.prompt;
      if (plan.layout) mossLayout.load(saved.layout);
      if (plan.terms) mossStudio.applyTerms(saved.terms);
      previous=undo?null:{after:snapshot(),plan:{prompt:before.prompt,terms:plan.terms&&before.terms,layout:plan.layout&&before.layout}};
      $('termsPreview').textContent='';
      modal.close();
      setExpandStatus(undo?'已撤销上次本地替换。':'已本地替换 · '+plan.note.replace('将替换','替换')+' · 未调用扩写模型');
    } catch(e){notice(e.message,true);}
    finally {saving=false;modal.querySelectorAll('button,input,select').forEach(el=>{el.inert=false;});}
  }
  $('replaceClose').onclick=()=>modal.close();
  modal.oncancel=e=>{if(saving)e.preventDefault();};
  modal.onclose=()=>{version++;clearTimeout(timer);};
  $('wordTab').onclick=()=>setTab('word');
  $('personTab').onclick=()=>setTab('person');
  $('wordFields').oninput=preview;
  $('oldPerson').onchange=preview;
  $('findPerson').oninput=search;
  $('doReplace').onclick=()=>commit(false);
  $('undoReplace').onclick=()=>commit(true);
})();