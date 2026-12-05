/* Reference Review Studio — quiet, keyboard-first review desk. */
'use strict';

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};
const media = (item, slot) => `/media/${encodeURIComponent(item.id)}/${slot}`;
const thumb = item => `/thumb/${encodeURIComponent(item.id)}/output`;

let project = null;
let items = [];
let itemPositions = new Map();
let index = 0;
let active = null;
let refIndex = 0;
let blind = false;
let compactView = 'gen';
let aestheticOpen = null;
let mode = 'judge';
let openPanel = null;
let panelReturnFocus = null;
let refreshAfterPanel = false;
let queueCursor = 0;
let paletteCommands = [];
let paletteIndex = 0;
const imageState = { item: null, main: 'idle', ref: 'idle' };
let imageBust = 0;
const lastEdits = [];
const pendingReviews = new Map();
const failedReviews = new Set();
let latestReview = null;
let shownReview = null;
let inflight = 0;
let advanceTimer = null;
let advanceRevision = 0;
let statusTimer = null;
let toastTimer = null;
let toastRetry = null;
let toastPersistent = false;
let toastReason = null;
let allowDeparture = false;

/* ---------- local data helpers ---------- */

function localOf(item, dim, preview = true) {
  if (!item) return undefined;
  if (preview) {
    const job = queuedReviews(item).findLast(candidate => Object.hasOwn(reviewPreview(candidate), dim));
    if (job) return reviewPreview(job)[dim];
  }
  return project?.ratings?.[item?.id]?.[dim];
}
const autoOf = (item, dim) => project?.auto?.[item?.id]?.[dim];
const applicable = (item, dim) => item?.applicability?.[dim] !== false;
const blindActive = item => Boolean(item === active && blind && item?.recheck);
const reviewerName = () => $('reviewer').value.trim();
const AESTHETIC_REASONS = ['显老', '表情改变', '皱纹/肤质', '妆造/风格', '其他'];
const PREFERENCE_LABELS = {1: '很像 · 喜欢', 2: '有些像 · 不喜欢', 3: '有点儿像 · 可选', 4: '不够像 · 不喜欢', 5: '完全不像 · 很不喜欢'};
const preferenceOf = (item, preview) => localOf(item, 'preference', preview);

function setLocal(item, dim, value) {
  project.ratings[item.id] ||= {};
  if (value === null || value === undefined) delete project.ratings[item.id][dim];
  else project.ratings[item.id][dim] = value;
}
function humanNote(item, dim) {
  if (blindActive(item)) return '';
  const row = localOf(item, dim);
  const system = row?.source ? row.source === 'system' : row?.reviewer === '系统';
  return system || row?.source === 'adopted_ai' || row?.note?.startsWith('采用 AI 建议') ? '' : (row?.note || '');
}

function derivedPreference(item, preview = true) {
  return StudioUI.preferenceLevel(preferenceOf(item, preview), localOf(item, 'likeness', preview), localOf(item, 'aesthetic', preview));
}

// Initialize from committed rows, then adjust only when that item's decision changes.
let markedCount = 0;
let pendingRechecks = 0;
const marked = item => !item.recheck && derivedPreference(item, false) !== null;

/* ---------- feedback ---------- */

function setStatus(text, options = {}) {
  const node = $('status');
  clearTimeout(statusTimer);
  node.textContent = text;
  node.classList.toggle('show', Boolean(text));
  if (openPanel === 'inspector') $('panel-status').textContent = text;
  if (text && !options.persist) statusTimer = setTimeout(() => setStatus(''), 2000);
}

function toast(text, options = {}) {
  if (openPanel === 'inspector') $('panel-status').textContent = text;
  if (!options.replace && !options.persist && toastPersistent) {
    setStatus(text);
    return;
  }
  clearTimeout(toastTimer);
  toastPersistent = Boolean(options.persist);
  toastRetry = options.action?.run || null;
  toastReason = options.reason?.run || null;
  $('panel-retry').hidden = !(options.error && options.action);
  if (!$('panel-retry').hidden) $('panel-retry').textContent = options.action.label;
  const node = $('toast');
  const message = $('toast-text');
  StudioUI.setText(message, text, true);
  message.title = text;
  message.classList.toggle('error', Boolean(options.error));
  StudioUI.setOpen(message, true);
  for (const [button, action] of [[$('toast-action'), options.action], [$('toast-reason'), options.reason]]) {
    if (!action && button === document.activeElement) focusWorkspace();
    button.hidden = !action;
    button.textContent = action?.label || '';
  }
  StudioUI.setOpen(node, true);
  if (!toastPersistent) toastTimer = setTimeout(hideToast, options.duration || 2200);
}

function hideToast() {
  clearTimeout(toastTimer);
  toastPersistent = false;
  toastRetry = null;
  toastReason = null;
  $('panel-retry').hidden = true;
  const node = $('toast');
  if (node.contains(document.activeElement)) focusWorkspace();
  StudioUI.setOpen(node, false);
  StudioUI.setOpen($('toast-text'), false);
}

/* ---------- surfaces ---------- */

const panelNodes = () => ({
  inspector: $('inspector'), info: $('inspector-info'), filters: $('filters'),
  queue: $('queue'), palette: $('palette'), help: $('help'), lightbox: $('lightbox'),
});

function focusWorkspace() {
  const control = panelReturnFocus;
  if (control && !control.disabled && !control.hidden && !control.closest('[inert]')) {
    control.focus({ preventScroll: true });
    if (document.activeElement === control) return;
  }
  const fallback = (judgmentReady() && verdictButtons[0]) || $('open-filters');
  fallback?.focus({ preventScroll: true });
}

function togglePanel(name) {
  if (openPanel === name) closePanel(name);
  else showPanel(name);
}

function showPanel(name, trigger = document.activeElement) {
  if (name === 'info' && (!active || loadedItem !== active || imageState.main === 'loading')) return;
  if (name === 'inspector' && (!judgmentReady() || $('open-inspector').hidden)) return;
  cancelAdvance();
  if (aestheticOpen) closeReasonBar(false);
  if (!openPanel && trigger instanceof HTMLElement && $('workspace').contains(trigger)) panelReturnFocus = trigger;
  const node = panelNodes()[name];
  if (openPanel && openPanel !== name) StudioUI.setOpen(panelNodes()[openPanel], false);
  openPanel = name;
  mode = name;
  $('workspace').inert = true;
  StudioUI.setOpen($('scrim'), name !== 'lightbox');
  StudioUI.setOpen(node, true);
  if (name === 'queue') {
    queueCursor = Math.max(0, index);
    renderQueue();
    focusQueueRow();
  } else if (name === 'palette') {
    openPalette();
  } else if (name === 'inspector') {
    $('panel-status').textContent = $('status').textContent || (!$('toast-text').inert ? $('toast-text').textContent : '');
    renderChips();
  } else if (name === 'info') {
    renderInfo();
    $('close-info').focus({ preventScroll: true });
  } else if (name === 'filters') {
    syncSettings();
    if (!compact.matches && matchMedia('(pointer: fine)').matches) $('search').focus({ preventScroll: true });
    else $('close-filters').focus({ preventScroll: true });
  } else {
    $(name === 'lightbox' ? 'lightbox-close' : 'close-help').focus({ preventScroll: true });
  }
}

function closePanel(name = openPanel, restore = true) {
  if (!name || name !== openPanel) return;
  StudioUI.setOpen(panelNodes()[name], false);
  StudioUI.setOpen($('scrim'), false);
  openPanel = null;
  mode = 'judge';
  $('workspace').inert = false;
  if (refreshAfterPanel) {
    refreshAfterPanel = false;
    applyFilters();
  }
  if (restore) focusWorkspace();
  panelReturnFocus = null;
}

/* ---------- image changes ---------- */

const compact = matchMedia('(max-width: 760px)');
let stageRequest;
let referenceRequest;
let loadingNotice;
let loadedItem;
let displayedBlind = false;
let loadedRef;
let prefetch;

async function readImage(url, signal) {
  const image = new Image();
  image.alt = '';
  image.draggable = false;
  image.decoding = 'async';
  const stop = () => image.removeAttribute('src');
  signal.addEventListener('abort', stop, { once: true });
  image.src = url;
  try {
    await image.decode();
    return signal.aborted ? null : image;
  } catch {
    return null;
  } finally {
    signal.removeEventListener('abort', stop);
  }
}

function showImage(slot, image) {
  if (!image) { slot.replaceChildren(); return; }
  const previous = slot.lastElementChild;
  if (previous?.src === image.src) return;
  previous?.classList.remove('loaded');
  previous?.setAttribute('aria-hidden', 'true');
  image.className = 'loaded';
  if (slot.childElementCount >= 3) {
    slot.replaceChildren(image);
    return;
  }
  slot.append(image);
  const motion = StudioUI.animateChange(image, 'media');
  if (motion && previous) motion.finished.then(() => previous.remove(), () => previous.remove());
  else previous?.remove();
}

// A brief image load should not blur a control the reviewer is using.
function gate(button, disabled) {
  button.disabled = disabled && document.activeElement !== button;
  button.setAttribute('aria-disabled', String(disabled));
}

function judgmentReady() {
  return Boolean(active && imageState.item === active.id && imageState.main === 'ready' && imageState.ref === 'ready');
}

