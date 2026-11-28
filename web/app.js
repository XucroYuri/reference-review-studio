/* Reference Review Studio — quiet, keyboard-first review desk. */
'use strict';

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const media = (item, slot) => `/media/${encodeURIComponent(item.id)}/${slot}`;
const thumb = item => `/thumb/${encodeURIComponent(item.id)}/output`;

let project = null;
let items = [];
let index = 0;
let active = null;
let refIndex = 0;
let blind = false;
let compactView = 'gen';
let aestheticOpen = false;
let preferencePending = new Map();
let mode = 'judge';
let openPanel = null;
let panelReturnFocus = null;
let queueCursor = 0;
let paletteCommands = [];
let paletteIndex = 0;
const imageState = { item: null, main: 'idle', ref: 'idle' };
let imageBust = 0;
const lastEdits = [];
const pendingVerdicts = new Map();
const chains = new Map();
let inflight = 0;
let advanceTimer = null;
let statusTimer = null;
let toastTimer = null;
let toastRetry = null;
const panelTimers = new WeakMap();

/* ---------- local data helpers ---------- */

const localOf = (item, dim) => project?.ratings?.[item?.id]?.[dim];
const autoOf = (item, dim) => project?.auto?.[item?.id]?.[dim];
const applicable = (item, dim) => item?.applicability?.[dim] !== false;
const blindActive = item => Boolean(blind && item?.recheck);
const reviewerName = () => $('reviewer').value.trim();
const likenessOf = item => localOf(item, 'likeness');
const aestheticOf = item => localOf(item, 'aesthetic');
const AESTHETIC_REASONS = ['显老', '表情改变', '皱纹/肤质', '妆造/风格', '其他'];
const PREFERENCE_LABELS = {1: '很像 · 喜欢', 2: '有些像 · 不喜欢', 3: '有点儿像 · 可选', 4: '不够像 · 不喜欢', 5: '完全不像 · 很不喜欢'};
const preferenceOf = item => localOf(item, 'preference');
const likenessLabel = judgment => judgment?.score === 1 ? '像' : judgment?.score === 0 ? '不像' : '待判断';

function setLocal(item, dim, value) {
  project.ratings[item.id] ||= {};
  if (value === null || value === undefined) delete project.ratings[item.id][dim];
  else project.ratings[item.id][dim] = value;
}
function humanNote(item, dim) {
  const row = localOf(item, dim);
  return row && row.reviewer !== '系统' ? (row.note || '') : '';
}

function derivedPreference(item) {
  const row = preferenceOf(item);
  if (row && Number.isInteger(row.score) && row.score >= 1 && row.score <= 5) return row.score;
  const likeness = likenessOf(item);
  if (!likeness || likeness.state === 'pending') {
    return likeness ? 3 : null;
  }
  if (likeness.score === 1) return aestheticOf(item)?.score === 0 ? 2 : 1;
  return aestheticOf(item)?.score === 0 ? 4 : 5;
}

function judgedCount() {
  return project.items.filter(item => {
    const judgment = likenessOf(item);
    return judgment && judgment.state !== 'pending';
  }).length;
}

/* ---------- status, toast ---------- */

function setStatus(text, options = {}) {
  const node = $('status');
  clearTimeout(statusTimer);
  if (!text) { node.classList.remove('show'); return; }
  node.textContent = text;
  node.classList.add('show');
  if (!options.persist) statusTimer = setTimeout(() => node.classList.remove('show'), 1500);
}
function toast(text, options = {}) {
  const node = $('toast');
  const action = $('toast-action');
  clearTimeout(toastTimer);
  toastRetry = options.action?.run || null;
  $('toast-text').textContent = text;
  node.classList.toggle('error', Boolean(options.error));
  action.hidden = !options.action;
  action.textContent = options.action?.label || '';
  node.classList.remove('leaving');
  node.hidden = false;
  placeToast();
  requestAnimationFrame(() => node.classList.add('show'));
  toastTimer = setTimeout(() => hideToast(), options.duration || (options.action ? 5000 : 2200));
}
function hideToast() {
  const node = $('toast');
  node.classList.add('leaving');
  node.classList.remove('show');
  setTimeout(() => { if (!node.classList.contains('show')) { node.hidden = true; node.classList.remove('leaving'); } }, 140);
}

/* ---------- panels ---------- */

const panelNodes = () => ({
  inspector: $('inspector'),
  info: $('inspector-info'),
  filters: $('filters'),
  queue: $('queue'),
  palette: $('palette'),
  help: $('help'),
});

function placeToast() {
  const node = $('toast');
  if (!node) return;
  node.classList.toggle('top', Boolean(openPanel));
}

function togglePanel(name) {
  if (openPanel === name) closePanel(name);
  else showPanel(name);
}

function showPanel(name) {
  cancelAdvance();
  if (aestheticOpen) closeReasonBar(false);
  if (!$('lightbox').hidden) closeLightbox(true);
  if (!openPanel) {
    const current = document.activeElement;
    panelReturnFocus = current instanceof HTMLElement && !current.closest('.panel, .palette, .lightbox') ? current : null;
  }
  const panels = panelNodes();
  const node = panels[name];
  if (!node) return;
  if (openPanel && openPanel !== name) closePanel(openPanel, false);
  node.classList.remove('closing');
  node.hidden = false;
  void node.offsetWidth;
  node.classList.add('open');
  const scrim = $('scrim');
  scrim.hidden = false;
  requestAnimationFrame(() => scrim.classList.add('visible'));
  openPanel = name;
  mode = name;
  placeToast();
  if (name === 'queue') {
    queueCursor = index;
    renderQueue();
    requestAnimationFrame(() => { scrollQueue(); focusQueueRow(); });
  }
  if (name === 'palette') openPalette();
  if (name === 'inspector') renderChips();
  if (name === 'info') renderInfo();
  if (name === 'filters') { syncSettings(); $('search').focus(); }
  if (name === 'help') $('close-help').focus();
}
function closePanel(name = openPanel, restore = true) {
  if (!name) return;
  const node = panelNodes()[name];
  if (!node) return;
  node.classList.add('closing');
  node.classList.remove('open');
  clearTimeout(panelTimers.get(node));
  panelTimers.set(node, setTimeout(() => {
    if (!node.classList.contains('open')) { node.hidden = true; node.classList.remove('closing'); }
  }, 190));
  if (openPanel === name) { openPanel = null; mode = 'judge'; }
  placeToast();
  if (!openPanel) {
    const scrim = $('scrim');
    scrim.classList.remove('visible');
    setTimeout(() => { if (!openPanel) scrim.hidden = true; }, 140);
  }
  if (name === 'palette') $('palette-input').value = '';
  if (restore) {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    if (panelReturnFocus && panelReturnFocus.isConnected) panelReturnFocus.focus({ preventScroll: true });
    panelReturnFocus = null;
  }
}
function closeAllPanels() { if (openPanel) closePanel(openPanel); }

