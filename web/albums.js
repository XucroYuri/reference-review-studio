const $ = id => document.getElementById(id);
const busy = new Set(['discovering', 'processing', 'exporting']);
const labels = {discovering:'正在查找相册与图片', processing:'正在检测人脸并计算方裁', exporting:'正在导出', ready:'完成', failed:'失败', interrupted:'已中断'};
let state = {libraries:[], jobs:[]}, albums = [], folder, visiblePage = 0, hiddenPage = 0, revision = 0, editorRow, timer, loadedCount = 0;
const drafts = new Map();
const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
const tell = message => { $('message').textContent = message; };
const button = (text, fn) => {
  const b = el('button', text);
  b.type = 'button';
  b.addEventListener('click', () => Promise.resolve().then(fn).catch(e => tell(e.message)));
  return b;
};
async function api(action, params, payload) {
  const query = params ? `?${new URLSearchParams(params)}` : '';
  const response = await fetch(`/api/albums/${action}${query}`, payload ? {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
  } : undefined);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw Error(body.error || '无法读取相册，请确认目录仍可访问');
  }
  return response.json();
}
function options(select, values, current, placeholder) {
  select.replaceChildren(...values.map(([value,text]) => new Option(text,value)));
  if (!values.length) select.append(new Option(placeholder,''));
  if (values.some(([v]) => v === current)) select.value = current;
}
async function browse(path='') {
  folder = await api('browse', {path});
  $('location').textContent = folder.path || '选择一个已授权的根目录';
  $('folders').replaceChildren(...folder.directories.map(dir => {
    const b = button(dir.name, () => browse(dir.path)); b.className = 'folder'; return b;
  }));
  if (folder.truncated) $('folders').append(el('p','显示前 500 个子目录','hint'));
  updateButtons();
}
function updateButtons() {
  const processing = state.jobs.some(j => busy.has(j.state));
  $('up').disabled = !folder || folder.parent === null;
  $('scan').disabled = !folder?.path || !state.model_ready || processing;
  $('refresh').disabled = !$('library').value || !state.model_ready || processing;
  $('export').disabled = processing || !albums.some(a => a.picked);
}
async function status(select) {
  clearTimeout(timer);
  const oldLibrary = $('library').value;
  state = await api('status');
  options($('library'), state.libraries.map(l => [l.id,l.name]), select || oldLibrary, '尚未扫描图库');
  $('model').textContent = state.model_ready ? 'SCRFD 模型文件已配置' : '启动时指定 --album-model 后即可扫描。';
  const current = state.jobs.filter(j => j.library === $('library').value);
  $('jobs').replaceChildren(...current.map(job => {
    const box = el('div',undefined,'album-job');
    const kind = job.kind === 'scan' ? '预处理' : '导出';
    box.append(el('strong',`${kind} · ${labels[job.state] || job.state}`));
    if (job.total || job.done) box.append(el('p',job.total ? `${job.done} / ${job.total}` : `已发现 ${job.done} 张`,'hint'));
    if (busy.has(job.state)) {
      const bar = el('progress'); if (job.total) {bar.max = job.total; bar.value = job.done;} box.append(bar);
    }
    if (job.detail) box.append(el('p',job.detail,'hint'));
    return box;
  }));
  const ready = current.find(j => j.kind === 'scan')?.done || 0;
  const changed = $('library').value !== oldLibrary;
  if (changed || select || ready !== loadedCount || !albums.length) {
    loadedCount = ready;
    await list(changed);
  }
  updateButtons();
  if (state.jobs.some(j => busy.has(j.state))) timer = setTimeout(() => status().catch(e => tell(e.message)), 1800);
}
async function list(reset=false, reload=true) {
  const library = $('library').value;
  const current = $('album').value;
  const result = library ? await api('list', {library}) : [];
  if (library !== $('library').value) return;
  albums = result;
  options($('album'),albums.map(a => [a.album,`${a.album === '.' ? '根目录' : a.album} · ${a.ready}/${a.total}`]),reset ? undefined : current,'暂无相册');
  if (reset || $('album').value !== current) {visiblePage=0; hiddenPage=0; $('excluded').open=false;}
  if (reload) await load();
  updateButtons();
}
function pageNav(id, current, total, size, change) {
  const nav = $(id); nav.replaceChildren();
  if (total <= size) return;
  const previous = button('上一页', () => change(current-1)); previous.disabled=current===0;
  const next = button('下一页', () => change(current+1)); next.disabled=(current+1)*size>=total;
  nav.append(previous,el('span',`${current+1} / ${Math.ceil(total/size)} 页`),next);
}
async function load() {
  const version = ++revision;
  const focused = document.activeElement;
  const focusId = focused?.dataset?.noteId || null;
  const focusStart = focusId ? focused.selectionStart : null;
  const library=$('library').value, album=$('album').value;
  $('album-title').textContent=album==='.' ? '根目录' : album || '选择图库开始';
  if (!library || !album) {
    $('photos').replaceChildren(); $('visible-nav').replaceChildren(); $('excluded').hidden=true;
    $('album-count').textContent=library ? '扫描到的相册会显示在这里。' : '';
    return;
  }
  const query={library,album};
  const result=await api('page',{...query,page:visiblePage});
  if (version!==revision) return;
  if (visiblePage && !result.items.length){visiblePage--;return load();}
  $('photos').replaceChildren(...result.items.map(photo));
  if (focusId) {
    const restored = $('photos').querySelector(`input[data-note-id="${focusId}"]`);
    if (restored) {
      restored.focus({preventScroll:true});
      if (focusStart !== null) restored.setSelectionRange(focusStart, focusStart);
    }
  }
  $('album-count').textContent=`${result.visible} 张可用预览 · ${result.hidden} 张折叠`;
  if (!result.items.length) $('photos').append(el('p','本页没有可用图片。'));
  pageNav('visible-nav',visiblePage,result.visible,result.page_size,p=>{visiblePage=p;return load();});
  $('excluded').hidden=!result.hidden;
  $('excluded-label').textContent=`折叠图片 · ${result.hidden} 张`;
  if (!$('excluded').open || !result.hidden) {$('hidden-photos').replaceChildren();return;}
  const hidden=await api('page',{...query,page:hiddenPage,hidden:1});
  if (version!==revision || !$('excluded').open) return;
  if (hiddenPage && !hidden.items.length) {hiddenPage--;return load();}
  $('hidden-photos').replaceChildren(...hidden.items.map(photo));
  pageNav('hidden-nav',hiddenPage,hidden.hidden,hidden.page_size,p=>{hiddenPage=p;return load();});
}
function media(row,mode){return `/album-media/${row.id}/${mode}`;}
function photo(row) {
  const card=el('article',undefined,'album-photo'), title=el('header');
  const name=row.relative.split('/').at(-1);
  title.append(el('strong',name));
  if (row.reason_label) title.append(el('p',row.reason_label));
  const frame=el('div',undefined,'album-pair');
  const actions=el('div',undefined,'photo-actions');
  const note=el('input');note.placeholder='标注或折叠理由';note.maxLength=4000;
  note.dataset.noteId=String(row.id);
  note.value=drafts.has(String(row.id)) ? drafts.get(String(row.id)) : row.note;
  note.addEventListener('input',()=>drafts.set(String(row.id),note.value));
  note.setAttribute('aria-label',`${name} 标注`);
  async function save(data,reload=false) {
    await api('choose',null,{id:row.id,note:note.value,...data});
    drafts.delete(String(row.id));
    tell('已保存'); await list(false,reload);
  }
  for (const [mode,label,key] of [['crop','胸肩以上方裁','crop_pick'],['full','原图','full_pick']]) {
    const figure=el('figure');
    const available=Boolean(row.width && (mode==='full'||row.box));
    if (available) {
      const pic=el('img');pic.loading='lazy';pic.decoding='async';pic.alt=label;pic.onload=()=>pic.classList.add('loaded');pic.src=media(row,mode);
      const zoom=button(undefined,()=>openEditor(row,mode==='crop'));zoom.setAttribute('aria-label',`查看${label}`);zoom.append(pic);figure.append(zoom);
    } else figure.append(el('div',row.width?'等待设置方裁':'无法读取','no-crop'));
    const pick=el('input');pick.type='checkbox';pick.checked=Boolean(row[key]);pick.disabled=!available;
    pick.addEventListener('change',async()=>{
      const checked=pick.checked;pick.disabled=true;
      try{await save({[key]:checked});}catch(error){pick.checked=!checked;tell(error.message);}finally{pick.disabled=false;}
    });
    const caption=el('label');caption.append(pick,document.createTextNode(` 选入训练集 · ${label}`));figure.append(caption);frame.append(figure);
  }
  const hidden=row.visibility==='hide'||(row.visibility==='auto'&&row.reason);
  actions.append(note,button('保存标注',()=>save({})),button(hidden?'移到可用':'折叠此图',()=>save({visibility:hidden?'show':'hide'},true)));
  if (row.width) actions.append(button('调整方裁',()=>openEditor(row,true)));
  card.append(title,frame,actions);return card;
}
function updateOutline(){
  const {width,height}=editorRow;
  const size=Number($('crop-side').value);
  $('crop-x').max=width-size; $('crop-y').max=height-size;
  const style=$('crop-outline').style;
  style.left=`${100*Number($('crop-x').value)/width}%`;
  style.top=`${100*Number($('crop-y').value)/height}%`;
  style.width=`${100*size/width}%`;style.height=`${100*size/height}%`;
}
function openEditor(row,adjust){
  editorRow=row;
  $('editor-title').textContent=adjust?'调整方裁':'原图细节';
  $('editor-error').textContent='';$('editor-img').src=media(row,'detail');
  $('editor-controls').hidden=!adjust;$('crop-outline').hidden=!adjust;
  if(adjust){
    const side=Math.min(row.width,row.height);
    const [x,y,size]=row.box||[Math.round((row.width-side)/2),Math.round((row.height-side)/2),side];
    $('crop-side').max=side;$('crop-side').value=size;
    $('crop-x').max=row.width-size;$('crop-y').max=row.height-size;
    $('crop-x').value=x;$('crop-y').value=y;updateOutline();
  }
  $('editor').showModal();
}
async function saveBox(box){
  $('editor-error').textContent='';
  try{await api('choose',null,{id:editorRow.id,box});$('editor').close();tell('已保存方裁');await load();}
  catch(error){$('editor-error').textContent=error.message;}
}
async function launch(path){
  const job=await api('scan',null,{path});tell('预处理已启动'); $('picker').open=false;await status(job.library);
}
function bind(id,event,fn){$(id).addEventListener(event,()=>Promise.resolve().then(fn).catch(e=>tell(e.message)));}
bind('library','change',()=>status($('library').value));
bind('album','change',()=>{visiblePage=0;hiddenPage=0;$('excluded').open=false;return load();});
bind('up','click',()=>browse(folder.parent));
bind('scan','click',()=>launch(folder.path));
bind('refresh','click',async()=>{await api('scan',null,{library:$('library').value});await status($('library').value);});
bind('export','click',async()=>{await api('export',null,{library:$('library').value}); await status();});
bind('excluded','toggle',()=>{if($('excluded').open)return load();hiddenPage=0;$('hidden-photos').replaceChildren();});
for(const id of ['crop-x','crop-y','crop-side']) bind(id,'input',updateOutline);
bind('save-box','click',()=>saveBox(['crop-x','crop-y','crop-side'].map(id=>Number($(id).value))));
bind('reset-box','click',()=>saveBox(null));
Promise.all([status(),browse()]).catch(e=>tell(e.message));