function updateImageReady() {
  const ready = judgmentReady();
  const loading = imageState.main === 'loading' || imageState.ref === 'loading';
  $('stage').setAttribute('aria-busy', String(loading));
  $('zoom-output').disabled = active !== loadedItem || imageState.main !== 'ready';
  $('zoom-reference').disabled = active !== loadedItem || !active?.references?.length || imageState.ref !== 'ready';
  gate($('open-inspector'), !ready);
  if (loadedItem === active) $('open-inspector').hidden = !active || !availableDimensions(active).length;
  gate($('open-info'), !active || loadedItem !== active || imageState.main === 'loading');
  for (const id of ['previous-ref', 'next-ref']) gate($(id), active !== loadedItem || imageState.main === 'loading');
  renderDock();
}

function showStageError() {
  const failed = imageState.main === 'error' || imageState.ref === 'error';
  StudioUI.setOpen($('stage-error'), failed);
  if (!failed) return;
  const canSkip = index < items.length - 1;
  const otherReference = (active?.references?.length || 0) > 1;
  $('stage-error-text').textContent = imageState.main === 'error'
    ? '样片加载失败。请检查原文件是否被移动或更换。' : `参考图加载失败。${otherReference ? '也可以切换参考图。' : ''}`;
  $('stage-skip').hidden = !canSkip;
}

async function renderStage({ retryFocus = null } = {}) {
  const item = active;
  const stage = $('stage');
  stageRequest?.abort();
  referenceRequest?.abort();
  clearTimeout(loadingNotice);
  if (!retryFocus) StudioUI.setOpen($('stage-error'), false);
  if (!item) {
    imageState.item = null;
    imageState.main = 'idle';
    imageState.ref = 'idle';
    loadedItem = null;
    showImage($('slot-main'), null);
    showImage($('slot-ref'), null);
    stage.classList.add('void');
    showEmpty(project.items.length ? '没有符合当前筛选的样片。' : '这个项目还没有样片。', project.items.length ? '清除筛选' : '', clearFilters);
    if (project.items.length) $('empty-action').hidden = !hasFilters();
    updateImageReady();
    return;
  }
  const controller = new AbortController();
  stageRequest = controller;
  const { signal } = controller;
  const refs = item.references || [];
  const currentRef = refs.length ? Math.min(refIndex, refs.length - 1) : 0;
  const bust = imageBust ? `?retry=${imageBust}` : '';
  imageState.item = item.id;
  imageState.main = 'loading';
  imageState.ref = refs.length ? 'loading' : 'ready';
  if (loadedItem) {
    StudioUI.setOpen($('empty'), false);
    loadingNotice = setTimeout(() => showEmpty(`正在载入第 ${index + 1} 张画面…`), 160);
  } else {
    showEmpty('正在载入画面…');
  }
  updateImageReady();
  const [main, reference] = await Promise.all([
    readImage(media(item, 'output') + bust, signal),
    refs.length ? readImage(media(item, currentRef) + bust, signal) : null,
  ]);
  if (signal.aborted) return;
  clearTimeout(loadingNotice);
  StudioUI.setOpen($('empty'), false);
  stage.classList.remove('void');
  loadedItem = item;
  loadedRef = reference ? currentRef : null;
  refIndex = currentRef;
  imageState.main = main ? 'ready' : 'error';
  imageState.ref = !refs.length || reference ? 'ready' : 'error';
  if (main) main.alt = `样片 · ${item.title || item.id}`;
  if (reference) reference.alt = referenceLabel(refs[currentRef]?.label, currentRef, refs.length);
  showImage($('slot-main'), main);
  showImage($('slot-ref'), reference);
  $('frame-ref').hidden = !refs.length;
  stage.querySelector('.stage-inner').classList.toggle('single', !refs.length);
  $('ref-controls').hidden = refs.length < 2;
  StudioUI.setText($('shot-title'), item.title || item.id, true);
  StudioUI.setText($('batch-label'), [item.role, item.batch].filter(Boolean).join(' · '));
  $('batch-label').hidden = !$('batch-label').textContent;
  updateRecheck();
  updateReferenceView();
  referenceCaption();
  const retryWasFocused = retryFocus && document.activeElement === $('stage-retry');
  $('stage-retry').removeAttribute('aria-disabled');
  showStageError();
  updateImageReady();
  renderCounter(true);
  if (retryWasFocused && !openPanel) {
    const recovered = retryFocus === 'ref' ? $('zoom-reference') : $('zoom-output');
    if (!recovered.disabled) recovered.focus({ preventScroll: true });
  }
  if (openPanel === 'inspector') renderChips();
  if (openPanel === 'info') renderInfo();
  prefetchNext();
}

let emptyAction;
function showEmpty(text, label = '', action = null) {
  $('empty-text').textContent = text;
  $('empty-action').hidden = !label;
  $('empty-action').textContent = label;
  emptyAction = action;
  StudioUI.setOpen($('empty'), true);
}

function updateRecheck() {
  const pill = $('recheck-pill');
  if (loadedItem === active) displayedBlind = blindActive(active);
  const visible = displayedBlind;
  if (visible && pill.hidden) StudioUI.animateChange(pill, 'value');
  pill.hidden = !visible;
}

function prefetchNext() {
  const next = items[index + 1];
  if (!next) return;
  const url = media(next, 'output');
  if (prefetch?.src.endsWith(url)) return;
  prefetch = new Image();
  prefetch.fetchPriority = 'low';
  prefetch.src = url;
}

function referenceLabel(label, position, total) {
  const cleaned = String(label || '参考图').replace(/^生成输入\s*/, '参考图 ').replace(/ref_\d+_\d+/, '').trim() || '参考图';
  return total > 1 ? `${cleaned} · ${position + 1}/${total}` : cleaned;
}

function referenceCaption() {
  const refs = active?.references || [];
  $('ref-caption').textContent = refs.length ? referenceLabel(refs[refIndex]?.label, refIndex, refs.length) : '参考图';
}

function updateReferenceView() {
  const refs = loadedItem?.references?.length || 0;
  const showReference = Boolean(refs && compact.matches && compactView === 'ref');
  const compare = $('compare');
  const focused = document.activeElement;
  const unavailable = !compact.matches || !refs;
  if (unavailable && focused === compare) $('next-sample').focus({ preventScroll: true });
  compare.hidden = unavailable;
  $('stage').dataset.view = showReference ? 'ref' : 'gen';
  if (!unavailable && focused?.closest(showReference ? '#frame-main' : '#frame-ref')) compare.focus({ preventScroll: true });
  $('frame-main').inert = showReference;
  $('frame-ref').inert = !refs || (compact.matches && !showReference);
  StudioUI.setText(compare, showReference ? '看样片' : '看参考图');
}

function switchCompactView(view) {
  compactView = view;
  updateReferenceView();
}

async function selectReference(position) {
  const item = active;
  const total = item?.references?.length || 0;
  if (total < 2 || item !== loadedItem || imageState.main === 'loading') return;
  const target = ((position % total) + total) % total;
  if (target === refIndex && imageState.ref === 'ready') return;
  cancelAdvance();
  referenceRequest?.abort();
  const controller = new AbortController();
  referenceRequest = controller;
  refIndex = target;
  imageState.ref = 'loading';
  updateImageReady();
  const image = await readImage(media(item, target), controller.signal);
  if (controller.signal.aborted) return;
  if (image) {
    loadedRef = target;
    image.alt = referenceLabel(item.references[target]?.label, target, total);
    showImage($('slot-ref'), image);
  } else if (loadedRef !== null) {
    refIndex = loadedRef;
    setStatus('这张参考图读不到，已保留上一张。');
  }
  imageState.ref = loadedRef === null ? 'error' : 'ready';
  referenceCaption();
  showStageError();
  updateImageReady();
  if (openPanel === 'info') renderInfo();
}

function cycleReference(delta = 1) {
  if (!active?.references?.length || active !== loadedItem) return;
  if (compact.matches && compactView !== 'ref' && delta === 1) {
    switchCompactView('ref');
    return;
  }
  selectReference(refIndex + delta);
}

/* ---------- preference dock ---------- */

const verdictButtons = [...document.querySelectorAll('.verdict[data-preference]')];

function renderDock() {
  const ready = judgmentReady();
  const level = loadedItem && !displayedBlind ? derivedPreference(loadedItem) : null;
  for (const [i, button] of verdictButtons.entries()) {
    button.setAttribute('aria-pressed', String(i + 1 === level));
    gate(button, !ready);
  }
  updateReviewFeedback();
}

function decidePreference(level) {
  const item = active;
  if (!item || !judgmentReady()) { setStatus('等样片加载完成再判断'); return; }
  const recheck = blindActive(item);
  const selected = !recheck && derivedPreference(item) === level;
  return savePreference(item, selected ? null : level, { recheck });
}

function reasonAvailable(item, row) {
  return row?.score === 2 && row === localOf(item, 'preference', false)
    && !blindActive(item) && !decisionPending(item);
}