/* ---------- image slots ---------- */

function putImage(slot, url, token, kind, onLoad, onError) {
  const previous = slot.querySelector('img:not(.leaving)');
  const image = el('img');
  image.alt = '';
  image.decoding = 'async';
  image.classList.add('loading');
  slot.dataset.token = token;
  slot.appendChild(image);
  const reveal = () => {
    if (slot.dataset.token !== token || imageState.item !== active?.id) { image.remove(); return; }
    image.classList.remove('loading');
    image.classList.add('loaded');
    if (previous) {
      previous.classList.add('leaving');
      setTimeout(() => previous.remove(), 340);
    }
    imageState[kind] = 'ready';
    updateImageReady();
    onLoad?.();
  };
  const fail = () => {
    if (slot.dataset.token !== token || imageState.item !== active?.id) { image.remove(); return; }
    image.remove();
    if (previous) {
      previous.classList.remove('leaving');
      previous.classList.add('loaded');
      imageState[kind] = 'ready';
      toast('参考图加载失败 · 已保留上一张', { error: true, duration: 1800 });
    } else {
      imageState[kind] = 'error';
      showStageError(kind);
    }
    updateImageReady();
    onError?.();
  };
  image.onload = reveal;
  image.onerror = fail;
  image.src = url;
  if (image.complete && image.naturalWidth) requestAnimationFrame(reveal);
  return image;
}

function judgmentReady() {
  if (!active || imageState.item !== active.id) return false;
  if (imageState.main !== 'ready') return false;
  return !active.references?.length || imageState.ref === 'ready';
}

function showStageError(kind) {
  $('stage-error-text').textContent = kind === 'main'
    ? '生成图加载失败 · 检查文件后重试'
    : '参考图加载失败 · 检查文件后重试';
  $('stage-error').hidden = false;
}

function updateImageReady() {
  if (!active) { renderDock(); return; }
  const hasRefs = Boolean(active.references?.length);
  $('frame-main').classList.toggle('loading', imageState.main === 'loading');
  $('frame-ref').classList.toggle('loading', hasRefs && imageState.ref === 'loading');
  if (judgmentReady()) $('stage-error').hidden = true;
  renderDock();
}

function renderStage(options = {}) {
  const stage = $('stage');
  const item = active;
  const hasRefs = Boolean(item?.references?.length);
  $('frame-ref').classList.toggle('ref-hidden', !hasRefs);
  $('stage').querySelector('.stage-inner').classList.toggle('single', !hasRefs);
  if (!item) {
    imageState.item = null;
    imageState.main = 'idle';
    imageState.ref = 'idle';
    $('stage-error').hidden = true;
    $('frame-main').querySelector('.frame-slot').replaceChildren();
    $('frame-ref').querySelector('.frame-slot').replaceChildren();
    $('frame-main').classList.remove('loading');
    $('frame-ref').classList.remove('loading');
    $('empty').hidden = false;
    $('shot-title').textContent = '';
    $('batch-label').textContent = '';
    document.querySelector('.crumb-sep').hidden = true;
    $('stage').classList.add('void');
    return;
  }
  $('empty').hidden = true;
  $('stage').classList.remove('void');
  document.querySelector('.crumb-sep').hidden = false;
  imageState.item = item.id;
  imageState.main = 'loading';
  imageState.ref = hasRefs ? 'loading' : 'ready';
  $('stage-error').hidden = true;
  for (const slot of [$('slot-main'), $('slot-ref')]) {
    if (slot.dataset.item !== item.id) {
      for (const image of slot.querySelectorAll('img:not(.leaving)')) {
        image.classList.add('leaving');
        setTimeout(() => image.remove(), 200);
      }
      slot.dataset.item = item.id;
    }
  }
  refIndex = Math.min(refIndex, Math.max(0, (item.references?.length || 1) - 1));
  const bust = imageBust ? `?retry=${imageBust}` : '';
  putImage($('slot-main'), media(item, 'output') + bust, `${item.id}:out:${imageBust}`, 'main');
  if (hasRefs) putImage($('slot-ref'), media(item, refIndex) + bust, `${item.id}:ref:${refIndex}:${imageBust}`, 'ref');
  $('frame-main').classList.add('loading');
  $('frame-ref').classList.toggle('loading', hasRefs);
  $('shot-title').textContent = `${item.role ? item.role + ' · ' : ''}${item.title || ''}`;
  $('batch-label').textContent = item.batch || project.title;
  $('ref-caption').textContent = hasRefs
    ? `${referenceLabel(item.references[refIndex]?.label, refIndex, item.references.length)}`
    : '参考';
  $('recheck-pill').hidden = !blindActive(item);
  if (options.prefetch !== false) prefetchNext();
  updateImageReady();
  updateProgress();
}

function prefetchNext() {
  const next = items[index + 1];
  if (!next) return;
  const image = new Image();
  image.src = media(next, 'output');
  if (next.references?.length) {
    const reference = new Image();
    reference.src = media(next, 0);
  }
}

function referenceLabel(label, position, total) {
  const cleaned = String(label || '参考').replace(/^生成输入\s*/, '参考').replace(/ref_\d+_\d+/, '').trim() || '参考';
  return total > 1 ? `${cleaned} · ${position + 1}/${total}` : cleaned;
}

function switchCompactView(view) {
  compactView = view;
  $('stage').dataset.view = view;
}

function referenceCaption() {
  if (!active?.references?.length) return;
  $('ref-caption').textContent = referenceLabel(active.references[refIndex]?.label, refIndex, active.references.length);
}

function selectReference(position) {
  if (!active?.references?.length) return;
  const previous = refIndex;
  const total = active.references.length;
  refIndex = ((position % total) + total) % total;
  referenceCaption();
  imageState.ref = 'loading';
  updateImageReady();
  putImage($('slot-ref'), media(active, refIndex), `${active.id}:ref:${refIndex}:${imageBust}`, 'ref', null, () => {
    refIndex = previous;
    referenceCaption();
    imageState.ref = 'ready';
    updateImageReady();
  });
}

function cycleReference(delta = 1) {
  if (!active?.references?.length) return;
  selectReference(refIndex + delta);
  switchCompactView('ref');
}

/* ---------- preference dock ---------- */

function renderDock() {
  const hidden = blindActive(active);
  const level = aestheticOpen ? 2 : (active ? derivedPreference(active) : null);
  for (const button of document.querySelectorAll('.verdict[data-preference]')) {
    const selected = !hidden && Number(button.dataset.preference) === level;
    button.setAttribute('aria-pressed', String(selected));
    button.disabled = !judgmentReady();
  }
}

function decidePreference(level) {
  if (!active || !judgmentReady()) { toast('等样片加载完成再判断', { duration: 1600 }); return; }
  if (level === 2) { openReasonBar(); return; }
  savePreference(level, '');
}