function openReasonBar(item, row) {
  if (aestheticOpen) { closeReasonBar(); return; }
  if (mode !== 'judge' || openPanel || !reasonAvailable(item, row)) return;
  cancelAdvance();
  aestheticOpen = { item, row };
  mode = 'aesthetic';
  const bar = $('aesthetic-bar');
  bar.querySelector('.aesthetic-title').textContent = `不喜欢的原因 · ${item.title || item.id}`;
  for (const button of bar.querySelectorAll('[data-reason]')) {
    button.hidden = !button.dataset.reason && !row.note;
    button.setAttribute('aria-pressed', String(Boolean(button.dataset.reason) && button.dataset.reason === row.note));
  }
  StudioUI.setOpen(bar, true);
  const choice = row.note ? bar.querySelector('[data-reason][aria-pressed="true"]') : bar.querySelector('[data-reason]');
  choice.focus({ preventScroll: true });
}

function closeReasonBar(restore = true) {
  if (!aestheticOpen) return;
  aestheticOpen = null;
  if (mode === 'aesthetic') mode = 'judge';
  StudioUI.setOpen($('aesthetic-bar'), false);
  if (!restore) return;
  const trigger = $('toast-reason');
  if (!trigger.hidden && !$('toast').inert) trigger.focus({ preventScroll: true });
  else focusWorkspace();
}

function confirmReason(reason) {
  if (!aestheticOpen) return;
  const { item, row } = aestheticOpen;
  closeReasonBar();
  if (!reasonAvailable(item, row)) return;
  return savePreference(item, 2, { reason: reason === row.note ? '' : reason, reasonRow: row });
}

function savePreference(item, level, { reason = '', recheck = false, reasonRow = null } = {}) {
  const reviewer = reviewerName();
  const payload = {
    item: item.id, level, reason, reviewer, recheck,
    autofill: (level === 1 || level === 2) && !reasonRow && !recheck && $('auto-fill').checked,
  };
  if (reasonRow) {
    payload.reason_for = reasonRow.note || '';
    payload.reason_revision = project.reason_revisions[item.id] ?? 0;
  }
  const row = (score, note = '') => ({ score, note, reviewer, source: 'human', state: score === null ? 'pending' : 'rated' });
  let preview = { preference: null, likeness: null, aesthetic: null };
  if (level !== null) {
    preview = { preference: row(level, reason), aesthetic: row(level === 2 ? 0 : 1, reason) };
    if (!reasonRow) preview.likeness = row(level <= 2 ? 1 : level >= 4 ? 0 : null);
  }
  const label = level === null ? '偏好已清除' : `已记录 · ${PREFERENCE_LABELS[level]}${reason ? ` · ${reason}` : ''}`;
  return enqueueReview({ item, command: { path: '/api/preference', payload, preview, label, reasonRow }, advance: level !== null && !reasonRow });
}

function sameReviewView(view) {
  return view.item === active && view.revision === advanceRevision && view.mode === 'judge' && mode === 'judge' && !openPanel;
}

function scheduleAdvance(job) {
  if (!sameReviewView(job.view) || job.item !== active || !$('auto-advance').checked) return;
  clearTimeout(advanceTimer);
  advanceTimer = setTimeout(() => {
    advanceTimer = null;
    if (sameReviewView(job.view) && $('auto-advance').checked && index + 1 < items.length) goTo(index + 1);
  }, 340);
}

function cancelAdvance() {
  clearTimeout(advanceTimer);
  advanceTimer = null;
  advanceRevision += 1;
}

/* ---------- writes ---------- */

async function postReview(path, payload) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...payload, project_key: project.project_key }),
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(result?.error || `HTTP ${response.status}`);
    error.uncertain = response.status >= 500;
    error.projectChanged = result?.code === 'project_changed';
    if (response.status === 409 && result?.current?.item === payload.item) error.current = result.current;
    throw error;
  }
  if (!result?.rows || typeof result.recheck !== 'boolean') throw new TypeError('服务返回的记录无效');
  return result;
}

function save(item, dim, score, state, note, { source = 'human' } = {}) {
  if (item !== active || !judgmentReady()) {
    setStatus('等图片加载完成再记录');
    return Promise.resolve(false);
  }
  const reviewer = reviewerName();
  const payload = {
    item: item.id, dimension: dim, score, state, note, reviewer, source, recheck: blindActive(item),
    seen_automatic: dim === 'likeness' ? (project.auto[item.id] || {}) : (autoOf(item, dim) ?? null),
  };
  const preview = { [dim]: { score, state, note, reviewer, source } };
  const dimension = project.dimensions[dim]?.[0] || dim;
  const label = `${state === 'pending' ? '已清除评分' : '已记录'} · ${dimension}`;
  return enqueueReview({ item, command: { path: '/api/rating', payload, preview, label } });
}

function queuedReviews(item) { return pendingReviews.get(item?.id) || []; }
function reviewPreview(job) { return job.undoOf ? job.undoOf.before : job.command.preview; }
function decisionPending(item) { return queuedReviews(item).some(job => Object.hasOwn(reviewPreview(job), 'preference')); }

function editsOverlap(first, second) {
  return first.item === second.item && Object.keys(reviewPreview(first)).some(dim => Object.hasOwn(reviewPreview(second), dim));
}

function guardUnload(event) {
  if (!allowDeparture) { event.preventDefault(); event.returnValue = true; }
}

function updateReviewStatus() {
  if (inflight || failedReviews.size) window.addEventListener('beforeunload', guardUnload);
  else window.removeEventListener('beforeunload', guardUnload);
  setStatus(inflight > 1 ? `保存中 · ${inflight}` : inflight ? '保存中…' : '', { persist: Boolean(inflight) });
  refreshUndoControl();
}

function enqueueReview(job) {
  const { item, undoOf } = job;
  const queue = queuedReviews(item);
  const prior = queue.at(-1)?.done;
  if (undoOf) undoOf.undo = job;
  else {
    job.before = Object.fromEntries(Object.keys(job.command.preview).map(dim => [dim, localOf(item, dim) ?? null]));
    lastEdits.push(job);
  }
  queue.push(job);
  pendingReviews.set(item.id, queue);
  for (const failed of failedReviews) {
    if (failed.undoOf ? failed.undoOf === undoOf : editsOverlap(job, failed)) failedReviews.delete(failed);
  }
  cancelAdvance();
  job.view = { item: active, revision: advanceRevision, mode };
  latestReview = job;
  inflight += 1;
  job.done = (prior || Promise.resolve()).catch(() => {}).then(() => runReview(job, queue));
  updateReviewStatus();
  updateReviewView(item, Object.keys(reviewPreview(job)));
  updateReviewFeedback();
  return job.done;
}

function sendWrite(item, command) {
  if (!command.wire) {
    if (command.reasonRow && command.reasonRow !== localOf(item, 'preference', false)) throw new Error('样片的偏好已更新');
    command.wire = { ...command.payload, recheck: command.payload.recheck && Boolean(item.recheck), request_id: crypto.randomUUID() };
  }
  return postReview(command.path, command.wire);
}

function acceptWrite(job, result, before) {
  job.uncertain = false;
  job.undoId = result.undo_id;
  job.before = Object.fromEntries(Object.keys(result.rows).map(dim => [dim, before[dim] ?? null]));
  job.finishedRecheck = job.command.wire.recheck && !result.recheck;
  if (!job.undoId) forgetEdit(job);
}

async function runReview(job, queue) {
  const { item, undoOf, command } = job;
  const before = { ...project.ratings[item.id] };
  const dimensions = new Set(Object.keys(reviewPreview(job)));
  const blockedUndo = undoOf && (undoOf.undoId || undoOf.uncertain) && laterEdits(undoOf).some(edit => edit.item === item && edit.undoId);
  let result;
  let reverted = false;
  try {
    if (!undoOf) {
      result = await sendWrite(item, command);
      acceptWrite(job, result, before);
    } else if (!blockedUndo) {
      // A lost acknowledgement can hide a committed write. Recover its original undo ID first.
      if (!undoOf.undoId && undoOf.uncertain) {
        result = await sendWrite(item, undoOf.command);
        acceptWrite(undoOf, result, before);
      }
      if (undoOf.undoId) {
        undoOf.undoPayload ||= { item: item.id, undo_id: undoOf.undoId, reviewer: job.reviewer, request_id: crypto.randomUUID() };
        result = await postReview('/api/undo', undoOf.undoPayload);
        reverted = true;
      }
    }
  } catch (error) {
    job.error = error;
    job.uncertain = error.uncertain || error instanceof TypeError;
    result = error.current;
  }

  queue.shift();
  if (!queue.length) pendingReviews.delete(item.id);
  inflight -= 1;
  if (undoOf) {
    undoOf.undo = null;
    if (!job.error && !blockedUndo) forgetEdit(undoOf);
  } else if (job.error && !job.uncertain) {
    job.before = {};
    forgetEdit(job);
  }
  const wasBlind = blindActive(item);
  if (result) {
    const wasMarked = marked(item);
    for (const [dim, value] of Object.entries(result.rows)) {
      dimensions.add(dim);
      setLocal(item, dim, value);
    }
    if (Object.hasOwn(result.rows, 'preference')) {
      if (Number.isInteger(result.reason_revision)) project.reason_revisions[item.id] = result.reason_revision;
      else delete project.reason_revisions[item.id];
    }
    if (result.recheck !== Boolean(item.recheck)) {
      pendingRechecks += result.recheck ? 1 : -1;
      dimensions.add('preference'); // Recheck membership can change on a dimension-only reply.
    }
    item.recheck = result.recheck;
    const change = Number(marked(item)) - Number(wasMarked);
    if (change) {
      markedCount += change;
      updateProgress();
    }
    updateRecheckOption();
    if (item === active && (!result.recheck || (reverted && undoOf.finishedRecheck))) blind = result.recheck;
    if (!result.replayed || job.undoId || reverted) job.reasonRow = result.rows.preference;
  }
  const returnToItem = reverted && sameReviewView(job.view);
  const moved = updateReviewView(item, [...dimensions], { settled: true, returnToItem, blindChanged: wasBlind !== blindActive(item) });
  if (job.error) {
    const staleReason = command?.reasonRow && command.reasonRow !== localOf(item, 'preference', false);
    if (!job.undo && !job.error.current && !staleReason && !queue.some(later => !later.undoOf && editsOverlap(later, job))) {
      failedReviews.add(job);
    }
  } else if (!blockedUndo) {
    if (undoOf) job.label = reverted ? '已撤销' : result ? '记录已更新' : '已取消保存';
    else job.label = result.replayed && !job.undoId ? '记录已更新' : command.label;
    if (job.finishedRecheck) job.label += ' · 复核完成';
    if (!moved && job.advance && !job.undo) scheduleAdvance(job);
  }
  updateReviewStatus();
  updateReviewFeedback();
  return !job.error && !blockedUndo;
}