function openReasonBar() {
  if (!active || !judgmentReady()) { toast('等样片加载完成再判断', { duration: 1600 }); return; }
  if (aestheticOpen) { closeReasonBar(); return; }
  cancelAdvance();
  aestheticOpen = true;
  mode = 'aesthetic';
  renderDock();
  const bar = $('aesthetic-bar');
  bar.hidden = false;
  void bar.offsetWidth;
  bar.classList.add('open');
  const first = bar.querySelector('.reason');
  if (first) first.focus({ preventScroll: true });
}

function closeReasonBar(restore = true) {
  if (!aestheticOpen) return;
  aestheticOpen = false;
  mode = 'judge';
  renderDock();
  const bar = $('aesthetic-bar');
  bar.classList.remove('open');
  setTimeout(() => { if (!bar.classList.contains('open')) bar.hidden = true; }, 190);
  if (restore) document.activeElement?.blur?.();
}

function confirmReason(reason) {
  closeReasonBar(false);
  document.activeElement?.blur?.();
  savePreference(2, reason);
}

async function savePreference(level, reason = '') {
  if (!active || !judgmentReady()) return;
  cancelAdvance();
  const item = active;
  const key = `${level}|${reason}`;
  if (preferencePending.has(item.id)) { setStatus('保存中…', { persist: true }); return; }
  preferencePending.set(item.id, key);
  const previous = { preference: localOf(item, 'preference'), likeness: localOf(item, 'likeness'), aesthetic: localOf(item, 'aesthetic') };
  const likenessScore = level <= 2 ? 1 : level >= 4 ? 0 : null;
  const likenessState = likenessScore === null ? 'pending' : 'rated';
  const aestheticScore = level === 2 ? 0 : 1;
  setLocal(item, 'preference', { score: level, note: reason, state: 'rated', reviewer: reviewerName(), updated: '' });
  setLocal(item, 'likeness', { score: likenessScore, note: '', state: likenessState, reviewer: reviewerName(), updated: '' });
  setLocal(item, 'aesthetic', { score: aestheticScore, note: reason, state: 'rated', reviewer: reviewerName(), updated: '' });
  renderDock();
  inflight += 1;
  setStatus('保存中…', { persist: true });
  const payload = { item: item.id, level, reason, reviewer: reviewerName(), recheck: blindActive(item) };
  const request = enqueue(`${item.id}|preference`, async () => {
    const response = await fetch('/api/preference', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    });
    if (!response.ok) {
      let message = `保存失败（HTTP ${response.status}）`;
      try { message = (await response.json()).error || message; } catch {}
      throw new Error(message);
    }
    return response.json();
  });
  pendingVerdicts.set(item.id, request.then(() => true, () => false));
  try {
    const data = await request;
    inflight -= 1;
    pendingVerdicts.delete(item.id);
    preferencePending.delete(item.id);
    for (const dim of ['preference', 'likeness', 'aesthetic']) {
      const row = data[dim];
      if (row) setLocal(item, dim, { score: row.score, note: row.note || '', state: row.state, reviewer: row.reviewer || '', updated: row.updated || '' });
    }
    const written = Array.isArray(data.written) && data.written.length ? data.written : ['preference'];
    lastEdits.push({ item, dims: written });
    if (written.includes('likeness') && likenessState === 'rated' && item.recheck) {
      item.recheck = false;
      blind = false;
      $('recheck-pill').hidden = true;
      toast('复核完成 · 已记录新判断', { duration: 1600 });
    }
    if (likenessScore === 1 && $('auto-fill').checked) autofillItem(item);
    updateProgress();
    updateMeta();
    renderDock();
    refreshQueueRow(item);
    if (openPanel === 'info') renderInfo();
    if (inflight === 0) setStatus('', {});
    if (item === active) {
      const label = PREFERENCE_LABELS[level];
      toast(`已记录 · ${label}${reason ? ' · ' + reason : ''}`, {
        duration: 2600, action: { label: '撤销', run: undoLast } });
      if (mode === 'judge' && !openPanel) scheduleAdvance();
    }
  } catch (error) {
    inflight -= 1;
    pendingVerdicts.delete(item.id);
    preferencePending.delete(item.id);
    setLocal(item, 'preference', previous.preference);
    setLocal(item, 'likeness', previous.likeness);
    setLocal(item, 'aesthetic', previous.aesthetic);
    renderDock();
    updateProgress();
    setStatus('未保存', {});
    toast(`保存失败 · ${error.message}`, { error: true, action: { label: '重试', run: () => savePreference(level, reason) } });
  }
}

async function autofillItem(item) {
  try {
    const response = await fetch('/api/autofill', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item: item.id, reviewer: reviewerName() }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    for (const [dim, row] of Object.entries(data.filled || {})) {
      const current = localOf(item, dim);
      if (current && current.state !== 'pending' && current.reviewer !== '系统') continue;
      setLocal(item, dim, { score: row.score, note: row.note, state: 'rated', reviewer: '系统', updated: '' });
    }
    if (item === active) {
      if (openPanel === 'inspector') renderChips();
      if (openPanel === 'info') renderInfo();
      updateMeta();
    }
  } catch (error) {
    if (item === active) setStatus('系统补齐失败');
  }
}

function scheduleAdvance() {
  if (!$('auto-advance').checked || openPanel || mode !== 'judge') return;
  clearTimeout(advanceTimer);
  advanceTimer = setTimeout(() => {
    advanceTimer = null;
    if (index + 1 < items.length) goTo(index + 1);
    else toast('已到最后一张', { duration: 1600 });
  }, 340);
}
function cancelAdvance() { clearTimeout(advanceTimer); advanceTimer = null; }

/* ---------- writes ---------- */

async function persist(payload) {
  const response = await fetch('/api/rating', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let message = `保存失败（HTTP ${response.status}）`;
    try { message = (await response.json()).error || message; } catch {}
    throw new Error(message);
  }
}
function enqueue(key, task) {
  const start = (chains.get(key) || Promise.resolve()).catch(() => {});
  const run = start.then(task);
  chains.set(key, run.catch(() => {}));
  return run;
}