function updateReviewView(item, dimensions, { settled = false, returnToItem = false, blindChanged = false } = {}) {
  const decisionsChanged = dimensions.some(dim => dim === 'preference' || dim === 'likeness' || dim === 'aesthetic');
  const refreshQueue = returnToItem || (settled && decisionsChanged && !decisionPending(item));
  const moved = refreshQueue && refreshReviewQueue(item, { preferItem: returnToItem });
  if (!refreshQueue) refreshQueueRow(item);
  if (item === active) {
    updateRecheck();
    renderDock();
    if (openPanel === 'inspector') {
      (blindChanged ? chipKeys : dimensions).forEach(updateChip);
      updateChipActions();
    }
    if (openPanel === 'info') renderInfo();
  }
  return moved;
}

function updateReviewFeedback() {
  const current = latestReview?.label || latestReview?.error ? latestReview : null;
  const failures = [...failedReviews].filter(retryAvailable);
  const job = failures.findLast(candidate => candidate.item === active) || failures.at(-1) || current;
  const blinded = Boolean(job && blindActive(job.item));
  const activeRow = preferenceOf(active, false);
  const recentReason = job && reasonAvailable(job.item, job.reasonRow);
  const canEditReason = !job?.error || Boolean(job.error.current);
  const reasonItem = canEditReason && (reasonAvailable(active, activeRow) ? active : recentReason ? job.item : null);
  const reasonRow = reasonItem ? (reasonItem === active ? activeRow : job.reasonRow) : null;
  const contextual = reasonItem && reasonItem !== job?.item;
  const retry = Boolean(job && failedReviews.has(job) && retryAvailable(job));
  const targetUndo = Boolean(!contextual && job?.undoId && job !== nextUndo() && canUndo(job));
  const count = failures.length;
  if (shownReview?.job === job && shownReview.blinded === blinded && shownReview.reasonRow === reasonRow
      && shownReview.retry === retry && shownReview.targetUndo === targetUndo && shownReview.count === count) return;
  const shown = { job, blinded, reasonRow, retry, targetUndo, count };
  shownReview = shown;
  if (!job && !reasonItem) { if (toastPersistent) hideToast(); return; }
  $('reopen-project').hidden = !job?.error?.projectChanged;
  const options = { replace: true };
  let text = contextual ? PREFERENCE_LABELS[2] : blinded ? '记录已更新' : job.label;
  if (job?.error) {
    const action = job.undoOf ? '撤销失败' : '保存失败';
    text = job.error.current ? job.error.message : `${action} · ${job.error.message}`;
    if (count > 1) text = `${count} 条待处理 · ${text}`;
    options.error = true;
    if (retry) options.action = { label: '重试', run: () => { if (shownReview === shown) retryReview(job); } };
    else if (job.error.current && job.item !== active) options.action = { label: '查看样片', run: () => jumpTo(job.item) };
  } else {
    if (targetUndo) options.action = { label: '撤销这条', run: () => { if (shownReview === shown) undoReview(job); } };
  }
  if (reasonRow) {
    options.reason = {
      label: reasonRow.note ? '修改原因' : '补充原因',
      run: () => { if (shownReview === shown) openReasonBar(reasonItem, reasonRow); },
    };
  }
  options.persist = Boolean(options.error || options.reason || options.action);
  const subject = contextual && !job?.error ? reasonItem : job.item;
  toast(`${text} · ${subject.title || subject.id}`, options);
}

function retryAvailable(job) { return !job.undoOf || canUndo(job.undoOf); }

function showFailedReview() {
  if (!failedReviews.size) return false;
  const failures = [...failedReviews];
  latestReview = failures.findLast(job => job.item === active && retryAvailable(job)) || failures.findLast(retryAvailable) || failures.at(-1);
  updateReviewFeedback();
  return true;
}

function retryReview(job) {
  if (!failedReviews.has(job) || !retryAvailable(job)) return;
  if (job.undoOf) return undoReview(job.undoOf, job.reviewer);
  failedReviews.delete(job);
  forgetEdit(job);
  return enqueueReview({ item: job.item, command: job.command, advance: job.advance && sameReviewView(job.view) });
}

/* ---------- undo ---------- */

function forgetEdit(edit) {
  const position = lastEdits.indexOf(edit);
  if (position !== -1) lastEdits.splice(position, 1);
}

function laterEdits(edit) { return lastEdits.slice(lastEdits.indexOf(edit) + 1); }

function nextUndo() { return lastEdits.findLast(edit => !edit.undo); }

function refreshUndoControl() {
  const disabled = !nextUndo();
  for (const id of ['undo-last', 'panel-undo']) {
    const control = $(id);
    if (control) control.disabled = disabled;
  }
}

function undoLast() {
  const edit = nextUndo();
  if (edit) return undoReview(edit);
  if (!inflight) setStatus('没有可撤销的操作');
}

function canUndo(edit) {
  return !edit.undo && lastEdits.includes(edit) && !laterEdits(edit).some(later => later.item === edit.item && !later.undo);
}

function undoReview(edit, reviewer = reviewerName()) {
  if (!canUndo(edit)) return;
  if (aestheticOpen) closeReasonBar(false);
  return enqueueReview({ item: edit.item, undoOf: edit, reviewer });
}

/* ---------- navigation and filters ---------- */

function goTo(nextIndex) {
  if (!items.length) return;
  nextIndex = Math.max(0, Math.min(items.length - 1, nextIndex));
  if (active === items[nextIndex]) {
    index = nextIndex;
    renderCounter();
    return;
  }
  cancelAdvance();
  if (aestheticOpen) closeReasonBar(false);
  index = nextIndex;
  active = items[index];
  refIndex = 0;
  blind = Boolean(active.recheck);
  if (!hasFilters()) StudioUI.write(cursorKey(), active.id);
  StudioUI.write(`${cursorKey()}:tab`, active.id, 'session');
  const address = new URL(location.href);
  if (address.searchParams.has('item') && address.searchParams.get('item') !== active.id) {
    address.searchParams.set('item', active.id);
    history.replaceState(null, '', address);
  }
  $('manage-batches').href = `/batches?item=${encodeURIComponent(active.id)}`;
  compactView = 'gen';
  renderStage();
  renderCounter();
  refreshQueueSelection();
}

function move(delta) { goTo(index + delta); }

function renderCounter(animate = false) {
  const position = itemPositions.get(loadedItem);
  const value = position === undefined ? 0 : position + 1;
  StudioUI.setText($('counter-now'), value || !items.length ? String(value) : '—', animate);
  StudioUI.setText($('counter-total'), String(items.length));
  $('counter').setAttribute('aria-label', value ? `第 ${value} 张，共 ${items.length} 张` : `共 ${items.length} 张`);
  for (const [id, disabled] of [['previous-sample', index <= 0 || !active], ['next-sample', index >= items.length - 1 || !active]]) {
    $(id).disabled = !project;
    $(id).setAttribute('aria-disabled', String(disabled));
  }
}

function updateProgress() {
  if (!project) return;
  const total = project.items.length;
  $('progress-count').textContent = `已标 ${markedCount} / ${total}`;
  $('review-progress').setAttribute('aria-valuemax', String(total || 1));
  $('review-progress').setAttribute('aria-valuenow', String(markedCount));
  $('progress-fill').style.transform = `scaleX(${total ? markedCount / total : 0})`;
}

const cursorKey = () => `review-cursor:${project.project_key || project.title}`;
const filters = ['search', 'batch', 'role', 'preference-filter'];
const hasFilters = () => filters.some(id => $(id).value.trim());
const searchText = new WeakMap();

function readFilters() {
  return { query: $('search').value.trim().toLowerCase(), batch: $('batch').value,
    role: $('role').value, preference: $('preference-filter').value };
}

function matchesFilters(item, { query, batch, role, preference } = readFilters()) {
  if (batch && item.batch !== batch || role && item.role !== role) return false;
  if (query && !searchText.get(item).includes(query)) return false;
  if (!preference) return true;
  if (preference === 'recheck') return Boolean(item.recheck);
  if (item.recheck) return false;
  const level = derivedPreference(item, false);
  return preference === 'unmarked' ? level === null : String(level) === preference;
}

function filterItems() {
  const scope = readFilters();
  return Object.values(scope).some(Boolean) ? project.items.filter(item => matchesFilters(item, scope)) : project.items;
}

function applyFilters({ keep = active, reset = false } = {}) {
  if (!project) return;
  cancelAdvance();
  const queueItem = openPanel === 'queue' ? items[queueCursor] : null;
  const queueFocused = document.activeElement?.matches('.queue-item');
  const queueTop = queueItem ? $('queue-list').scrollTop : 0;
  const matches = filterItems();
  if (items !== matches) {
    items = matches;
    itemPositions = new Map(items.map((item, position) => [item, position]));
  }
  const filtered = hasFilters();
  StudioUI.write(`${cursorKey()}:filters`, JSON.stringify(Object.fromEntries(filters.map(id => [id, $(id).value]))), 'session');
  $('clear-active').hidden = !filtered;
  $('clear-filters').hidden = !filtered;
  updateRecheckOption();
  document.querySelector('.verdicts').hidden = !items.length;
  let target = itemPositions.get(keep) ?? -1;
  if (target < 0) target = reset ? 0 : Math.min(Math.max(index, 0), items.length - 1);
  if (!items.length) {
    if (openPanel === 'inspector' || openPanel === 'info') closePanel();
    if (aestheticOpen) closeReasonBar(false);
    active = null;
    blind = false;
    index = 0;
    renderStage();
    renderCounter();
  } else {
    goTo(target);
  }
  if (openPanel === 'queue') {
    const previous = queueCursor;
    queueCursor = itemPositions.get(queueItem) ?? Math.max(0, Math.min(previous, items.length - 1));
    renderQueue(queueItem ? queueTop + (queueCursor - previous) * rowHeight : undefined);
    if (queueFocused) focusQueueRow();
  }
}

function clearFilters() {
  const focused = document.activeElement;
  for (const id of filters) $(id).value = '';
  applyFilters({ reset: true });
  if (focused === $('clear-filters')) $('search').focus({ preventScroll: true });
  if (focused === $('clear-active') || focused === $('empty-action')) $('open-filters').focus({ preventScroll: true });
}

function refreshReviewQueue(item, { preferItem = false } = {}) {
  const previous = active;
  const preference = $('preference-filter').value;
  if (preference) {
    const before = itemPositions.has(item);
    const after = matchesFilters(item);
    if (before !== after) {
      if ((item === active || refreshAfterPanel) && ['inspector', 'info', 'lightbox'].includes(openPanel)) {
        refreshAfterPanel = true;
        return false;
      }
      applyFilters({ keep: preferItem && after ? item : active });
    } else if (preferItem && before) goTo(itemPositions.get(item));
  } else if (preferItem && itemPositions.has(item)) goTo(itemPositions.get(item));
  renderCounter();
  refreshQueueRow(item);
  return previous !== active;
}

/* ---------- queue ---------- */

const rowHeight = 63;
const queueRows = new Map();
let queueFrame = 0;
let queueItems = null;

function createQueueRow(position) {
  const item = items[position];
  const row = el('button', 'queue-item');
  row.type = 'button';
  const image = el('img');
  image.loading = 'lazy';
  image.width = 40;
  image.height = 45;
  image.decoding = 'async';
  image.src = thumb(item);
  image.alt = '';
  const box = el('span', 'qi');
  box.append(el('span', 'idx', `${position + 1}`), el('span', 't', item.title || item.id), el('span', 'v', queueVerdict(item)));
  row.append(image, box);
  row.addEventListener('click', () => { queueCursor = Number(row.dataset.index); selectFromQueue(); });
  positionQueueRow(row, position);
  return row;
}

function positionQueueRow(row, position) {
  row.dataset.index = position;
  row.style.top = `${position * rowHeight}px`;
  StudioUI.setText(row.querySelector('.idx'), String(position + 1));
}

function renderQueueWindow() {
  if (openPanel !== 'queue' || !items.length) return;
  const list = $('queue-list');
  const track = $('queue-track');
  const start = Math.max(0, Math.floor(list.scrollTop / rowHeight) - 4);
  const end = Math.min(items.length, Math.ceil((list.scrollTop + list.clientHeight) / rowHeight) + 4);
  const wanted = new Set([queueCursor]);
  for (let i = start; i < end; i += 1) wanted.add(i);
  for (const [position, row] of queueRows) {
    if (!wanted.has(position) && document.activeElement !== row) {
      row.remove();
      queueRows.delete(position);
    }
  }
  for (const position of wanted) {
    if (position < 0 || position >= items.length) continue;
    if (!queueRows.has(position)) {
      const row = createQueueRow(position);
      const next = [...track.children].find(node => Number(node.dataset.index) > position);
      track.insertBefore(row, next || null);
      queueRows.set(position, row);
    }
  }
  updateQueueSelection();
}

function renderQueue(scrollTop) {
  const list = $('queue-list');
  $('queue-next').hidden = !items.some(needsReview);
  if (queueItems !== items) {
    if (!items.length) {
      queueItems = items;
      queueRows.clear();
      list.replaceChildren(el('p', 'queue-empty', '没有符合当前筛选的样片。'));
      return;
    }
    let track = $('queue-track');
    if (!track) {
      track = el('div', 'queue-track');
      track.id = 'queue-track';
      list.replaceChildren(track);
    }
    const displayed = [...queueRows];
    queueRows.clear();
    for (const [previous, row] of displayed) {
      const position = itemPositions.get(queueItems[previous]);
      if (position === undefined) row.remove();
      else {
        positionQueueRow(row, position);
        queueRows.set(position, row);
      }
    }
    track.style.height = `${items.length * rowHeight}px`;
    queueItems = items;
  }
  for (const [position, row] of queueRows) StudioUI.setText(row.querySelector('.v'), queueVerdict(items[position]));
  list.scrollTop = Math.max(0, scrollTop ?? (queueCursor * rowHeight - list.clientHeight / 2 + rowHeight / 2));
  renderQueueWindow();
}

function focusQueueRow() {
  const row = queueRows.get(queueCursor);
  if (row) row.focus({ preventScroll: true });
  else $('close-queue').focus({ preventScroll: true });
}

function updateQueueSelection() {
  for (const [position, row] of queueRows) {
    row.classList.toggle('picked', position === queueCursor);
    row.tabIndex = position === queueCursor ? 0 : -1;
    row.setAttribute('aria-current', String(position === index));
  }
}

function changeQueueCursor(step) {
  if (!items.length) return;
  queueCursor = Math.max(0, Math.min(items.length - 1, queueCursor + step));
  const list = $('queue-list');
  const top = queueCursor * rowHeight;
  if (top < list.scrollTop) list.scrollTop = top;
  else if (top + rowHeight > list.scrollTop + list.clientHeight) list.scrollTop = top + rowHeight - list.clientHeight;
  renderQueueWindow();
  focusQueueRow();
}

function queueVerdict(item) {
  if (item.recheck) return '需复核';
  const level = derivedPreference(item);
  return level ? PREFERENCE_LABELS[level] : '未判断';
}

function refreshQueueRow(item) {
  if (openPanel !== 'queue') return;
  const row = queueRows.get(itemPositions.get(item));
  if (row) StudioUI.setText(row.querySelector('.v'), queueVerdict(item), true);
  $('queue-next').hidden = !items.some(needsReview);
}

function refreshQueueSelection() {
  if (openPanel === 'queue') updateQueueSelection();
}

function selectFromQueue() {
  if (!items[queueCursor]) return;
  closePanel('queue');
  goTo(queueCursor);
}

/* ---------- settings ---------- */

function fillSelect(select, values) {
  const current = select.value;
  select.replaceChildren(new Option('全部', ''), ...values.map(value => new Option(value, value)));
  select.value = values.includes(current) ? current : '';
}

function setupFilterOptions() {
  const batches = [...new Set(project.items.map(item => item.batch).filter(Boolean))];
  const roles = [...new Set(project.items.map(item => item.role).filter(Boolean))];
  fillSelect($('batch'), batches);
  fillSelect($('role'), roles);
  $('batch-field').hidden = batches.length < 2;
  $('role-field').hidden = roles.length < 2;
  $('scope-settings').hidden = batches.length < 2 && roles.length < 2;
  updateRecheckOption();
}

function updateRecheckOption() {
  $('recheck-option').hidden = !pendingRechecks && $('preference-filter').value !== 'recheck';
}

function syncSettings() {
  $('review-theme').value = StudioUI.theme();
}

/* ---------- dimension inspector ---------- */

let chipIndex = 0;
let chipKeys = [];
let chipItem = null;

function ratingSource(row) {
  const system = row.source ? row.source === 'system' : row.reviewer === '系统';
  return system ? '系统' : row.source === 'adopted_ai' ? '采用 AI' : '人工';
}

function chipStatus(item, dim) {
  if (blindActive(item)) return { text: '原评分已隐藏', cls: '' };
  const rating = localOf(item, dim);
  if (rating?.state === 'not_applicable') return { text: '不适用', cls: 'na' };
  if (rating?.state === 'rated') {
    const source = ratingSource(rating);
    return { text: `${source} ${rating.score} 星`, cls: source === '人工' ? 'rated' : 'auto' };
  }
  if (!applicable(item, dim)) return { text: '取景之外', cls: 'na' };
  const auto = autoOf(item, dim);
  if (Number.isInteger(auto?.score) && dim !== 'artifacts') return { text: `AI 建议 ${auto.score} 星`, cls: 'auto' };
  return { text: auto ? '有参考证据' : '待评分', cls: '' };
}