function save(item, dim, score, state, note) {
  if (item !== active || !judgmentReady()) {
    toast('等图片加载完成再记录', { duration: 1600 });
    return Promise.resolve(false);
  }
  const previous = localOf(item, dim) ? { ...localOf(item, dim) } : null;
  const value = { score, state, note, reviewer: reviewerName(), updated: '' };
  setLocal(item, dim, value);
  const recheck = blindActive(item);
  const payload = {
    item: item.id, dimension: dim, score, note, state, reviewer: reviewerName(), recheck,
    seen_automatic: dim === 'likeness' ? (project.auto[item.id] || {}) : (project.auto[item.id]?.[dim] ?? null),
  };
  inflight += 1;
  setStatus(inflight > 1 ? `保存中 · ${inflight}` : '保存中…', { persist: true });
  const run = enqueue(`${item.id}|${dim}`, () => persist(payload));
  run.then(() => {
    inflight -= 1;
    lastEdits.push({ item, dims: [dim] });
    if (lastEdits.length > 40) lastEdits.shift();
    if (recheck && dim === 'likeness') {
      item.recheck = false;
      blind = false;
      $('recheck-pill').hidden = true;
      renderDock();
      toast('复核完成 · 已记录新判断', { duration: 1700 });
    }
    updateProgress();
    if (inflight === 0) setStatus(dim === 'likeness' ? '' : '已记录', {});
    if (item === active) {
      if (dim === 'likeness') renderDock();
      else refreshDimensionView(dim);
    }
    refreshQueueRow(item);
  }).catch(error => {
    inflight -= 1;
    const current = localOf(item, dim);
    if (!current || (current.score === score && current.state === state && (current.note || '') === note)) {
      setLocal(item, dim, previous);
      if (item === active) {
        if (dim === 'likeness') renderDock(); else refreshDimensionView(dim);
      }
    }
    updateProgress();
    setStatus('未保存', {});
    toast(`保存失败 · ${error.message}`, { error: true, action: { label: '重试', run: () => save(item, dim, score, state, note) } });
  });
  return run.then(() => true, () => false);
}

function refreshDimensionView(dim) {
  if (openPanel === 'inspector') updateChip(dim);
  if (dim === 'likeness') renderDock();
}

/* ---------- undo ---------- */

async function undoLast() {
  cancelAdvance();
  const pending = active ? pendingVerdicts.get(active.id) : null;
  if (pending) {
    setStatus('保存中…', { persist: true });
    const ok = await pending;
    cancelAdvance();
    if (!ok) { setStatus('未保存', {}); toast('保存失败 · 无法撤销', { error: true, duration: 1800 }); return; }
  }
  const action = lastEdits.pop();
  if (!action) { toast('没有可撤销的操作', { duration: 1500 }); return; }
  const { item, dims } = action;
  const target = items.indexOf(item);
  if (target >= 0 && target !== index) goTo(target, { animate: true });
  const remaining = [...dims];
  try {
    while (remaining.length) {
      const dim = remaining[0];
      const response = await fetch('/api/undo', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item: item.id, dimension: dim, reviewer: reviewerName() }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
      if (data.state === 'pending' && data.score === null && !data.note) setLocal(item, dim, null);
      else setLocal(item, dim, { score: data.score, note: data.note || '', state: data.state, reviewer: data.reviewer ?? reviewerName(), updated: '' });
      remaining.shift();
      if (dim === 'likeness') renderDock();
      else if (dim === 'aesthetic') { renderDock(); updateMeta(); }
      else refreshDimensionView(dim);
    }
    updateProgress();
    renderDock();
    updateMeta();
    const labels = dims.map(dim => dim === 'preference' ? '五级偏好'
      : dim === 'likeness' ? '身份判断' : dim === 'aesthetic' ? '观感标记'
      : (project.dimensions[dim]?.[0] || dim));
    toast(`已撤销 · ${labels.join('、')}`, { duration: 1800 });
  } catch (error) {
    if (remaining.length) lastEdits.push({ item, dims: remaining });
    toast(`撤销失败 · ${error.message}`, { error: true });
  }
}

/* ---------- navigation ---------- */

function goTo(nextIndex, options = {}) {
  if (!items.length) return;
  nextIndex = Math.max(0, Math.min(items.length - 1, nextIndex));
  if (nextIndex === index && active) return;
  index = nextIndex;
  active = items[index];
  refIndex = 0;
  blind = Boolean(active.recheck);
  if (aestheticOpen) closeReasonBar(false);
  compactView = 'gen';
  $('stage').dataset.view = compactView;
  cancelAdvance();
  renderStage();
  renderCounter(true);
  refreshQueueSelection();
}

function move(delta) {
  if (!items.length) return;
  cancelAdvance();
  goTo(index + delta);
}

function renderCounter(bump = false) {
  const now = $('counter-now');
  now.textContent = items.length ? String(index + 1) : '0';
  $('counter-total').textContent = String(items.length);
  if (bump) {
    now.classList.remove('bump');
    void now.offsetWidth;
    now.classList.add('bump');
    setTimeout(() => now.classList.remove('bump'), 220);
    if (now.animate && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      now.animate([{ transform: 'translateY(6px)', opacity: .4 }, { transform: 'none', opacity: 1 }],
        { duration: 220, easing: 'cubic-bezier(.22,1,.36,1)' });
    }
  }
}

function updateProgress() {
  if (!project) return;
  const judged = judgedCount();
  const total = project.items.length || 1;
  $('progress-fill').style.transform = `scaleX(${Math.max(0, Math.min(1, judged / total))})`;
  updateMeta();
}

function updateMeta() {
  if (!project) return;
  const coverage = project.coverage || { items: 0, total: project.items.length, dimensions: {} };
  const judged = judgedCount();
  const meta = $('settings-meta');
  const labelled = project.items.filter(item => derivedPreference(item) !== null).length;
  if (meta) meta.textContent = `已判断 ${judged}/${project.items.length} · 偏好标注 ${labelled} · AI 证据 ${coverage.items}/${coverage.total} · 本批 ${active ? `${index + 1}/${items.length}` : '—'}`;
}

/* ---------- filters ---------- */