function availableDimensions(item) {
  return Object.keys(project.dimensions).filter(dim => applicable(item, dim) || (!blindActive(item) && localOf(item, dim)?.state === 'rated'));
}

function focusChip() {
  document.querySelector(`.chip[data-index="${chipIndex}"]`)?.focus();
}

function renderChips() {
  if (!active || !project) return;
  const wrap = $('chips');
  const previous = chipKeys[chipIndex];
  const shiftFocus = !document.activeElement?.closest('#inspector') || wrap.contains(document.activeElement);
  chipKeys = availableDimensions(active);
  if (active !== chipItem) {
    const priority = chipKeys.includes('artifacts') && (blindActive(active) || !localOf(active, 'artifacts')) ? 'artifacts' : previous;
    chipIndex = Math.max(0, chipKeys.indexOf(priority));
    chipItem = active;
  } else {
    chipIndex = Math.max(0, chipKeys.indexOf(previous));
  }
  wrap.replaceChildren(...chipKeys.map((dim, position) => {
    const chip = el('button', 'chip');
    chip.type = 'button';
    chip.dataset.dim = dim;
    chip.dataset.index = position;
    chip.setAttribute('role', 'radio');
    chip.append(el('span', 'name', project.dimensions[dim][0]), el('span', 'state'));
    chip.addEventListener('focus', () => { chipIndex = position; updateChipActions(); });
    chip.addEventListener('click', () => { chipIndex = position; updateChipActions(); });
    paintChip(chip, dim);
    return chip;
  }));
  updateChipActions();
  if (shiftFocus) focusChip();
}

function paintChip(chip, dim) {
  const { text, cls } = chipStatus(active, dim);
  const state = chip.querySelector('.state');
  chip.className = `chip ${cls}`;
  if (state.textContent !== text) {
    if (state.textContent) StudioUI.animateChange(state);
    state.textContent = text;
  }
}

function updateChip(dim) {
  const chip = document.querySelector(`.chip[data-dim="${dim}"]`);
  if (!chip || !active) return;
  paintChip(chip, dim);
}

function updateChipActions() {
  const dim = chipKeys[chipIndex];
  if (!dim || !active) return;
  for (const chip of $('chips').children) {
    const selected = Number(chip.dataset.index) === chipIndex;
    chip.classList.toggle('focused', selected);
    chip.setAttribute('aria-checked', String(selected));
    chip.tabIndex = selected ? 0 : -1;
  }
  const [label, description] = project.dimensions[dim];
  $('chip-focus').textContent = label;
  $('chip-description').textContent = description;
  const rating = blindActive(active) ? null : localOf(active, dim);
  for (const button of $('chip-scores').children) {
    const score = Number(button.dataset.score);
    button.title = project.scale[score];
    button.setAttribute('aria-label', `${score} 星，${project.scale[score]}`);
    button.setAttribute('aria-pressed', String(rating?.state === 'rated' && rating.score === score));
    button.disabled = !applicable(active, dim);
  }
  $('chip-na').setAttribute('aria-pressed', String(rating?.state === 'not_applicable'));
  const auto = autoOf(active, dim);
  const adopt = $('chip-ai');
  const hidden = blindActive(active) || (rating && rating.state !== 'pending') || !applicable(active, dim) || dim === 'artifacts' || !Number.isInteger(auto?.score);
  if (hidden && document.activeElement === adopt) focusChip();
  adopt.hidden = hidden;
  if (!hidden) adopt.textContent = `采用 AI · ${auto.score} 星`;
}

function rateChip(dim, score) {
  if (!active || !dim || !applicable(active, dim)) return;
  const rating = localOf(active, dim);
  const clear = !blindActive(active) && rating?.state === 'rated' && rating.score === score;
  save(active, dim, clear ? null : score, clear ? 'pending' : 'rated', clear ? '' : humanNote(active, dim));
}

function markChipNA() {
  const dim = chipKeys[chipIndex];
  if (!dim || !active) return;
  const clear = !blindActive(active) && localOf(active, dim)?.state === 'not_applicable';
  save(active, dim, null, clear ? 'pending' : 'not_applicable', clear ? '' : humanNote(active, dim));
}

function adoptChipAI() {
  const dim = chipKeys[chipIndex];
  if (!active || $('chip-ai').hidden) return;
  const auto = autoOf(active, dim);
  save(active, dim, auto.score, 'rated', '', { source: 'adopted_ai' });
}

/* ---------- detail sheet ---------- */

function renderInfo() {
  const box = $('info');
  if (!active) { box.replaceChildren(); return; }
  const sameItem = box.dataset.item === active.id;
  const expanded = new Set(sameItem ? [...box.querySelectorAll('details[open]')].map(node => node.dataset.key) : []);
  const focused = sameItem && box.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const scroll = sameItem ? box.scrollTop : 0;
  box.dataset.item = active.id;
  box.replaceChildren();
  const item = active;
  const section = (title, ...children) => {
    const wrap = el('section');
    wrap.append(el('h3', '', title), ...children);
    box.append(wrap);
  };
  section(item.title || item.id, el('p', 'quiet', item.title ? item.id : [item.role, item.batch].filter(Boolean).join(' · ')));
  if (item.prompt) section('生成指令', el('p', '', item.prompt));
  const evidence = [];
  for (const dim of Object.keys(project.dimensions)) {
    const auto = autoOf(item, dim);
    if (auto && !blindActive(item)) evidence.push([dim, auto, localOf(item, dim)]);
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
        const source = ratingSource(human);
        row.append(el('div', 'meta-line', `${source} ${human.score}★${human.note ? ' · ' + human.note : ''}`));
      }
      if (auto.raw !== undefined) {
        const details = el('details');
        details.dataset.key = `evidence-${dim}`;
        details.append(el('summary', '', '证据数据'));
        details.firstElementChild.dataset.key = `summary-${dim}`;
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
    if (level === 3) wrap.append(el('div', 'meta-line', '已记偏好，相似度待定。'));
    section('五级偏好', wrap);
  }
  const pairs = [
    ['取景', item.framing && ({ full: '全身', waist: '腰部以上', chest: '胸部以上', close: '头肩' }[item.framing] || item.framing)],
    ['种子', item.seed], ['模型', item.models?.join('、')],
    ['图像哈希', item.image_sha256], ['工作流哈希', item.workflow_sha256],
  ].filter(([, value]) => value !== undefined && value !== null && value !== '');
  if (pairs.length) {
    const details = el('details');
    details.dataset.key = 'generation';
    const summary = el('summary', '', '生成记录');
    summary.dataset.key = 'summary-generation';
    const kv = el('div', 'kv');
    for (const [key, value] of pairs) kv.append(el('strong', '', key), el('span', '', String(value)));
    details.append(summary, kv);
    box.append(details);
  }
  if (item.references?.length > 1) {
    const refs = el('div', 'ref-list');
    item.references.forEach((ref, position) => {
      const button = el('button', 'button', ref.label || `参考 ${position + 1}`);
      button.type = 'button';
      button.dataset.key = `ref-${position}`;
      button.setAttribute('aria-pressed', String(position === loadedRef));
      button.addEventListener('click', () => selectReference(position));
      refs.append(button);
    });
    section('参考图', refs);
  }
  for (const details of box.querySelectorAll('details')) details.open = expanded.has(details.dataset.key);
  box.scrollTop = scroll;
  if (focused) box.querySelector(`[data-key="${focused}"]`)?.focus({ preventScroll: true });
}

/* ---------- commands ---------- */

function buildCommands() {
  const query = $('palette-input').value.trim().toLowerCase();
  const commands = [];
  if (items.some(needsReview)) commands.push({ label: '跳到下一张未判断', run: nextUnjudged });
  if (nextUndo()) commands.push({ label: '撤销上一步', hint: 'U', run: undoLast });
  if (items.length) commands.push({ label: '打开队列', hint: 'Q', run: () => showPanel('queue') });
  if (active && judgmentReady() && !$('open-inspector').hidden) commands.push({ label: '维度评分', hint: 'D', run: () => showPanel('inspector') });
  if (active && loadedItem === active) commands.push({ label: '样片详情', hint: 'I', run: () => showPanel('info') });
  commands.push({ label: '筛选与设置', hint: ',', run: () => showPanel('filters') });
  commands.push({ label: '快捷键', hint: '?', run: () => showPanel('help') });
  if (project.items.length) commands.push({ label: '导出复核记录', run: () => $('export-feedback').click() });
  if (project.albums_available) commands.push({ label: '打开原图相册', run: () => $('album-link').click() });
  if (!query) return commands;
  for (const [id, type] of [['batch', '批次'], ['role', '角色'], ['preference-filter', '偏好']]) {
    if ($(id).closest('[hidden]')) continue;
    for (const option of $(id).options) {
      if (!option.value || option.hidden) continue;
      commands.push({ label: `${type} · ${option.text}`, run: () => { $(id).value = option.value; applyFilters({ reset: true }); } });
    }
  }
  const matches = commands.filter(command => command.label.toLowerCase().includes(query));
  for (const item of project.items) {
    if (matches.length >= 35) break;
    if (searchText.get(item).includes(query)) matches.push({ label: item.title || item.id, hint: item.batch || '', run: () => jumpTo(item) });
  }
  return matches;
}

function renderPalette() {
  const list = $('palette-list');
  paletteCommands = buildCommands();
  list.replaceChildren(...paletteCommands.map((command, position) => {
    const option = el('li', '', command.label);
    option.id = `palette-command-${position}`;
    option.setAttribute('role', 'option');
    if (command.hint) option.append(el('small', '', command.hint));
    option.addEventListener('click', () => runCommand(command));
    return option;
  }));
  $('palette-empty').hidden = Boolean(paletteCommands.length);
  $('palette-input').setAttribute('aria-expanded', String(Boolean(paletteCommands.length)));
  if (paletteCommands.length) selectCommand(0);
  else $('palette-input').removeAttribute('aria-activedescendant');
}

function selectCommand(position) {
  if (!paletteCommands.length) return;
  paletteIndex = Math.min(Math.max(0, position), paletteCommands.length - 1);
  const nodes = $('palette-list').children;
  for (const [i, node] of Array.from(nodes).entries()) {
    node.classList.toggle('selected', i === paletteIndex);
    node.setAttribute('aria-selected', String(i === paletteIndex));
  }
  const selected = nodes[paletteIndex];
  selected.scrollIntoView({ block: 'nearest' });
  $('palette-input').setAttribute('aria-activedescendant', selected.id);
}

function runCommand(command) {
  if (!command) return;
  closePanel('palette');
  command.run();
}

function openPalette() {
  $('palette-input').value = '';
  renderPalette();
  $('palette-input').focus({ preventScroll: true });
}

function jumpTo(item) {
  if (!itemPositions.has(item)) {
    for (const id of filters) $(id).value = '';
    applyFilters({ keep: item });
  } else goTo(itemPositions.get(item));
}

function needsReview(item) { return Boolean(item.recheck || derivedPreference(item, false) === null); }

function nextUnjudged() {
  if (openPanel === 'queue') closePanel('queue');
  for (let step = 1; step <= items.length; step += 1) {
    const position = (index + step) % items.length;
    if (needsReview(items[position])) { goTo(position); return; }
  }
  toast('当前范围已评完。');
}

function openLightbox(slot, trigger) {
  const shown = $(slot === 'output' ? 'slot-main' : 'slot-ref').querySelector('.loaded');
  if (!shown || loadedItem !== active) return;
  const image = $('lightbox-img');
  image.alt = slot === 'output' ? `样片 · ${active.title || active.id}` : `参考图 · ${$('ref-caption').textContent}`;
  image.src = shown.src;
  showPanel('lightbox', trigger);
}

/* ---------- keyboard ---------- */

function isTyping(target) {
  return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
}

function trapFocus(event, node) {
  const list = [...node.querySelectorAll('button, a[href], input, select, textarea, summary, [tabindex]')]
    .filter(item => item.tabIndex >= 0 && !item.disabled && !item.hidden && !item.closest('[hidden], [inert]') && item.getClientRects().length);
  const first = list[0];
  const last = list[list.length - 1];
  if (!first) return;
  const inside = node.contains(document.activeElement);
  if (event.shiftKey && (!inside || document.activeElement === first)) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && (!inside || document.activeElement === last)) {
    event.preventDefault(); first.focus();
  }
}

function dismissReasonOutside(event) {
  if (aestheticOpen && !event.target.closest?.('#aesthetic-bar, #toast-reason')) closeReasonBar(false);
}
document.addEventListener('click', event => {
  const warning = $('departure-warning');
  if (!warning.inert && !warning.contains(event.target)) {
    event.preventDefault();
    event.stopImmediatePropagation();
    $('cancel-departure').focus({ preventScroll: true });
  }
}, true);
document.addEventListener('click', dismissReasonOutside, true);
document.addEventListener('focusin', dismissReasonOutside);

document.addEventListener('keydown', event => {
  const key = event.key;
  if (!project || event.defaultPrevented || event.isComposing || key === 'Process') return;
  if (event.repeat && !key.startsWith('Arrow')) return;
  if (!$('departure-warning').inert) {
    if (key === 'Tab') trapFocus(event, $('departure-warning'));
    else if (key === 'Escape') { event.preventDefault(); $('cancel-departure').click(); }
    else if (key !== 'Enter' && key !== ' ') event.preventDefault();
    return;
  }
  if (event.key === 'Tab') {
    const target = panelNodes()[openPanel];
    if (target) { trapFocus(event, target); return; }
  }
  if (event.altKey) return;
  const undoContext = ['judge', 'aesthetic', 'inspector', 'queue'].includes(mode) && !isTyping(event.target);
  if ((event.metaKey || event.ctrlKey)) {
    if (key.toLowerCase() === 'k') { event.preventDefault(); togglePanel('palette'); return; }
    if (key.toLowerCase() === 'z' && undoContext && !event.shiftKey && !event.repeat) { event.preventDefault(); undoLast(); }
    return;
  }
  if (key.toLowerCase() === 'u' && undoContext && !event.repeat) { event.preventDefault(); undoLast(); return; }
  if (mode === 'aesthetic') {
    if (key === 'Escape' || (key.toLowerCase() === 'a' && !event.repeat)) { event.preventDefault(); closeReasonBar(); return; }
    if (/^[1-5]$/.test(key)) {
      event.preventDefault();
      if (!event.repeat) confirmReason(AESTHETIC_REASONS[Number(key) - 1]);
      return;
    }
  }
  if (mode === 'palette') {
    if (key === 'Escape') { event.preventDefault(); closePanel('palette'); return; }
    return; // input handles navigation
  }
  if (mode === 'queue') {
    if (key === 'Escape' || key.toLowerCase() === 'q') { event.preventDefault(); closePanel('queue'); return; }
    if (key === 'ArrowDown') { event.preventDefault(); changeQueueCursor(1); return; }
    if (key === 'ArrowUp') { event.preventDefault(); changeQueueCursor(-1); return; }
    if (key === 'Enter' && event.target.closest('.queue-item')) { event.preventDefault(); selectFromQueue(); return; }
    return;
  }
  if (mode === 'inspector') {
    if (key === 'Escape' || key.toLowerCase() === 'd') { event.preventDefault(); closePanel('inspector'); return; }
    if (key === 'ArrowRight' || key === 'ArrowDown') { event.preventDefault(); chipIndex = Math.min(chipKeys.length - 1, chipIndex + 1); updateChipActions(); focusChip(); return; }
    if (key === 'ArrowLeft' || key === 'ArrowUp') { event.preventDefault(); chipIndex = Math.max(0, chipIndex - 1); updateChipActions(); focusChip(); return; }
    if (/^[0-5]$/.test(key) && !event.repeat) { event.preventDefault(); rateChip(chipKeys[chipIndex], Number(key)); return; }
    if (key.toLowerCase() === 'x' && !event.repeat) { event.preventDefault(); markChipNA(); return; }
    if (key.toLowerCase() === 'a' && !event.repeat) { event.preventDefault(); adoptChipAI(); return; }
    return;
  }
  if (mode === 'filters' || mode === 'info' || mode === 'help') {
    if (key === 'Escape') { event.preventDefault(); closePanel(); }
    if (mode === 'filters' && key === ',' && !isTyping(event.target)) { event.preventDefault(); closePanel('filters'); }
    if (mode === 'info' && (key === 'i' || key === 'I')) { event.preventDefault(); closePanel('info'); }
    if (mode === 'help' && key === '?') { event.preventDefault(); closePanel('help'); }
    return;
  }
  if (mode === 'lightbox') {
    if (key === 'Escape' || key.toLowerCase() === 'z') { event.preventDefault(); closePanel('lightbox'); }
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
    case 'q': case 'Q': event.preventDefault(); if (items.length) togglePanel('queue'); break;
    case 'd': case 'D': event.preventDefault(); togglePanel('inspector'); break;
    case 'i': case 'I': event.preventDefault(); togglePanel('info'); break;
    case ',': event.preventDefault(); togglePanel('filters'); break;
    case '?': event.preventDefault(); togglePanel('help'); break;
    case 'a': case 'A': if (!event.repeat && !$('toast-reason').hidden && !$('toast').inert) $('toast-reason').click(); break;
    case 'v': case 'V': event.preventDefault(); if (compact.matches && active?.references?.length === 1) $('compare').click(); else cycleReference(); break;
    case 'z': case 'Z':
      event.preventDefault();
      if (judgmentReady()) openLightbox(compactView === 'ref' && compact.matches ? 'reference' : 'output', document.activeElement);
      break;
    default: break;
  }
});

/* palette input navigation */
$('palette-input').addEventListener('keydown', event => {
  if (event.isComposing || event.key === 'Process') return;
  if (event.key === 'ArrowDown') { event.preventDefault(); selectCommand(paletteIndex + 1); }
  if (event.key === 'ArrowUp') { event.preventDefault(); selectCommand(paletteIndex - 1); }
  if (event.key === 'Enter') { event.preventDefault(); runCommand(paletteCommands[paletteIndex]); }
});
$('palette-input').addEventListener('input', event => { if (!event.isComposing) renderPalette(); });
$('palette-input').addEventListener('compositionend', renderPalette);

/* ---------- controls ---------- */