function filterItems() {
  if (!project) return [];
  const query = $('search').value.trim().toLowerCase();
  const batch = $('batch').value;
  const role = $('role').value;
  const preferenceFilter = $('preference-filter').value;
  return project.items.filter(item => {
    if (batch && item.batch !== batch) return false;
    if (role && item.role !== role) return false;
    const preference = derivedPreference(item);
    if (preferenceFilter === 'unmarked' && preference !== null) return false;
    if (preferenceFilter && preferenceFilter !== 'unmarked' && String(preference) !== preferenceFilter) return false;
    if (query) {
      const hay = `${item.title || ''} ${item.id || ''} ${item.prompt || ''} ${item.batch || ''} ${item.role || ''}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });
}

function applyFilters(options = {}) {
  const current = active && items[index];
  items = filterItems();
  if (!items.length) {
    index = 0; active = null; blind = false;
    renderStage();
    renderCounter();
    renderDock();
    updateProgress();
    return;
  }
  const keep = options.keep || (current && items.includes(current) ? current : null);
  const nextIndex = keep ? items.indexOf(keep) : 0;
  index = -1;
  active = null;
  goTo(nextIndex);
  renderCounter();
}

/* ---------- queue ---------- */

function renderQueue() {
  const list = $('queue-list');
  list.replaceChildren();
  if (!items.length) {
    const empty = el('div', 'queue-empty');
    empty.append(el('p', '', '这个筛选没有样片。'));
    const clear = el('button', 'mini', '清除筛选');
    clear.type = 'button';
    clear.addEventListener('click', () => {
      $('search').value = '';
      $('batch').value = '';
      $('role').value = '';
      $('preference-filter').value = '';
      applyFilters();
      renderQueue();
      focusQueueRow();
    });
    empty.append(clear);
    list.append(empty);
    return;
  }
  items.forEach((item, position) => {
    const row = el('button', 'queue-item');
    row.type = 'button';
    row.dataset.index = position;
    row.setAttribute('aria-current', String(position === index));
    const image = el('img');
    image.loading = 'lazy';
    image.decoding = 'async';
    image.src = thumb(item);
    image.alt = '';
    const box = el('span', 'qi');
    box.append(el('span', 'idx', `${position + 1}`), el('span', 't', item.title || item.id),
      el('span', 'v', queueVerdict(item)));
    row.append(image, box);
    row.classList.toggle('picked', position === queueCursor);
    row.addEventListener('click', () => { queueCursor = position; selectFromQueue(); });
    list.append(row);
  });
  updateQueueSelection();
}
function focusQueueRow() {
  const row = $('queue-list').querySelector(`.queue-item[data-index="${queueCursor}"]`);
  if (row) row.focus({ preventScroll: true });
}
function updateQueueSelection() {
  for (const row of $('queue-list').children) {
    row.classList.toggle('picked', Number(row.dataset.index) === queueCursor);
  }
  scrollQueue();
}
function queueVerdict(item) {
  if (item.recheck) return '需复核';
  const level = derivedPreference(item);
  return level ? PREFERENCE_LABELS[level] : '未判断';
}
function refreshQueueRow(item) {
  if (openPanel !== 'queue') return;
  const row = $('queue-list').children[items.indexOf(item)];
  if (!row) return;
  const verdict = row.querySelector('.v');
  if (verdict) verdict.textContent = queueVerdict(item);
}
function scrollQueue() {
  const list = $('queue-list');
  const row = list.children[queueCursor];
  if (!row) return;
  const top = row.offsetTop - list.clientHeight / 2 + row.clientHeight / 2;
  list.scrollTo({ top: Math.max(0, top), behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}
function refreshQueueSelection() {
  if (openPanel !== 'queue') return;
  for (const row of $('queue-list').children) row.setAttribute('aria-current', String(Number(row.dataset.index) === index));
}
function selectFromQueue() {
  const target = queueCursor;
  closePanel('queue', false);
  goTo(target);
}

/* ---------- settings ---------- */

function fillSelect(select, values, current = '') {
  select.replaceChildren();
  select.append(new Option('全部', ''));
  for (const value of values) select.append(new Option(value, value));
  select.value = current;
}
function syncSettings() {
  if (!project) return;
  const batches = [...new Set(project.items.map(item => item.batch).filter(Boolean))];
  const roles = [...new Set(project.items.map(item => item.role).filter(Boolean))];
  const keepBatch = $('batch').value;
  const keepRole = $('role').value;
  fillSelect($('batch'), batches, keepBatch);
  fillSelect($('role'), roles, keepRole);
  for (const button of document.querySelectorAll('.segmented button')) {
    const on = (document.documentElement.dataset.theme || 'auto') === button.dataset.theme;
    button.classList.toggle('on', on);
    button.setAttribute('aria-pressed', String(on));
  }
  updateMeta();
}

/* ---------- dimension inspector ---------- */

let chipIndex = 0;
let chipKeys = [];

function chipStatus(item, dim) {
  if (blindActive(item)) return { text: '已隐藏', cls: 'hidden', score: null };
  const human = localOf(item, dim);
  if (human?.state === 'not_applicable') return { text: '不适用', cls: 'na', score: null };
  if (human?.state === 'rated') {
    const automated = human.reviewer === '系统';
    const source = automated ? '系统' : '人工';
    return { text: `${source} ${human.score}★`, cls: automated ? 'auto' : 'rated', score: human.score };
  }
  if (!applicable(item, dim)) return { text: '取景之外', cls: 'na', score: null };
  const auto = autoOf(item, dim);
  if (Number.isInteger(auto?.score)) return { text: `AI ${auto.score}★`, cls: 'auto', score: null };
  if (auto) return { text: '有证据', cls: 'auto', score: null };
  return { text: '待审', cls: '', score: null };
}
function focusChip(position = chipIndex) {
  const chip = document.querySelector(`.chip[data-index="${position}"]`);
  if (chip) chip.focus({ preventScroll: true });
}
function renderChips() {
  if (!active || !project) return;
  chipKeys = Object.keys(project.dimensions).filter(dim => applicable(active, dim) || Boolean(localOf(active, dim)));
  chipIndex = Math.max(0, Math.min(chipIndex, chipKeys.length - 1));
  const wrap = $('chips');
  wrap.replaceChildren();
  for (const [position, dim] of chipKeys.entries()) {
    const [label] = project.dimensions[dim];
    const status = chipStatus(active, dim);
    const chip = el('button', `chip ${status.cls}`);
    chip.type = 'button';
    chip.dataset.dim = dim;
    chip.dataset.index = position;
    chip.setAttribute('role', 'radio');
    chip.setAttribute('aria-checked', String(position === chipIndex));
    chip.tabIndex = position === chipIndex ? 0 : -1;
    const head = el('span', 'name', label);
    const state = el('span', 'state');
    state.append(el('span', 'dot'), el('span', '', status.text));
    chip.append(head, state);
    chip.addEventListener('focus', () => { chipIndex = position; updateChipActions(); });
    chip.addEventListener('click', () => { chipIndex = position; updateChipActions(); focusChip(); });
    wrap.append(chip);
  }
  updateChipActions();
  focusChip();
}
function updateChip(dim) {
  const chip = document.querySelector(`.chip[data-dim="${dim}"]`);
  if (!chip || !active) return;
  const [label] = project.dimensions[dim];
  const status = chipStatus(active, dim);
  chip.className = `chip ${status.cls}`;
  chip.replaceChildren();
  const head = el('span', 'name', label);
  const state = el('span', 'state');
  state.append(el('span', 'dot'), el('span', '', status.text));
  chip.append(head, state);
  chip.dataset.dim = dim;
  chip.setAttribute('role', 'radio');
  updateChipActions();
}
function updateChipActions() {
  const dim = chipKeys[chipIndex];
  const item = active;
  if (!dim || !item) return;
  for (const chip of document.querySelectorAll('.chip')) {
    const position = Number(chip.dataset.index);
    chip.classList.toggle('focused', position === chipIndex);
    chip.setAttribute('aria-checked', String(position === chipIndex));
    chip.tabIndex = position === chipIndex ? 0 : -1;
  }
  $('chip-focus').textContent = project.dimensions[dim]?.[0] || dim;
  const scoreWrap = $('chip-scores');
  scoreWrap.replaceChildren();
  const human = blindActive(item) ? null : localOf(item, dim);
  for (let score = 0; score <= 5; score += 1) {
    const button = el('button', human?.state === 'rated' && human.score === score ? 'on' : '', `${score}`);
    button.type = 'button';
    button.addEventListener('click', () => rateChip(dim, score));
    scoreWrap.append(button);
  }
  $('chip-na').classList.toggle('on', Boolean(human?.state === 'not_applicable'));
  const auto = autoOf(item, dim);
  const canScore = applicable(item, dim);
  for (const button of scoreWrap.children) button.disabled = !canScore;
  $('chip-ai').hidden = blindActive(item) || Boolean(human) || !canScore || !Number.isInteger(auto?.score);
}
function rateChip(dim, score) {
  if (!active) return;
  if (!applicable(active, dim)) { toast('取景之外 · 该维度不参与评分', { duration: 1600 }); return; }
  const note = humanNote(active, dim);
  save(active, dim, score, 'rated', note);
  updateChip(dim);
}
function markChipNA() {
  const dim = chipKeys[chipIndex];
  if (!dim || !active) return;
  save(active, dim, null, 'not_applicable', humanNote(active, dim));
  updateChip(dim);
}
function adoptChipAI() {
  const dim = chipKeys[chipIndex];
  if (!dim || !active) return;
  if (localOf(active, dim)) { toast('已有判断 · 先撤销再采用 AI', { duration: 1600 }); return; }
  const auto = autoOf(active, dim);
  if (!Number.isInteger(auto?.score)) return;
  const note = `采用 AI 建议${auto.method ? ' · ' + auto.method : ''}`;
  save(active, dim, auto.score, 'rated', note);
  updateChip(dim);
}

/* ---------- detail sheet ---------- */

function renderInfo() {
  const box = $('info');
  box.replaceChildren();
  if (!active) return;
  const item = active;
  const section = (title, ...children) => {
    const wrap = el('section');
    wrap.append(el('h3', '', title), ...children);
    box.append(wrap);
  };
  if (item.prompt) section('生成指令', el('p', '', item.prompt));
  const evidence = [];
  for (const dim of Object.keys(project.dimensions)) {
    const auto = autoOf(item, dim);
    if (auto) evidence.push([dim, auto, localOf(item, dim)]);
  }
  if (evidence.length) {
    const list = el('div');
    for (const [dim, auto, human] of evidence) {
      const [label] = project.dimensions[dim];
      const row = el('div', 'evidence-row');
      const header = el('header');
      header.append(el('strong', '', label), el('span', '', Number.isInteger(auto.score) ? `AI ${auto.score}★` : '仅证据'));
      row.append(header);
      if (auto.method) row.append(el('div', 'meta-line', auto.method));
      if (auto.target) row.append(el('div', 'meta-line', `目标 · ${auto.target}`));
      if (auto.alternative) row.append(el('div', 'meta-line', `对照 · ${auto.alternative}`));
      if (!blindActive(item) && human?.state === 'rated') {
        const source = human.reviewer === '系统' ? '系统' : '人工';
        row.append(el('div', 'meta-line', `${source} ${human.score}★${human.note ? ' · ' + human.note : ''}`));
      }
      if (auto.raw !== undefined) {
        const details = el('details');
        details.append(el('summary', '', '证据数据'));
        details.append(el('pre', '', JSON.stringify(auto.raw, null, 0)));
        row.append(details);
      }
      list.append(row);
    }
    section('自动证据', list);
  }
  const level = derivedPreference(item);
  if (level && !blindActive(item)) {
    const pref = preferenceOf(item);
    const wrap = el('div', 'evidence-row');
    const header = el('header');
    header.append(el('strong', '', '偏好'), el('span', '', PREFERENCE_LABELS[level]));
    wrap.append(header);
    if (pref?.note) wrap.append(el('div', 'meta-line', `原因 · ${pref.note}`));
    wrap.append(el('div', 'meta-line', '1–2 视为像，3 待定，4–5 视为不像；审美问题主要落在 2 级。'));
    section('五级偏好', wrap);
  }
  const kv = el('div', 'kv');
  const pairs = [
    ['批次', item.batch], ['角色', item.role], ['取景', item.framing ? ({ full: '全身', waist: '腰部以上', chest: '胸部以上', close: '头肩' }[item.framing] || item.framing) : '未标注'],
    ['种子', item.seed], ['图像哈希', item.image_sha256], ['工作流哈希', item.workflow_sha256],
    ['模型', item.models?.join('、')], ['适用性', item.applicability ? Object.entries(item.applicability).filter(([, value]) => value === false).map(([key]) => project.dimensions[key]?.[0] || key).join('、') || '全部可用' : '未标注'],
    ['上次判断', blindActive(item) ? '复核中已隐藏' : likenessLabel(likenessOf(item))],
  ].filter(([, value]) => value !== undefined && value !== null && value !== '');
  for (const [key, value] of pairs) {
    kv.append(el('strong', '', key), el('span', '', String(value)));
  }
  section('样片信息', kv);
  if (item.references?.length) {
    const refs = el('div', 'ref-list');
    item.references.forEach((ref, position) => {
      const button = el('button', position === refIndex ? 'on' : '', ref.label || `参考 ${position + 1}`);
      button.type = 'button';
      button.addEventListener('click', () => { selectReference(position); renderInfo(); });
      refs.append(button);
    });
    section('参考图', refs);
  }
}

/* ---------- palette ---------- */

function buildCommands() {
  const commands = [];
  commands.push({ label: '跳到下一张未判断', hint: 'Enter', run: nextUnjudged });
  commands.push({ label: '撤销上一步', hint: 'U', run: undoLast });
  commands.push({ label: '打开队列', hint: 'Q', run: () => showPanel('queue') });
  commands.push({ label: '筛选与设置', hint: ',', run: () => showPanel('filters') });
  commands.push({ label: '快捷键', hint: '?', run: () => showPanel('help') });
  commands.push({ label: '导出复核记录', run: () => { location.href = '/api/export'; } });
  commands.push({ label: '打开原图相册', run: () => { location.href = '/albums'; } });
  for (const batch of [...new Set(project.items.map(item => item.batch).filter(Boolean))]) {
    commands.push({ label: `批次：${batch}`, run: () => { $('batch').value = batch; $('role').value = ''; applyFilters(); } });
  }
  for (const role of [...new Set(project.items.map(item => item.role).filter(Boolean))]) {
    commands.push({ label: `角色：${role}`, run: () => { $('role').value = role; applyFilters(); } });
  }
  for (const [level, label] of Object.entries(PREFERENCE_LABELS)) {
    commands.push({ label: `偏好：${label}`, run: () => { $('preference-filter').value = level; applyFilters(); } });
  }
  const query = $('palette-input').value.trim().toLowerCase();
  if (query) {
    for (const item of project.items) {
      const hay = `${item.title || ''} ${item.id || ''} ${item.batch || ''}`.toLowerCase();
      if (hay.includes(query)) commands.push({ label: item.title || item.id, hint: item.batch || '', run: () => jumpTo(item) });
    }
  }
  return commands;
}
function renderPalette() {
  const list = $('palette-list');
  list.replaceChildren();
  paletteCommands = buildCommands();
  paletteIndex = Math.min(paletteIndex, Math.max(0, paletteCommands.length - 1));
  paletteCommands.forEach((command, position) => {
    const li = el('li', '', command.label);
    li.id = `palette-command-${position}`;
    li.dataset.index = position;
    li.setAttribute('role', 'option');
    li.setAttribute('aria-selected', String(position === paletteIndex));
    if (command.hint) li.append(el('small', '', command.hint));
    li.classList.toggle('selected', position === paletteIndex);
    li.addEventListener('click', () => runCommand(command));
    list.append(li);
  });
  const selected = list.children[paletteIndex];
  if (selected) {
    selected.scrollIntoView({ block: 'nearest' });
    $('palette-input').setAttribute('aria-activedescendant', selected.id);
  }
}
function runCommand(command, close = true) {
  if (!command) return;
  const action = command.run;
  if (close) closePanel('palette', false);
  action?.();
}
function openPalette() {
  $('palette-input').value = '';
  paletteIndex = 0;
  renderPalette();
  $('palette-input').focus();
}
function jumpTo(item) {
  if (!items.includes(item)) {
    $('batch').value = '';
    $('role').value = '';
    $('preference-filter').value = '';
    $('search').value = '';
    applyFilters({ keep: item });
  }
  goTo(items.indexOf(item));
}
function nextUnjudged() {
  if (!project) return;
  const start = items.length ? index : 0;
  for (let step = 1; step <= items.length; step += 1) {
    const candidate = items[(start + step) % items.length];
    if (!ledSameness(candidate)) { goTo(items.indexOf(candidate)); return; }
  }
}
function ledSameness(item) {
  const judgment = likenessOf(item);
  return Boolean(judgment && judgment.state !== 'pending');
}

/* ---------- help / intro ---------- */

function openLightbox(url) {
  if (!url || !judgmentReady()) return;
  cancelAdvance();
  $('lightbox-img').src = url;
  const node = $('lightbox');
  node.hidden = false;
  void node.offsetWidth;
  node.classList.add('open');
  mode = 'lightbox';
  $('lightbox-close').focus();
}
function closeLightbox(immediate = false) {
  const node = $('lightbox');
  node.classList.remove('open');
  if (immediate) {
    node.hidden = true;
    $('lightbox-img').src = '';
  } else {
    setTimeout(() => {
      if (!node.classList.contains('open')) { node.hidden = true; $('lightbox-img').src = ''; }
    }, 180);
  }
  if (mode === 'lightbox') mode = 'judge';
}

function shortcuts() { showPanel('help'); }

/* ---------- keyboard ---------- */

function isTyping(target) {
  return target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName);
}

function trapFocus(event, node) {
  if (!node) return;
  const list = [...node.querySelectorAll('button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])')]
    .filter(item => !item.disabled && item.getClientRects().length);
  if (!list.length) return;
  const first = list[0];
  const last = list[list.length - 1];
  const inside = node.contains(document.activeElement);
  if (event.shiftKey && (!inside || document.activeElement === first)) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && (!inside || document.activeElement === last)) {
    event.preventDefault(); first.focus();
  }
}

document.addEventListener('click', event => {
  if (aestheticOpen && !event.target.closest?.('#aesthetic-bar')) {
    closeReasonBar(false);
  }
}, true);

document.addEventListener('keydown', event => {
  const key = event.key;
  if (!project) return;
  if (event.key === 'Tab') {
    const target = mode === 'lightbox' ? $('lightbox') : panelNodes()[openPanel];
    if (target) { trapFocus(event, target); return; }
  }
  if (!isTyping(event.target)) cancelAdvance();
  if ((event.metaKey || event.ctrlKey)) {
    if (key.toLowerCase() === 'k') { event.preventDefault(); showPanel('palette'); return; }
    if (key.toLowerCase() === 'z' && mode === 'judge' && !isTyping(event.target)) { event.preventDefault(); undoLast(); }
    return;
  }
  if (mode === 'aesthetic') {
    if (key === 'Escape' || key.toLowerCase() === 'a') { event.preventDefault(); closeReasonBar(); return; }
    if (/^[1-5]$/.test(key)) { event.preventDefault(); confirmReason(AESTHETIC_REASONS[Number(key) - 1]); return; }
    if (key === 'Enter' || key === ' ') { event.preventDefault(); confirmReason(''); return; }
    return;
  }
  if (mode === 'palette') {
    if (key === 'Escape') { event.preventDefault(); closePanel('palette'); return; }
    return; // input handles navigation
  }
  if (mode === 'queue') {
    if (key === 'Escape' || key.toLowerCase() === 'q') { event.preventDefault(); closePanel('queue'); return; }
    if (key === 'ArrowDown') { event.preventDefault(); queueCursor = Math.min(items.length - 1, queueCursor + 1); updateQueueSelection(); focusQueueRow(); return; }
    if (key === 'ArrowUp') { event.preventDefault(); queueCursor = Math.max(0, queueCursor - 1); updateQueueSelection(); focusQueueRow(); return; }
    if (key === 'Enter') { event.preventDefault(); selectFromQueue(); return; }
    return;
  }
  if (mode === 'inspector') {
    if (key === 'Escape' || key.toLowerCase() === 'd') { event.preventDefault(); closePanel('inspector'); return; }
    if (key === 'ArrowRight' || key === 'ArrowDown') { event.preventDefault(); chipIndex = Math.min(chipKeys.length - 1, chipIndex + 1); updateChipActions(); focusChip(); return; }
    if (key === 'ArrowLeft' || key === 'ArrowUp') { event.preventDefault(); chipIndex = Math.max(0, chipIndex - 1); updateChipActions(); focusChip(); return; }
    if (/^[0-5]$/.test(key)) { event.preventDefault(); rateChip(chipKeys[chipIndex], Number(key)); return; }
    if (key === 'x' || key === 'X') { event.preventDefault(); markChipNA(); return; }
    if (key === 'a' || key === 'A') { event.preventDefault(); adoptChipAI(); return; }
    return;
  }
  if (mode === 'filters' || mode === 'info' || mode === 'help') {
    if (key === 'Escape') { event.preventDefault(); closePanel(); }
    if (mode === 'filters' && key === ',') { event.preventDefault(); closePanel('filters'); }
    if (mode === 'info' && (key === 'i' || key === 'I')) { event.preventDefault(); closePanel('info'); }
    if (mode === 'help' && key === '?') { event.preventDefault(); closePanel('help'); }
    return;
  }
  if (mode === 'lightbox') {
    if (key === 'Escape') { event.preventDefault(); closeLightbox(); }
    return;
  }
  if (isTyping(event.target)) return;
  if ((key === ' ' || key === 'Enter') && event.target instanceof Element
      && event.target.closest('button, a, select, input, textarea')) return;

  switch (key) {
    case '1': case '2': case '3': case '4': case '5':
      event.preventDefault();
      if (!event.repeat) decidePreference(Number(key));
      break;
    case 'ArrowRight': case 'ArrowDown': event.preventDefault(); cancelAdvance(); move(1); break;
    case 'ArrowLeft': case 'ArrowUp': event.preventDefault(); cancelAdvance(); move(-1); break;
    case 'q': case 'Q': event.preventDefault(); togglePanel('queue'); break;
    case 'd': case 'D': event.preventDefault(); togglePanel('inspector'); break;
    case 'i': case 'I': event.preventDefault(); togglePanel('info'); break;
    case ',': event.preventDefault(); togglePanel('filters'); break;
    case '?': event.preventDefault(); togglePanel('help'); break;
    case 'u': case 'U': event.preventDefault(); undoLast(); break;
    case 'v': case 'V': event.preventDefault(); cycleReference(); break;
    case 'z': case 'Z':
      event.preventDefault();
      if (active) openLightbox(media(active, 'output'));
      break;
    default: break;
  }
});

/* palette input navigation */
$('palette-input').addEventListener('keydown', event => {
  if (event.key === 'Escape') { event.preventDefault(); closePanel('palette'); }
  if (event.key === 'ArrowDown') { event.preventDefault(); paletteIndex = Math.min(paletteCommands.length - 1, paletteIndex + 1); renderPalette(); }
  if (event.key === 'ArrowUp') { event.preventDefault(); paletteIndex = Math.max(0, paletteIndex - 1); renderPalette(); }
  if (event.key === 'Enter') { event.preventDefault(); runCommand(paletteCommands[paletteIndex]); }
});
$('palette-input').addEventListener('input', () => { paletteIndex = 0; renderPalette(); });

/* ---------- controls ---------- */

function setTheme(theme) {
  const apply = () => {
    if (theme === 'auto') delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
  };
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (document.startViewTransition && !reduce) document.startViewTransition(apply);
  else apply();
  localStorage.setItem('review-theme', theme);
  syncSettings();
}
function boot() {
  document.documentElement.dataset.theme = localStorage.getItem('review-theme') || 'auto';
  if (document.documentElement.dataset.theme === 'auto') delete document.documentElement.dataset.theme;
  $('reviewer').value = localStorage.getItem('review-reviewer') || '';
  $('auto-advance').checked = localStorage.getItem('review-auto-advance') !== 'off';
  $('auto-fill').checked = localStorage.getItem('review-auto-fill') !== 'off';
  if (matchMedia('(max-width:760px)').matches) $('stage').classList.add('compact');

  $('open-queue').addEventListener('click', () => togglePanel('queue'));
  $('open-filters').addEventListener('click', () => togglePanel('filters'));
  $('open-inspector')?.addEventListener('click', () => togglePanel('inspector'));
  $('open-info')?.addEventListener('click', () => togglePanel('info'));
  $('close-palette').addEventListener('click', () => closePanel('palette'));
  $('close-queue').addEventListener('click', () => closePanel('queue'));
  $('close-inspector').addEventListener('click', () => closePanel('inspector'));
  $('close-info').addEventListener('click', () => closePanel('info'));
  $('close-filters').addEventListener('click', () => closePanel('filters'));
  $('close-help').addEventListener('click', () => closePanel('help'));
  $('scrim').addEventListener('click', () => closeAllPanels());
  $('compare').addEventListener('click', () => {
    switchCompactView(compactView === 'ref' ? 'gen' : 'ref');
  });
  for (const button of document.querySelectorAll('#aesthetic-bar .reason[data-reason]')) {
    button.addEventListener('click', () => confirmReason(button.dataset.reason));
  }
  $('aesthetic-cancel').addEventListener('click', () => closeReasonBar());
  $('toast-action').addEventListener('click', () => {
    const retry = toastRetry;
    toastRetry = null;
    hideToast();
    retry?.();
  });
  for (const button of document.querySelectorAll('.verdict[data-preference]')) {
    button.addEventListener('click', () => {
      if (aestheticOpen) closeReasonBar(false);
      decidePreference(Number(button.dataset.preference));
      button.blur();
    });
  }
  $('chip-na').addEventListener('click', markChipNA);
  $('chip-ai').addEventListener('click', adoptChipAI);

  for (const control of ['search', 'batch', 'role', 'preference-filter']) {
    $(control).addEventListener('input', () => { cancelAdvance(); applyFilters(); });
    $(control).addEventListener('change', () => { cancelAdvance(); applyFilters(); });
  }
  $('reviewer').addEventListener('input', () => localStorage.setItem('review-reviewer', $('reviewer').value.trim()));
  $('auto-fill').addEventListener('change', () => localStorage.setItem('review-auto-fill', $('auto-fill').checked ? 'on' : 'off'));
  $('auto-advance').addEventListener('change', () => {
    localStorage.setItem('review-auto-advance', $('auto-advance').checked ? 'on' : 'off');
    if (!$('auto-advance').checked) cancelAdvance();
  });
  for (const button of document.querySelectorAll('.segmented button')) {
    button.addEventListener('click', () => setTheme(button.dataset.theme));
  }
  $('stage-skip').addEventListener('click', () => {
    cancelAdvance();
    if (index + 1 < items.length) goTo(index + 1);
    else toast('已到最后一张', { duration: 1500 });
  });
  $('stage-retry').addEventListener('click', () => {
    imageBust += 1;
    $('stage-error').hidden = true;
    renderStage();
  });
  $('frame-ref').addEventListener('click', () => cycleReference());
  $('frame-main').addEventListener('click', () => {
    if (active) openLightbox(media(active, 'output'));
  });
  $('lightbox').addEventListener('click', event => {
    if (event.target.id !== 'lightbox-img') closeLightbox();
  });
  $('lightbox-close').addEventListener('click', event => { event.stopPropagation(); closeLightbox(); });
  window.addEventListener('resize', () => { if (aestheticOpen) closeReasonBar(false); });
  matchMedia('(max-width:760px)').addEventListener('change', event => {
    $('stage').classList.toggle('compact', event.matches);
  });

  loadProject();
}

async function loadProject() {
  try {
    const response = await fetch('/api/project');
    if (!response.ok) throw new Error('项目数据读取失败');
    project = await response.json();
    document.title = project.title || '角色评审台';
    $('project-title').textContent = project.title || '角色评审台';
    syncSettings();
    applyFilters();
    updateProgress();
  } catch (error) {
    $('empty').hidden = false;
    $('empty').textContent = `${error.message} · 检查本地服务后刷新`;
    toast(error.message, { error: true });
  }
}

boot();