function boot() {
  $('reviewer').value = StudioUI.read('review-reviewer') || '';
  $('auto-advance').checked = StudioUI.read('review-auto-advance') !== 'off';
  $('auto-fill').checked = StudioUI.read('review-auto-fill') !== 'off';
  refreshUndoControl();
  for (const [button, moveBy] of [['previous-sample', -1], ['next-sample', 1]]) {
    $(button).addEventListener('click', () => {
      if ($(button).getAttribute('aria-disabled') !== 'true') move(moveBy);
    });
  }
  $('undo-last').addEventListener('click', undoLast);
  $('panel-undo').addEventListener('click', undoLast);
  $('panel-retry').addEventListener('click', () => toastRetry?.());
  $('open-palette').addEventListener('click', () => togglePanel('palette'));
  $('open-help').addEventListener('click', () => showPanel('help'));
  $('queue-next').addEventListener('click', nextUnjudged);
  $('queue-list').addEventListener('scroll', () => {
    if (!queueFrame) queueFrame = requestAnimationFrame(() => { queueFrame = 0; renderQueueWindow(); });
  }, { passive: true });
  $('empty-action').addEventListener('click', () => emptyAction?.());
  $('clear-active').addEventListener('click', clearFilters);
  $('clear-filters').addEventListener('click', clearFilters);
  $('toast-reason').addEventListener('click', () => toastReason?.());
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
  $('scrim').addEventListener('click', () => closePanel());
  $('compare').addEventListener('click', () => {
    switchCompactView(compactView === 'ref' ? 'gen' : 'ref');
  });
  for (const button of document.querySelectorAll('#aesthetic-bar .reason[data-reason]')) {
    button.addEventListener('click', () => confirmReason(button.dataset.reason));
  }
  $('aesthetic-cancel').addEventListener('click', () => closeReasonBar());
  $('toast-action').addEventListener('click', () => toastRetry?.());
  for (const [i, button] of verdictButtons.entries()) {
    button.addEventListener('click', () => decidePreference(i + 1));
  }
  for (let score = 0; score < 6; score += 1) {
    const button = el('button', 'button', String(score));
    button.type = 'button';
    button.dataset.score = score;
    button.addEventListener('click', () => rateChip(chipKeys[chipIndex], score));
    $('chip-scores').append(button);
  }
  $('chip-na').addEventListener('click', markChipNA);
  $('chip-ai').addEventListener('click', adoptChipAI);

  for (const id of filters) $(id).addEventListener(id === 'search' ? 'input' : 'change', event => {
    if (!event.isComposing) applyFilters({ reset: true });
  });
  $('search').addEventListener('compositionend', () => applyFilters({ reset: true }));
  $('reviewer').addEventListener('input', () => StudioUI.write('review-reviewer', $('reviewer').value.trim()));
  $('auto-fill').addEventListener('change', () => StudioUI.write('review-auto-fill', $('auto-fill').checked ? 'on' : 'off'));
  $('auto-advance').addEventListener('change', () => {
    StudioUI.write('review-auto-advance', $('auto-advance').checked ? 'on' : 'off');
    if (!$('auto-advance').checked) cancelAdvance();
  });
  $('review-theme').addEventListener('change', () => StudioUI.setTheme($('review-theme').value));
  $('stage-skip').addEventListener('click', () => move(1));
  $('stage-retry').addEventListener('click', event => {
    if (event.currentTarget.getAttribute('aria-disabled') === 'true') return;
    const retryFocus = document.activeElement === event.currentTarget ? (imageState.main === 'error' ? 'main' : 'ref') : null;
    event.currentTarget.setAttribute('aria-disabled', 'true');
    imageBust += 1;
    renderStage({ retryFocus });
  });
  $('previous-ref').addEventListener('click', () => selectReference(refIndex - 1));
  $('next-ref').addEventListener('click', () => selectReference(refIndex + 1));
  $('zoom-output').addEventListener('click', event => openLightbox('output', event.currentTarget));
  $('zoom-reference').addEventListener('click', event => openLightbox('reference', event.currentTarget));
  $('lightbox').addEventListener('click', event => { if (event.target === $('lightbox')) closePanel('lightbox'); });
  $('lightbox-close').addEventListener('click', () => closePanel('lightbox'));
  compact.addEventListener('change', updateReferenceView);
  const updateOrder = () => { if (project) { useBatchOrder(); applyFilters(); } };
  window.addEventListener('pageshow', event => { if (event.persisted) updateOrder(); });
  window.addEventListener('storage', event => { if (event.key === `review-batch-order:${project?.project_key}`) updateOrder(); });
  let departure = 0;
  let destination = null;
  const warning = $('departure-warning');
  const dismissWarning = () => {
    StudioUI.setOpen(warning, false);
    destination = null;
  };
  $('cancel-departure').addEventListener('click', () => {
    dismissWarning();
    if (!$('toast-action').hidden) $('toast-action').focus({ preventScroll: true });
    else focusWorkspace();
  });
  $('proceed-departure').addEventListener('click', () => {
    const url = destination;
    if (!url) return;
    dismissWarning();
    allowDeparture = true;
    location.assign(url);
    setTimeout(() => { allowDeparture = false; }, 1000);
  });
  warning.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.preventDefault(); $('cancel-departure').click(); }
  });
  for (const id of ['export-feedback', 'album-link', 'manage-batches', 'reopen-project']) {
    $(id).addEventListener('auxclick', event => {
      if (inflight || failedReviews.size) {
        event.preventDefault();
        $(id).click();
      }
    });
    $(id).addEventListener('click', async event => {
      if (!inflight && !failedReviews.size) return;
      event.preventDefault();
      const url = event.currentTarget.href;
      const request = ++departure;
      if (inflight) setStatus('正在保存，完成后继续…', { persist: true });
      while (inflight && request === departure) {
        await Promise.all([...pendingReviews.values()].map(queue => queue.at(-1).done));
      }
      if (request !== departure) return;
      if (!failedReviews.size) {
        allowDeparture = true;
        location.assign(url);
        setTimeout(() => { allowDeparture = false; }, 1000);
        return;
      }
      closePanel();
      showFailedReview();
      destination = url;
      const exporting = id === 'export-feedback';
      $('departure-message').textContent = exporting ? '有评审尚未保存。可重试，或只导出已保存的记录。' : '有评审尚未保存。离开后将无法重试这次操作。';
      $('proceed-departure').textContent = exporting ? '导出已保存的记录' : '仍然离开';
      StudioUI.setOpen(warning, true);
      $('cancel-departure').focus({ preventScroll: true });
    });
  }

  loadProject();
}

let importedItems;
function useBatchOrder() {
  importedItems ||= [...project.items];
  let order;
  try { order = JSON.parse(StudioUI.read(`review-batch-order:${project.project_key}`) || '[]'); } catch { order = []; }
  if (!Array.isArray(order) || !order.length) { project.items = importedItems; return; }
  const rank = new Map(order.map((batch, position) => [batch, position]));
  project.items = [...importedItems].sort((a, b) => (rank.get(a.batch || '') ?? order.length) - (rank.get(b.batch || '') ?? order.length));
}

async function loadProject() {
  showEmpty('正在打开项目…');
  try {
    const response = await fetch('/api/project');
    if (!response.ok) throw new Error('无法读取项目');
    project = await response.json();
    project.ratings = Object.assign(Object.create(null), project.ratings);
    project.auto = Object.assign(Object.create(null), project.auto);
    project.reason_revisions = Object.assign(Object.create(null), project.reason_revisions);
    markedCount = 0;
    pendingRechecks = 0;
    useBatchOrder();
    for (const item of project.items) {
      markedCount += Number(marked(item));
      pendingRechecks += Number(Boolean(item.recheck));
      searchText.set(item, [item.title, item.id, item.prompt, item.batch, item.role].filter(Boolean).join(' ').toLowerCase());
    }
    document.title = project.title || '角色评审台';
    $('project-title').textContent = project.title || '角色评审台';
    $('album-link').hidden = !project.albums_available;
    $('open-palette').disabled = false;
    $('open-filters').disabled = false;
    $('open-queue').disabled = !project.items.length;
    $('dock').hidden = !project.items.length;
    $('export-feedback').parentElement.hidden = !project.items.length;
    setupFilterOptions();
    syncSettings();
    const params = new URL(location.href).searchParams;
    const requested = params.get('item');
    if (!requested || params.get('from') === 'batches') {
      let restored;
      try { restored = JSON.parse(StudioUI.read(`${cursorKey()}:filters`, 'session') || '{}'); } catch { restored = {}; }
      for (const id of filters) if (typeof restored?.[id] === 'string') $(id).value = restored[id];
    }
    const saved = StudioUI.read(`${cursorKey()}:tab`, 'session') || StudioUI.read(cursorKey());
    const first = project.items.find(item => item.id === requested) || project.items.find(item => item.id === saved) || project.items.find(needsReview);
    applyFilters({ keep: first, reset: true });
    if (params.get('from') === 'batches') {
      $('open-queue').focus({ preventScroll: true });
      const address = new URL(location.href);
      address.searchParams.delete('from');
      address.searchParams.delete('item');
      history.replaceState(null, '', address);
    }
    updateProgress();
  } catch (error) {
    showEmpty('项目没能打开，请确认本地服务仍在运行。', '重试', loadProject);
  }
}

boot();
