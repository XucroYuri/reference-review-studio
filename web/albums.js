'use strict';

const $ = id => document.getElementById(id);
const ui = window.StudioUI;
const activeStates = new Set(['discovering', 'processing', 'exporting']);
const pickFields = ['crop_pick', 'full_pick'];
const selectionFields = ['picked', 'crop_picked', 'full_picked', 'folded_picked'];
const jobStates = {discovering: '正在查找图片', processing: '正在处理图片', exporting: '正在导出', ready: '完成', failed: '失败', interrupted: '已中断'};
const sessionKey = 'album-workspace';
const views = new Map();
const jobs = new Map();
const deferredPreviews = new WeakMap();
const previewObserver = window.IntersectionObserver && new IntersectionObserver(entries => {
  for (const entry of entries) {
    const slot = deferredPreviews.get(entry.target);
    if (!entry.isIntersecting || !slot) continue;
    deferredPreviews.delete(entry.target);
    previewObserver.unobserve(entry.target);
    requestPreview(slot);
  }
}, {rootMargin: '180px 0px'});
const picker = $('picker');
const excluded = $('excluded');
const dialog = $('editor');
const editorImage = $('editor-img');
const cropFrame = $('editor-frame');
const cropOutline = $('crop-outline');
const cropHandle = $('crop-handle');
const ranges = ['crop-x', 'crop-y', 'crop-side'].map($);
const rangeValues = ranges.map(input => $(`${input.id}-value`));
const panes = [makePane('visible', 'photos'), makePane('hidden', 'hidden-photos')];
const [visiblePane, foldedPane] = panes;
let workspaceKey = '';
let session = readSession(workspaceKey);
let overview, albumList = [], library = '', album = '';
let folder, folderTarget = '', folderError = '', folderLoading = false;
let statusRequest = 0, folderRequest = 0, listRequest = 0, countRequest = 0, appliedCount = 0;
let writeVersion = 0, pickVersion = 0;
let userLibraryVersion = 0;
let listLoading = false, listError = '', refreshAfterList = false;
let counts, polling, savingSession, launching, lastLaunchedJob, editor, undoVisibility;

function makePane(prefix, id) {
  return {
    cards: $(id), state: $(`${prefix}-state`), message: $(`${prefix}-message`),
    skeleton: $(`${prefix}-skeleton`), retry: $(`${prefix}-retry`), nav: $(`${prefix}-nav`),
    pageLabel: $(`${prefix}-page`), prev: $(`${prefix}-prev`), next: $(`${prefix}-next`),
    request: 0, page: 0, target: 0, error: '', loading: false,
  };
}

function readSession(key) {
  let stored;
  try { if (key) stored = JSON.parse(sessionStorage.getItem(key)); } catch { /* Open a fresh workspace. */ }
  return {library: stored?.library || '', albums: stored?.albums || {}, notes: stored?.notes || {}, crops: stored?.crops || {}, cropUndos: stored?.cropUndos || {}};
}

function storeSession() {
  clearTimeout(savingSession);
  if (!workspaceKey) return;
  try { sessionStorage.setItem(workspaceKey, JSON.stringify(session)); } catch { /* Keep drafts in memory if storage is unavailable. */ }
}

function restoreWorkspace(projectKey) {
  if (!projectKey) return;
  const key = `${sessionKey}:${projectKey}`;
  if (workspaceKey === key) return;
  workspaceKey = key;
  session = readSession(key);
}

function offerLegacyDraftDownload() {
  const hasRecord = (records, valid) => records && typeof records === 'object' &&
    !Array.isArray(records) && Object.values(records).some(valid);
  const isBox = box => box === null || (Array.isArray(box) && box.length === 3 && box.every(Number.isInteger));
  const isCrop = crop => typeof crop?.manual === 'boolean' && isBox(crop.box);
  const hasReceipt = ({request} = {}) => Boolean(request?.request_id) && typeof request.request_id === 'string' &&
    Number.isInteger(request.id) && isCrop(request.expected_crop) && isBox(request.box);
  let raw, stored;
  try {
    raw = sessionStorage.getItem(sessionKey);
    stored = JSON.parse(raw);
  } catch {
    return;
  }
  const hasNotes = hasRecord(stored?.notes, note => typeof note?.library === 'string' && note.library && typeof note.value === 'string');
  const hasCrops = hasRecord(stored?.crops, crop => isCrop(crop) || (crop && hasReceipt(crop)));
  const hasUndos = hasRecord(stored?.cropUndos, undo => undo && ((isCrop(undo.before) && isCrop(undo.after)) || hasReceipt(undo)));
  if (!hasNotes && !hasCrops && !hasUndos) return;
  $('legacy-draft-download').href = URL.createObjectURL(new Blob([raw], {type: 'application/json'}));
  show($('legacy-drafts'), true);
}

function scheduleSessionSave() {
  clearTimeout(savingSession);
  savingSession = setTimeout(storeSession, 160);
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, onClick, className = 'button') {
  const node = el('button', text, className);
  node.type = 'button';
  node.addEventListener('click', onClick);
  return node;
}

function text(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

function show(node, visible) {
  if (node.hidden === visible) node.hidden = !visible;
}

function disable(node, disabled) {
  if (node.disabled !== disabled) node.disabled = disabled;
}

function keepFocusWhileBusy(node, busy) {
  if (busy) node.setAttribute('aria-disabled', 'true');
  else node.removeAttribute('aria-disabled');
}

function describe(node, label) {
  if (node.getAttribute('aria-label') !== label) node.setAttribute('aria-label', label);
}

function onScreen(node) {
  const {top, bottom, left, right, width, height} = node.getBoundingClientRect();
  return width > 0 && height > 0 && top < innerHeight && bottom > 0 && left < innerWidth && right > 0;
}

function animateVisible(node, kind) {
  if (onScreen(node)) ui?.animateChange(node, kind);
}

function announce(message, {error = false, undo, focusUndo = false} = {}) {
  const box = $('album-notice');
  const previous = $('message').textContent;
  text($('message'), message);
  box.toggleAttribute('data-error', error);
  show(box, Boolean(message));
  if (undo !== undefined || !message) undoVisibility = undo;
  renderVisibilityUndo();
  if (focusUndo && undoVisibility) $('undo-visibility').focus({preventScroll: true});
  if (message && message !== previous) animateVisible(box, 'region');
}

function renderVisibilityUndo() {
  const button = $('undo-visibility');
  const undo = undoVisibility;
  show(button, Boolean(undo));
  if (!undo) return;
  const busy = Boolean(views.get(undo.id)?.visibilitySaving);
  const label = busy ? '正在撤销…' : (undo.retry ? '重试撤销' : '撤销');
  text(button, label);
  describe(button, `${label} · ${undo.name}`);
  keepFocusWhileBusy(button, busy);
}

async function api(action, params, payload) {
  const query = params ? `?${new URLSearchParams(params)}` : '';
  let response;
  try {
    response = await fetch(`/api/albums/${action}${query}`, payload ? {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Review-Project': overview?.project_key || ''},
      body: JSON.stringify(payload),
    } : undefined);
  } catch {
    throw new Error('无法连接到相册服务。');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const error = new Error(body.error || '相册服务未能完成请求。');
    error.status = response.status;
    if (body.code === 'project_changed') {
      storeSession();
      text($('overview-error-text'), error.message);
      text($('retry-status'), '打开当前项目');
      show($('overview-error'), true);
      error.projectChanged = true;
    }
    throw error;
  }
  return response.json();
}

function albumLabel(name) {
  return name === '.' ? '根目录' : name;
}

function setOptions(select, entries, value, placeholder) {
  const items = entries.length ? entries : [['', placeholder]];
  const existing = new Map([...select.options].map(option => [option.value, option]));
  items.forEach(([id, label], index) => {
    const option = existing.get(id) || new Option(label, id);
    text(option, label);
    if (select.options[index] !== option) select.insertBefore(option, select.options[index] || null);
    existing.delete(id);
  });
  for (const option of existing.values()) option.remove();
  if (select.value !== value) select.value = value;
  disable(select, !entries.length);
}

function hasRoots() {
  if (overview?.roots_count !== undefined) return overview.roots_count > 0;
  return !folder || Boolean(folder.path || folder.directories.length);
}

function scanJob(data = overview, id = library) {
  return data?.jobs.find(job => job.library === id && job.kind === 'scan');
}

function scanProgress(job) {
  return job && `${job.id}/${job.state}/${job.done}/${job.total}`;
}

async function loadOverview(preferredLibrary) {
  clearTimeout(polling);
  const request = ++statusRequest;
  const selection = userLibraryVersion;
  try {
    const result = await api('status');
    if (request !== statusRequest) return;
    if (overview && overview.project_key !== result.project_key) {
      // A restarted service can use the same origin and photo IDs for another project.
      storeSession();
      location.reload();
      return;
    }
    restoreWorkspace(result.project_key);
    const focusTitle = document.activeElement === $('retry-status');
    const first = !overview;
    const previousScan = scanProgress(scanJob());
    overview = result;
    show($('overview-error'), false);
    text($('retry-status'), '重试读取图库');
    const ids = result.libraries.map(entry => entry.id);
    const requested = selection === userLibraryVersion ? preferredLibrary : undefined;
    const next = [requested, library, session.library, ids[0]].find(id => ids.includes(id)) || '';
    setOptions($('library'), result.libraries.map(entry => [entry.id, entry.name]), next, '尚无图库');
    if (next !== library || first) changeLibrary(next);
    else if (previousScan !== scanProgress(scanJob())) void loadAlbums(true);
    renderSetup();
    renderJobs();
    renderCommands();
    if (focusTitle) $('album-title').focus();
  } catch (error) {
    if (request !== statusRequest) return;
    text($('overview-error-text'), `无法读取图库状态。${error.message}`);
    show($('overview-error'), true);
    renderWorkspace();
  } finally {
    if (request === statusRequest && overview?.jobs.some(job => activeStates.has(job.state))) {
      polling = setTimeout(loadOverview, 1600);
    }
  }
}

function renderSetup() {
  if (!overview) return;
  show($('root-config'), !hasRoots());
  show($('model'), !overview.model_ready);
  show(picker, hasRoots());
  if (!library && hasRoots() && !folder && !folderLoading && !folderError) picker.open = true;
  renderFolder();
}

async function browse(path = '', {defaultRoot = false, user = false} = {}) {
  const request = ++folderRequest;
  const focusOrigin = user && document.activeElement !== document.body && document.activeElement;
  folderTarget = path;
  folderLoading = true;
  renderFolder();
  try {
    const result = await api('browse', {path});
    if (request !== folderRequest) return;
    if (defaultRoot && !path && result.directories.length === 1) return browse(result.directories[0].path, {user});
    folderError = '';
    const changed = folder?.path !== result.path;
    folder = result;
    const directories = result.directories.map(dir => {
      const entry = button(dir.name, () => browse(dir.path, {user: true}), 'button quiet folder');
      describe(entry, `打开文件夹 ${dir.name}`);
      return entry;
    });
    const focusLocation = focusOrigin && [focusOrigin, document.body].includes(document.activeElement);
    $('folders').replaceChildren(...directories);
    if (focusLocation) $('location').focus({preventScroll: true});
    if (user && changed && directories.length) animateVisible($('folders'), 'region');
  } catch (error) {
    if (request !== folderRequest) return;
    folderError = `无法读取文件夹。${error.message}`;
  } finally {
    if (request === folderRequest) {
      folderLoading = false;
      renderSetup();
      renderCommands();
      renderWorkspace();
    }
  }
}

function renderFolder() {
  text($('location'), folder?.path || (folder ? '已授权的原图目录' : ''));
  // An empty parent leads back to the configured roots. A null parent has no parent.
  const canGoUp = !!folder && folder.parent !== null;
  show($('up'), canGoUp);
  disable($('up'), !canGoUp || folderLoading);
  show($('scan'), Boolean(folder?.path));
  const pending = pendingPhotoWrites();
  const scanHint = folder?.path && pending.length
    ? (pending.some(view => view.picks?.error) ? '请先处理未保存的选择，再扫描文件夹。' : '请等当前更改保存后再扫描文件夹。') : '';
  const hint = folderLoading ? '正在读取文件夹…' : folderError || scanHint || (
    folder?.truncated ? '仅显示前 500 个子文件夹。' : folder && folder.directories.length === 0
      ? (folder.path ? '此文件夹没有子文件夹，可以直接扫描。' : '尚未授权原图目录。') : ''
  );
  text($('folder-status'), hint);
  $('folder-status').toggleAttribute('data-error', Boolean(folderError && !folderLoading));
  show($('retry-folder'), Boolean(folderError));
  $('retry-folder').setAttribute('aria-disabled', String(folderLoading));
  disable($('scan'), folderLoading || Boolean(folderError) || !overview?.model_ready || isBusy() || pending.length > 0);
  text($('scan'), launching === 'folder' ? '正在启动扫描…' : '扫描此文件夹');
}

function isBusy() {
  return Boolean(launching) || Boolean(overview?.jobs.some(job => activeStates.has(job.state)));
}

function pendingPhotoWrites(id = null) {
  return [...views.values()].filter(view => (id === null || view.library === id) && (view.picks || view.noteSaving || view.cropSaving || view.visibilitySaving));
}

function isPicked(row) {
  return Boolean(row.crop_pick || row.full_pick);
}

function addPickDelta(totals, before, after) {
  const delta = {
    picked: Number(isPicked(after)) - Number(isPicked(before)),
    crop_picked: Number(Boolean(after.crop_pick)) - Number(Boolean(before.crop_pick)),
    full_picked: Number(Boolean(after.full_pick)) - Number(Boolean(before.full_pick)),
    folded_picked: Number(isPicked(after) && isFolded(after)) - Number(isPicked(before) && isFolded(before)),
  };
  for (const field of selectionFields) {
    if (typeof totals[field] === 'number') totals[field] += delta[field];
  }
}

function pickedTotals(writes) {
  const totals = {};
  for (const field of selectionFields) {
    totals[field] = albumList.every(entry => typeof entry[field] === 'number')
      ? albumList.reduce((total, entry) => total + entry[field], 0) : null;
  }
  for (const view of writes) {
    if (view.picks) addPickDelta(totals, view.row, {...view.row, ...view.picks.desired});
  }
  return totals;
}

function renderCommands(animateCount = false) {
  show($('work-actions'), Boolean(library));
  renderFolder();
  const busy = isBusy();
  const writes = pendingPhotoWrites(library);
  const {picked, crop_picked: crops, full_picked: originals, folded_picked: folded} = pickedTotals(writes);
  const retryExport = overview?.jobs.some(job => job.library === library && job.kind === 'export' && ['failed', 'interrupted'].includes(job.state));
  const retryScan = ['failed', 'interrupted'].includes(scanJob()?.state);
  const rootsAvailable = hasRoots();
  disable($('refresh'), !library || !rootsAvailable || !overview?.model_ready || busy || writes.length > 0);
  disable($('export'), !library || !rootsAvailable || !picked || busy || writes.length > 0);
  text($('refresh'), launching === 'rescan' ? '正在启动扫描…' : (retryScan ? '重试扫描' : '重新扫描'));
  text($('export'), launching === 'export' ? '正在启动导出…' : (retryExport ? '重试导出' : '导出所选'));
  text($('scan-context'), !overview?.model_ready ? '配置 SCRFD 模型后可重新扫描。' : '检查新图片和有变化的原图。');
  const context = $('export-context');
  let message = '勾选方裁或原图后即可导出';
  if (picked > 0) {
    const variants = crops !== null && originals !== null ? ` · ${crops} 张方裁、${originals} 张原图` : '';
    const foldedCount = folded === null ? '（也会导出折叠图片中的选择）' : (folded > 0 ? `（含 ${folded} 张折叠图片）` : '');
    message = `当前图库已选 ${picked} 张照片${variants}${foldedCount}`;
  }
  if (writes.length) {
    message += writes.some(view => view.picks?.error) ? ' · 请先重试未保存的选择' : ' · 正在保存更改';
  } else if ([...Object.values(session.notes), ...Object.values(session.crops)].some(draft => draft.library === library && !draft.stale)) {
    message += ' · 导出使用已保存的内容';
  }
  if (context.textContent !== message) {
    text(context, message);
    if (animateCount && library) animateVisible(context);
  }
}

function makeJob() {
  const box = el('div', '', 'album-job');
  const title = el('strong');
  const count = el('p', '', 'quiet');
  const progress = el('progress');
  const detail = el('p', '', 'quiet');
  const copy = button('复制导出路径', async () => {
    try {
      await navigator.clipboard.writeText(detail.textContent);
      announce('导出路径已复制。');
    } catch {
      announce('无法复制导出路径。可以选中路径并手动复制。', {error: true});
    }
  }, 'button job-copy');
  box.append(title, count, progress, detail, copy);
  return {box, title, count, progress, detail, copy, state: ''};
}

function renderJobs() {
  const container = $('jobs');
  const relevant = overview?.jobs.filter(job => job.library === library || job.id === lastLaunchedJob || activeStates.has(job.state)) || [];
  const kept = new Set();
  relevant.forEach((job, index) => {
    const nodes = jobs.get(job.id) || makeJob();
    jobs.set(job.id, nodes);
    kept.add(job.id);
    const label = job.kind === 'scan' ? '扫描' : '导出';
    const libraryName = overview.libraries.find(entry => entry.id === job.library)?.name;
    const heading = `${label} · ${jobStates[job.state] || job.state}${job.library !== library && libraryName ? ` · ${libraryName}` : ''}`;
    text(nodes.title, heading);
    if (nodes.state !== job.state && job.library === library) text($('job-announcement'), heading);
    nodes.state = job.state;
    const count = job.total ? `${job.done} / ${job.total} 张` : (job.done ? `已发现 ${job.done} 张` : '');
    text(nodes.count, count);
    show(nodes.count, Boolean(count));
    const hasProgress = job.total > 0 && activeStates.has(job.state);
    show(nodes.progress, hasProgress);
    if (hasProgress) {
      describe(nodes.progress, `${label}进度`);
      if (nodes.progress.max !== job.total) nodes.progress.max = job.total;
      if (nodes.progress.value !== job.done) nodes.progress.value = job.done;
    }
    nodes.box.toggleAttribute('data-error', ['failed', 'interrupted'].includes(job.state));
    text(nodes.detail, job.detail || '');
    show(nodes.detail, Boolean(job.detail));
    show(nodes.copy, job.kind === 'export' && job.state === 'ready' && Boolean(job.detail));
    if (container.children[index] !== nodes.box) container.insertBefore(nodes.box, container.children[index] || null);
  });
  for (const [id, nodes] of jobs) {
    if (!kept.has(id)) {
      nodes.box.remove();
      jobs.delete(id);
    }
  }
  show(container, Boolean(relevant.length));
}

async function launch(kind) {
  const fromFolder = kind === 'folder';
  if (isBusy() || pendingPhotoWrites(fromFolder ? null : library).length) return;
  const originLibrary = library;
  const path = folder?.path;
  const isExport = kind === 'export';
  launching = kind;
  renderCommands();
  try {
    const action = isExport ? 'export' : 'scan';
    const result = await api(action, null, fromFolder ? {path} : {library: originLibrary});
    const preferred = fromFolder && library === originLibrary ? result.library : undefined;
    if (fromFolder && folder?.path === path && !folderLoading) picker.open = false;
    // Keep polling even if the first status read after accepting the job fails.
    overview.jobs = [{id: result.job, library: result.library, kind: action, state: isExport ? 'exporting' : 'discovering', done: 0, total: 0},
      ...overview.jobs.filter(job => job.library !== result.library || job.kind !== action)];
    lastLaunchedJob = result.job;
    renderJobs();
    announce(isExport ? '已开始导出所选图片。' : '已开始扫描原图。');
    await loadOverview(preferred);
  } catch (error) {
    announce(`${isExport ? '无法开始导出。' : '无法开始扫描。'}${error.message}`, {error: true});
    if (!error.projectChanged) void loadOverview();
  } finally {
    launching = null;
    renderCommands();
  }
}

function changeLibrary(id) {
  library = id;
  if (id) {
    session.library = id;
    scheduleSessionSave();
  }
  albumList = [];
  listError = '';
  refreshAfterList = false;
  listRequest++;
  listLoading = Boolean(id);
  setOptions($('album'), [], '', id ? '加载相册…' : '暂无相册');
  changeAlbum('');
  renderJobs();
  if (id) void loadAlbums(true);
}

function changeAlbum(name, user = false) {
  album = name;
  if (library && name && user) {
    session.albums[library] = name;
    scheduleSessionSave();
  }
  counts = null;
  appliedCount = 0;
  excluded.open = false;
  show(excluded, false);
  for (const pane of panes) {
    pane.request++;
    Object.assign(pane, {page: 0, target: 0, error: '', result: null, loading: false, queued: false});
    pane.cards.replaceChildren();
    renderPane(pane);
  }
  pruneViews();
  renderWorkspace();
  renderCounts();
  renderCommands();
  if (album) void loadPane(visiblePane, {user});
}

async function loadAlbums(reloadPages = false) {
  if (!library) return;
  refreshAfterList ||= reloadPages;
  const id = library;
  const request = ++listRequest;
  const selectionAtStart = pickVersion;
  const savingPicks = pendingPhotoWrites(library).some(view => view.picks || view.cropSaving || view.visibilitySaving);
  if (!albumList.length) {
    listLoading = true;
    renderWorkspace();
  }
  try {
    const result = await api('list', {library: id});
    if (request !== listRequest) return;
    if (savingPicks || selectionAtStart !== pickVersion || pendingPhotoWrites(library).some(view => view.picks || view.cropSaving || view.visibilitySaving)) {
      const previous = new Map(albumList.map(entry => [entry.album, entry]));
      for (const entry of result) {
        const known = previous.get(entry.album);
        if (!known) continue;
        for (const field of selectionFields) entry[field] = known[field];
      }
    }
    const focusHeading = document.activeElement === $('retry-library');
    albumList = result;
    listError = '';
    const names = albumList.map(entry => entry.album);
    const readyAlbum = albumList.find(entry => entry.ready > 0)?.album;
    const currentEntry = albumList.find(entry => entry.album === album);
    const defaultAlbum = currentEntry?.ready ? album : readyAlbum;
    const next = [session.albums[id], defaultAlbum, album, names[0]]
      .find(name => names.includes(name)) || '';
    setOptions($('album'), albumList.map(entry => [entry.album, albumLabel(entry.album)]), next, '暂无相册');
    const reload = refreshAfterList;
    refreshAfterList = false;
    if (next !== album) changeAlbum(next);
    else if (reload && album) reloadPhotoPages();
    if (focusHeading) $(album ? 'available-label' : 'album-title').focus();
  } catch (error) {
    if (request !== listRequest) return;
    listError = `无法读取相册列表。${error.message}`;
  } finally {
    if (request === listRequest) {
      listLoading = false;
      renderWorkspace();
      renderCommands();
    }
  }
}

function renderWorkspace() {
  let title = '原图图库';
  let message = '';
  if (album) title = albumLabel(album);
  else if (!overview) {
    const failed = !$('overview-error').hidden;
    title = failed ? '图库状态暂不可用' : '加载相册…';
    if (!failed) message = '正在读取图库。';
  } else if (!library) {
    title = '开始整理原图';
    if (!hasRoots()) message = '添加已授权的原图目录后，即可创建图库。';
    else if (!overview.model_ready) message = '配置人脸检测模型后，即可扫描原图并生成方裁。';
    else message = '选择要扫描的文件夹，建立第一个图库。';
  } else {
    title = overview.libraries.find(entry => entry.id === library)?.name || title;
    const scan = scanJob();
    if (listLoading) message = '正在读取相册列表。';
    else if (activeStates.has(scan?.state)) message = '扫描发现图片后，相册会自动显示。';
    else if (scan?.state === 'failed' || scan?.state === 'interrupted') message = '此次扫描未完成。可重新扫描图库。';
    else message = '此图库没有可用的相册。添加原图后，可以重新扫描。';
  }
  if (listError) message = listError;
  text($('album-title'), title);
  show($('workspace-state'), Boolean(message));
  $('workspace-state').toggleAttribute('data-error', Boolean(listError));
  text($('workspace-message'), message);
  show($('workspace-skeleton'), Boolean(message) && (!overview || (listLoading && !album)) && !listError);
  show($('retry-library'), Boolean(listError));
  show($('available'), Boolean(album));
}

function renderCounts() {
  const current = counts && album;
  show($('album-count'), Boolean(current));
  if (current) text($('album-count'), `${counts.visible} 张可用 · ${counts.hidden} 张折叠`);
  show(excluded, Boolean(current && counts.hidden));
  if (current && counts.hidden) text($('excluded-label'), `折叠图片 · ${counts.hidden} 张`);
  else excluded.open = false;
  show($('view-folded'), Boolean(current && counts.visible === 0 && counts.hidden));
}

function renderPane(pane) {
  const folded = pane === foldedPane;
  const initial = !pane.result;
  const size = pane.result?.page_size || 1;
  const total = pane.result?.[folded ? 'hidden' : 'visible'] || 0;
  const pages = Math.max(1, Math.ceil(total / size));
  const showLoading = pane.loading && (initial || pane.target !== pane.page || Boolean(pane.error));
  let message = pane.error;
  if (showLoading) message = initial ? `正在加载${folded ? '折叠' : '可用'}图片…` : `正在加载第 ${pane.target + 1} 页…`;
  if (!message && !initial && !total) {
    const entry = albumList.find(item => item.album === album);
    if (!folded && entry?.ready < entry?.total && !counts?.hidden) message = '图片完成预处理后会显示在这里。';
    else message = folded ? '这一相册暂无折叠图片。' : '这一相册暂无可用图片。';
  }
  show(pane.state, Boolean(message));
  pane.state.toggleAttribute('data-error', Boolean(pane.error && !pane.loading));
  text(pane.message, message);
  show(pane.skeleton, showLoading);
  show(pane.retry, Boolean(pane.error));
  pane.retry.setAttribute('aria-disabled', String(pane.loading));
  show(pane.nav, pages > 1);
  if (pages > 1) text(pane.pageLabel, `第 ${pane.page + 1} / ${pages} 页`);
  disable(pane.prev, pane.loading || pane.page === 0);
  disable(pane.next, pane.loading || pane.page >= pages - 1);
}

function paneHeading(pane) {
  return $(pane === foldedPane && !excluded.hidden ? 'excluded-label' : 'available-label');
}

function reloadPhotoPages() {
  void loadPane(visiblePane);
  if (excluded.open && !excluded.hidden) void loadPane(foldedPane);
}

async function loadPane(pane, {page = pane.target, user = false, jump = false} = {}) {
  const folded = pane === foldedPane;
  if (!album || (folded && (!excluded.open || excluded.hidden))) return;
  if (!user && pane.loading) {
    pane.queued = true;
    return;
  }
  const request = ++pane.request;
  const origin = document.activeElement;
  const keyboardOrigin = user && origin?.matches(':focus-visible');
  const retainedFocus = () => document.activeElement === origin || document.activeElement === document.body;
  const valid = () => request === pane.request && (!folded || excluded.open);
  const query = {library, album};
  if (folded) query.hidden = 1;
  pane.target = page;
  pane.loading = true;
  renderPane(pane);
  try {
    // Results requested before a committed edit may carry the previous values or folder membership.
    while (valid()) {
      const version = writeVersion;
      const read = ++countRequest;
      const result = await api('page', {...query, page});
      if (!valid()) return;
      if (version !== writeVersion) continue;
      const total = folded ? result.hidden : result.visible;
      const end = Math.max(0, Math.ceil(total / result.page_size) - 1);
      if (page > end) {
        page = end;
        continue;
      }
      const focusHeading = document.activeElement === pane.retry || (jump && retainedFocus());
      pane.error = '';
      const before = pane.result?.items.map(row => row.id).join(',');
      pane.result = result;
      pane.page = pane.target = page;
      if (read >= appliedCount) {
        appliedCount = read;
        counts = {visible: result.visible, hidden: result.hidden};
        renderCounts();
      }
      reconcileCards(pane, result.items);
      if (focusHeading) {
        const target = paneHeading(pane);
        target.focus({preventScroll: true});
        target.scrollIntoView({block: 'start'});
      }
      if (user && result.items.length && before !== result.items.map(row => row.id).join(',')) {
        animateVisible($(folded ? 'excluded-label' : 'available-label'), 'region');
      }
      break;
    }
  } catch (error) {
    if (valid()) pane.error = `无法读取${folded ? '折叠' : '可用'}图片。${error.message}`;
  } finally {
    if (request === pane.request) {
      pane.loading = false;
      renderPane(pane);
      if (pane.error && keyboardOrigin && retainedFocus()) pane.retry.focus({preventScroll: true});
      pruneViews();
      const queued = pane.queued;
      pane.queued = false;
      if (queued && !pane.error) void loadPane(pane);
    }
  }
}

function media(row, mode) {
  const query = new URLSearchParams();
  if (row.media_version) query.set('v', row.media_version);
  if (mode === 'crop' && row.box) query.set('box', row.box.join(','));
  return `/album-media/${row.id}/${mode}${query.size ? `?${query}` : ''}`;
}

function retryURL(url, attempt) {
  return attempt ? `${url}${url.includes('?') ? '&' : '?'}retry=${attempt}` : url;
}

function buildSlot(view, mode, label) {
  const figure = el('figure', '', 'photo-slot');
  const stage = el('div', '', 'preview-stage');
  const preview = button('', event => openEditor(view, mode, event.currentTarget), 'preview-open');
  preview.dataset.preview = mode;
  describe(preview, `查看 ${view.name} 的${label}`);
  const state = el('div', '', 'preview-state');
  const status = el('p', '', 'quiet');
  const retry = button('重试预览', () => {
    if (!slot.incoming) requestPreview(slot, {retrying: true});
  });
  retry.dataset.previewRetry = mode;
  describe(retry, `重试预览 · ${view.name} 的${label}`);
  state.append(status, retry);
  stage.append(preview, state);
  const caption = el('figcaption');
  const pickLabel = el('label', '', 'photo-pick');
  const pick = el('input');
  pick.type = 'checkbox';
  pick.dataset.pick = mode;
  describe(pick, `选用${label} · ${view.name}`);
  pick.addEventListener('change', () => {
    view.pickTarget = pick;
    changePick(view, `${mode}_pick`, pick.checked);
  });
  pickLabel.append(pick, el('span', `选用${label}`));
  caption.append(pickLabel);
  figure.append(stage, caption);
  const slot = {figure, preview, state, status, retry, pick, url: '', attempt: 0};
  return slot;
}

function renderPreview(slot, message, {failed = false, retrying = false} = {}) {
  // Keep the retry control and its focus until the request settles.
  show(slot.preview, Boolean(slot.image || (slot.url && !failed)));
  show(slot.state, Boolean(message));
  slot.state.classList.toggle('has-image', Boolean(slot.image));
  text(slot.status, message);
  show(slot.retry, failed || retrying);
  keepFocusWhileBusy(slot.retry, retrying);
}

function requestPreview(slot, {animate = false, retrying = false} = {}) {
  slot.incoming?.remove();
  if (!slot.url) return;
  const image = el('img');
  image.alt = '';
  image.loading = 'lazy';
  image.decoding = 'async';
  image.draggable = false;
  image.dataset.pending = '';
  slot.incoming = image;
  image.addEventListener('load', async () => {
    if (slot.image) await image.decode().catch(() => {});
    if (slot.incoming !== image) return;
    const previous = slot.image;
    const focusPreview = document.activeElement === slot.retry;
    slot.incoming = null;
    slot.image = image;
    delete image.dataset.pending;
    renderPreview(slot, '');
    if (focusPreview) slot.preview.focus({preventScroll: true});
    if (previous && animate && onScreen(slot.preview)) {
      const fade = ui?.animateChange(image, 'media');
      if (fade) {
        void fade.finished.catch(() => {}).then(() => previous.remove());
        return;
      }
    }
    previous?.remove();
  }, {once: true});
  image.addEventListener('error', () => {
    if (slot.incoming !== image) return;
    slot.incoming = null;
    image.remove();
    const focused = !slot.image && document.activeElement === slot.preview;
    renderPreview(slot, slot.image ? '更新的预览未能加载' : '预览未能加载', {failed: true});
    if (focused) slot.retry.focus({preventScroll: true});
  }, {once: true});
  image.src = retryURL(slot.url, slot.attempt++);
  slot.preview.append(image);
  renderPreview(slot, slot.image && !retrying ? '' : '正在加载预览…', {retrying});
}

function updatePreview(view, mode, animate = false) {
  const slot = view[mode];
  const row = view.row;
  const available = Boolean(row.width && (mode === 'full' || row.box));
  const url = available ? media(row, mode) : '';
  if (url === slot.url && (url || slot.unavailable)) return;
  slot.url = url;
  slot.attempt = 0;
  if (available) {
    const retrying = document.activeElement === slot.retry;
    slot.unavailable = false;
    if (previewObserver && !slot.incoming && !slot.image && !retrying) {
      // Start only the previews near the viewport when a whole page of files changes.
      deferredPreviews.set(slot.figure, slot);
      previewObserver.observe(slot.figure);
      renderPreview(slot, '正在加载预览…');
    } else {
      requestPreview(slot, {animate, retrying});
    }
  } else {
    deferredPreviews.delete(slot.figure);
    previewObserver?.unobserve(slot.figure);
    slot.unavailable = true;
    slot.preview.replaceChildren();
    slot.image = slot.incoming = null;
    renderPreview(slot, mode === 'crop' ? '暂无方裁' : '原图无法读取');
  }
}

function makePhoto(row) {
  const card = $('photo-template').content.firstElementChild.cloneNode(true);
  const id = String(row.id);
  const name = row.relative.split('/').at(-1);
  const view = {id, card, library, album, row, name, key: JSON.stringify([library, id, row.relative])};
  card.dataset.photoId = id;
  card.querySelector('.photo-name').textContent = name;
  card.querySelector('.photo-name').title = row.relative;
  view.reason = card.querySelector('.photo-reason');
  view.crop = buildSlot(view, 'crop', '方裁');
  view.full = buildSlot(view, 'full', '原图');
  card.querySelector('.album-pair').append(view.crop.figure, view.full.figure);
  view.pickStatus = card.querySelector('.photo-pick-status');
  view.pickRetry = card.querySelector('[data-retry-pick]');
  view.pickRetry.addEventListener('click', () => void persistPicks(view));
  describe(view.pickRetry, `重试保存 ${name} 的选择`);
  view.edit = card.querySelector('[data-edit-crop]');
  view.edit.addEventListener('click', () => openEditor(view, 'edit', view.edit));
  view.undoCrop = card.querySelector('[data-undo-crop]');
  view.undoCrop.addEventListener('click', () => undoSavedCrop(view));
  view.undoFeedback = card.querySelector('.crop-undo-feedback');
  view.fold = card.querySelector('[data-photo-visibility]');
  view.fold.addEventListener('click', () => changeVisibility(view));
  view.notes = card.querySelector('.photo-note');
  view.note = card.querySelector('.note-input');
  view.note.dataset.noteId = id;
  describe(view.note, `${name} 的标注或折叠理由`);
  view.noteState = card.querySelector('.note-state');
  view.noteFeedback = card.querySelector('.note-feedback');
  view.noteSave = card.querySelector('[data-save-note]');
  view.noteDiscard = card.querySelector('[data-discard-note]');
  view.note.addEventListener('input', () => setNoteDraft(view, view.note.value));
  card.querySelector('.note-form').addEventListener('submit', event => {
    event.preventDefault();
    void saveNote(view);
  });
  view.noteDiscard.addEventListener('click', () => void discardNote(view));
  if (session.notes[view.key]) view.notes.open = true;
  return view;
}

function reconcileCards(pane, rows) {
  const container = pane.cards;
  const focused = container.contains(document.activeElement) ? document.activeElement : null;
  let picksInvalidated = false;
  const cards = rows.map(row => {
    const id = String(row.id);
    const view = views.get(id) || makePhoto(row);
    views.set(id, view);
    view.page = pane.page;
    const previous = view.row;
    const newSource = sourceVersion(row) !== sourceVersion(previous);
    if (newSource) {
      for (const slot of [view.crop, view.full]) {
        slot.preview.replaceChildren();
        slot.image = slot.incoming = null;
        slot.url = '';
      }
    }
    if (view.picks && (newSource || !row.width || (!row.box && view.picks.desired.crop_pick))) {
      view.picks = null;
      view.pickNotice = newSource ? '原图已更新。请重新查看照片后再选择。' : '可选图片已更新。请重新查看照片后再选择。';
      picksInvalidated = true;
    }
    if (view.picks || view.cropSaving) row.crop_pick = previous.crop_pick;
    if (view.picks) row.full_pick = previous.full_pick;
    if (view.noteSaving) row.note = previous.note;
    if (view.visibilitySaving) row.visibility = previous.visibility;
    if (view.cropSaving) {
      row.box = previous.box;
      row.manual_crop = previous.manual_crop;
    }
    view.row = row;
    const draft = session.crops[view.key];
    if (draft && !draft.stale && draft.version !== sourceVersion(view.row)) {
      draft.stale = true;
      scheduleSessionSave();
      renderCommands();
    }
    if (draft?.conflict && draft.request && !view.picks && !view.cropSaving &&
        draft.version === sourceVersion(row) && matchesCrop(row, draft.request.expected_crop)) {
      delete draft.conflict;
      if (editor?.view === view) editor.error = '';
      storeSession();
    }
    renderPhoto(view);
    if (editor?.view === view) renderEditor();
    return view.card;
  });
  if (picksInvalidated) {
    pickVersion++;
    void loadAlbums();
  }
  if (!cards.some(card => card.parentElement === container)) {
    container.replaceChildren(...cards);
  } else {
    // Remove departed rows first so surviving notes keep focus and their text selection.
    const wanted = new Set(cards);
    for (const node of [...container.children]) {
      if (!wanted.has(node)) node.remove();
    }
    cards.forEach((card, index) => {
      const next = container.children[index];
      if (next !== card) container.insertBefore(card, next || null);
    });
  }
  if (focused && document.activeElement === document.body) {
    const retained = container.contains(focused) && !focused.matches(':disabled') && focused.getClientRects().length;
    const target = retained ? focused : paneHeading(pane);
    target.focus();
  }
}

function pruneViews() {
  if (panes.some(pane => pane.loading)) return;
  for (const [id, view] of views) {
    if (!view.card.isConnected && !view.picks && !view.noteSaving && !view.cropSaving && !view.visibilitySaving && !view.visibilityMove && editor?.view !== view) {
      for (const {figure} of [view.crop, view.full]) {
        deferredPreviews.delete(figure);
        previewObserver?.unobserve(figure);
      }
      views.delete(id);
    }
  }
}

function isFolded(row) {
  return row.visibility === 'hide' || (row.visibility === 'auto' && Boolean(row.reason));
}

function canCrop(row) {
  return Math.min(row.width, row.height) >= 16;
}

function renderPhoto(view, animateCrop = false) {
  text(view.reason, view.row.reason_label || '');
  show(view.reason, Boolean(view.row.reason_label));
  updatePreview(view, 'crop', animateCrop);
  updatePreview(view, 'full');
  renderPicks(view);
  renderNote(view);
  const draft = cropDraft(view);
  show(view.edit, canCrop(view.row));
  if (view.cropSaving) view.edit.setAttribute('aria-disabled', 'true');
  else view.edit.removeAttribute('aria-disabled');
  text(view.edit, draft ? '继续方裁草稿' : '调整方裁');
  describe(view.edit, `${view.edit.textContent} · ${view.name}`);
  const foldLabel = isFolded(view.row) ? '移到可用' : '折叠此图';
  const moveLabel = view.visibilitySaving ? '正在保存…' : (view.visibilityMove ? '重试移动' : foldLabel);
  text(view.fold, moveLabel);
  describe(view.fold, `${moveLabel} · ${view.name}`);
  keepFocusWhileBusy(view.fold, Boolean(view.visibilitySaving));
}

async function writePhoto(view, changes) {
  const {id, media_version} = view.row;
  await api('choose', null, {id, media_version, project_key: overview?.project_key, ...changes});
  writeVersion++;
}

async function readPhoto(view) {
  const {items} = await api('page', {library: view.library, album: view.album, page: view.page, hidden: Number(isFolded(view.row))});
  const row = items.find(item => item.id === view.row.id && item.relative === view.row.relative);
  if (!row) throw new Error('图片已移出当前页，请找到照片后重试。');
  return row;
}

function renderPicks(view) {
  const selected = view.picks?.desired || view.row;
  const slots = [view.crop, view.full];
  slots.forEach((slot, index) => {
    const checked = Boolean(selected[pickFields[index]]);
    if (slot.pick.checked !== checked) slot.pick.checked = checked;
    disable(slot.pick, !slot.url || Boolean(view.cropSaving));
  });
  const error = view.picks?.error;
  const running = Boolean(view.picks?.running);
  const retrying = running && !view.pickRetry.hidden;
  const showRetry = Boolean(error) || retrying;
  const focus = !showRetry && document.activeElement === view.pickRetry;
  const message = error ? `无法确认选择是否保存。${error}` : (running ? '正在保存选择…' : (view.pickNotice || (view.pickSaved ? '选择已保存' : '')));
  text(view.pickStatus, message);
  show(view.pickRetry, showRetry);
  keepFocusWhileBusy(view.pickRetry, retrying);
  if (focus) {
    const pick = view.pickTarget && !view.pickTarget.disabled ? view.pickTarget : slots.find(slot => !slot.pick.disabled)?.pick;
    const target = view.pickNotice && !view.full.preview.hidden ? view.full.preview : pick;
    (target || view.fold).focus({preventScroll: true});
  }
  view.pickStatus.toggleAttribute('data-error', Boolean(error || view.pickNotice));
  renderCropUndo(view);
}

function changePick(view, key, checked) {
  view.pickNotice = '';
  view.pickSaved = false;
  view.picks ||= {
    desired: {crop_pick: Boolean(view.row.crop_pick), full_pick: Boolean(view.row.full_pick)},
    mediaVersion: view.row.media_version, uncertain: new Set(), revision: 0,
  };
  view.picks.desired[key] = checked;
  view.picks.revision++;
  void persistPicks(view, true);
}

function applySelectionChange(view, patch) {
  const updated = {...view.row, ...patch};
  const entry = view.library === library && albumList.find(item => item.album === view.album);
  if (entry) addPickDelta(entry, view.row, updated);
  view.row = updated;
  pickVersion++;
}

async function persistPicks(view, animateCount = false) {
  const picks = view.picks;
  if (!picks) return;
  if (picks.running) {
    renderPicks(view);
    renderCommands(animateCount);
    return;
  }
  picks.running = true;
  picks.error = '';
  renderPicks(view);
  renderCommands(animateCount);
  let saved = false;
  try {
    for (;;) {
      const keys = pickFields.filter(key => picks.uncertain.has(key) || picks.desired[key] !== Boolean(view.row[key]));
      if (!keys.length) {
        view.picks = null;
        view.pickSaved = saved;
        return;
      }
      const revision = picks.revision;
      const patch = Object.fromEntries(keys.map(key => [key, picks.desired[key]]));
      try {
        await writePhoto(view, {...patch, media_version: picks.mediaVersion});
        if (view.picks !== picks) return;
        applySelectionChange(view, patch);
        for (const key of keys) picks.uncertain.delete(key);
        saved = true;
      } catch (error) {
        if (view.picks !== picks) return;
        // A lost response may follow a committed write. Retry the final values on the same source.
        for (const key of keys) picks.uncertain.add(key);
        if (error.status === 400 || error.status === 409) {
          view.picks = null;
          view.pickNotice = `选择无法保存。${error.message}。请重新查看照片后再选择。`;
          if (view.library === library && view.album === album) reloadPhotoPages();
          return;
        }
        if (revision === picks.revision) {
          picks.error = error.message;
          return;
        }
      }
    }
  } finally {
    picks.running = false;
    renderPicks(view);
    renderCommands();
    if ((saved || view.pickNotice) && view.library === library) void loadAlbums();
    if (editor?.view === view) renderEditor();
    pruneViews();
  }
}

function renderNote(view) {
  const draft = session.notes[view.key];
  const value = draft ? draft.value : (view.row.note || '');
  const dirty = Boolean(draft);
  const busy = Boolean(view.noteSaving);
  if (view.note.value !== value) view.note.value = value;
  text(view.noteState, dirty ? '未保存' : (value ? '已保存' : ''));
  view.noteState.toggleAttribute('data-draft', dirty);
  let message = view.noteError || '';
  if (view.noteSaving === 'save') message = '正在保存标注…';
  else if (view.noteSaving === 'discard') message = '正在读取已保存的标注…';
  else if (!message && draft?.pending) message = '上一次保存结果尚未确认，请重试。';
  else if (!message && view.noteSaved) message = '标注已保存。';
  text(view.noteFeedback, message);
  view.noteFeedback.toggleAttribute('data-error', Boolean(view.noteError));
  text(view.noteSave, draft?.pending && view.noteSaving !== 'save' ? '重试保存标注' : '保存标注');
  disable(view.noteSave, !dirty);
  keepFocusWhileBusy(view.noteSave, busy);
  show(view.noteDiscard, dirty);
  keepFocusWhileBusy(view.noteDiscard, busy);
}

function setNoteDraft(view, value) {
  const pending = Boolean(session.notes[view.key]?.pending);
  if (!pending && value === (view.row.note || '')) {
    // The action may disappear as its draft clears.
    if ([view.noteSave, view.noteDiscard].includes(document.activeElement)) view.note.focus({preventScroll: true});
    delete session.notes[view.key];
  } else {
    session.notes[view.key] = {library: view.library, value, pending};
  }
  view.noteError = '';
  view.noteSaved = false;
  scheduleSessionSave();
  renderNote(view);
  renderCommands();
}

async function saveNote(view) {
  const draft = session.notes[view.key];
  if (!draft || view.noteSaving) return;
  const {value} = draft;
  // Until the response arrives, even an edit back to the old value may require a write.
  draft.pending = true;
  storeSession();
  view.noteSaving = 'save';
  view.noteError = '';
  renderNote(view);
  renderCommands();
  try {
    await writePhoto(view, {note: value});
    view.row.note = value;
    const latest = session.notes[view.key];
    latest.pending = false;
    setNoteDraft(view, latest.value);
    view.noteSaved = !session.notes[view.key];
    storeSession();
  } catch (error) {
    view.noteError = `无法确认标注是否保存。${error.message}`;
    if ((error.status === 400 || error.status === 409) && view.library === library && view.album === album) reloadPhotoPages();
  } finally {
    view.noteSaving = false;
    renderNote(view);
    renderCommands();
    pruneViews();
  }
}

async function discardNote(view) {
  const draft = session.notes[view.key];
  if (!draft || view.noteSaving) return;
  if (draft.pending) {
    view.noteSaving = 'discard';
    view.noteError = '';
    renderNote(view);
    renderCommands();
    try {
      const row = await readPhoto(view);
      if (session.notes[view.key] !== draft) return;
      view.row.note = row.note;
      draft.pending = false;
    } catch (error) {
      view.noteError = `无法读取已保存的标注。${error.message}`;
      return;
    } finally {
      view.noteSaving = false;
      renderNote(view);
      renderCommands();
      pruneViews();
    }
  }
  setNoteDraft(view, view.row.note || '');
  storeSession();
}

function refreshVisibility(view, wasFolded) {
  if (view.library !== library || view.album !== album) return;
  const previousPane = wasFolded ? foldedPane : visiblePane;
  if (isFolded(view.row) !== wasFolded && view.card.parentElement === previousPane.cards) view.card.remove();
  reloadPhotoPages();
}

function visibilityRequest(row, visibility, expected) {
  return {visibility, expected_visibility: expected, media_version: row.media_version,
    project_key: overview?.project_key, request_id: crypto.randomUUID()};
}

async function changeVisibility(view, undo) {
  if (view.visibilitySaving) return;
  const row = view.row;
  const wasFolded = isFolded(row);
  const move = undo?.request || view.visibilityMove || visibilityRequest(row, wasFolded ? 'show' : 'hide', row.visibility);
  const undoButton = $('undo-visibility');
  const retainUndoFocus = () => undo && undo === undoVisibility && document.activeElement === undoButton;
  views.set(view.id, view);
  view.visibilitySaving = true;
  renderPhoto(view);
  renderVisibilityUndo();
  renderCommands();
  try {
    await writePhoto(view, move);
    applySelectionChange(view, {visibility: move.visibility});
    view.visibilityMove = null;
    const losingCard = view.card.contains(document.activeElement) && wasFolded !== isFolded(view.row);
    if (undo) {
      const focus = retainUndoFocus() || losingCard;
      announce(`已撤销 ${view.name} 的移动。`, {undo: undoVisibility === undo ? null : undefined});
      if (focus) focusAlbumHeading();
    } else {
      const message = isFolded(view.row) ? `已折叠 ${view.name}。` : `已将 ${view.name} 移到可用图片。`;
      const action = {
        id: view.id, name: view.name,
        request: visibilityRequest(row, move.expected_visibility, move.visibility),
        run: () => changeVisibility(views.get(view.id) || view, action),
      };
      announce(message, {undo: action, focusUndo: losingCard || document.activeElement === undoButton});
    }
    refreshVisibility(view, wasFolded);
  } catch (error) {
    const rejected = error.status === 400 || error.status === 409;
    const focus = rejected && retainUndoFocus();
    if (undo) undo.retry = !rejected;
    else view.visibilityMove = rejected ? null : move;
    const message = undo ? '无法撤销移动。' : '无法确认移动结果。';
    announce(`${message}${error.message}`, {error: true, undo: rejected && undo === undoVisibility ? null : undefined});
    if (focus) focusAlbumHeading();
    if (rejected && view.library === library && view.album === album) reloadPhotoPages();
  } finally {
    view.visibilitySaving = false;
    renderPhoto(view);
    renderVisibilityUndo();
    renderCommands();
    if ((isPicked(row) || isPicked(view.row)) && view.library === library) void loadAlbums();
    pruneViews();
  }
}

function focusAlbumHeading() {
  $(album ? 'available-label' : 'album-title').focus();
}

function sourceVersion(row) {
  return row.media_version || `${row.width}×${row.height}`;
}

function cropDraft(view) {
  const draft = session.crops[view.key];
  return draft && (draft.request || draft.version === sourceVersion(view.row)) ? draft : null;
}

function savedCrop(row) {
  return {manual: Boolean(row.manual_crop), box: row.box || null};
}

function sameCrop(first, second) {
  return first.manual === second.manual && JSON.stringify(first.box) === JSON.stringify(second.box);
}

function matchesCrop(row, crop) {
  return sameCrop(savedCrop(row), crop) && (!('crop_pick' in crop) || Boolean(row.crop_pick) === crop.crop_pick);
}

function requestedCrop(request, after) {
  return {...after, crop_pick: request.crop_pick ?? request.expected_crop.crop_pick};
}

function suggestedCrop(row) {
  const side = Math.max(16, Math.round(Math.min(row.width, row.height) * 0.76));
  return {manual: true, box: [Math.round((row.width - side) / 2), Math.round((row.height - side) / 2), side]};
}

function openEditor(view, mode, opener) {
  if (mode === 'edit' && (!canCrop(view.row) || view.cropSaving)) return;
  if (mode === 'crop' && !view.row.box) return;
  if (dialog.open) return;
  editor = {view, mode, opener};
  if (mode === 'edit') beginCrop();
  else renderEditorMode();
  dialog.inert = false;
  dialog.showModal();
  loadEditorMedia();
}

function beginCrop() {
  const {view} = editor;
  if (view.cropSaving) return;
  const row = view.row;
  editor.mode = 'edit';
  editor.source = {width: row.width, height: row.height, version: sourceVersion(row), token: row.media_version};
  const draft = cropDraft(view);
  editor.saved = draft?.base || savedCrop(row);
  editor.draft = draft || (row.box ? editor.saved : suggestedCrop(row));
  editor.error = '';
  renderEditorMode();
  if (dialog.open) {
    $('close-editor').focus();
    loadEditorMedia();
  }
}

function renderEditorMode() {
  const {view, mode} = editor;
  dialog.dataset.mode = mode;
  const title = mode === 'edit' ? '手动方裁' : (mode === 'crop' ? '方裁预览' : '原图预览');
  const {width, height} = editor.source || view.row;
  text($('editor-title'), title);
  text($('editor-source'), `${view.name} · ${width} × ${height}`);
  editorImage.alt = mode === 'crop' ? `${view.name} 的方裁` : `${view.name} 的原图`;
  const ratio = mode === 'crop' ? 1 : width / height;
  cropFrame.style.setProperty('--image-ratio', ratio);
  show($('edit-from-preview'), mode !== 'edit' && canCrop(view.row));
  show($('editor-controls'), mode === 'edit');
  show(cropOutline, false);
  text($('editor-error'), '');
}

function closeEditor() {
  if (!editor) return;
  const {opener, drag} = editor;
  if (drag) finishCropDrag();
  editor = null;
  dialog.inert = true;
  dialog.close();
  if (opener?.isConnected && opener.getClientRects().length) opener.focus({preventScroll: true});
  else if (album) $('available-label').focus({preventScroll: true});
  storeSession();
  pruneViews();
}

function setEditorMedia(state) {
  const ready = state === 'ready';
  const failed = state === 'failed';
  const retry = $('retry-editor-image');
  const retrying = state === 'loading' && !retry.hidden;
  const focusControl = ready && document.activeElement === retry;
  editor.mediaState = state;
  show(editorImage, ready);
  show($('editor-media-state'), !ready);
  show(retry, failed || retrying);
  retry.setAttribute('aria-disabled', String(retrying));
  text($('editor-media-text'), failed ? '无法加载预览。' : (ready ? '' : '正在加载预览…'));
  renderEditor();
  if (focusControl) (cropOutline.hidden ? $('close-editor') : cropOutline).focus();
}

function loadEditorMedia(retry = false) {
  if (retry && editor.mediaState === 'loading') return;
  if (!retry) show($('retry-editor-image'), false);
  const {view, mode} = editor;
  const original = media(view.row, mode === 'crop' ? 'crop' : 'detail');
  editor.mediaAttempt = retry ? (editor.mediaAttempt || 0) + 1 : 0;
  const url = retryURL(original, editor.mediaAttempt);
  editor.mediaURL = url;
  const current = editorImage.getAttribute('src');
  if (current === url && editorImage.complete && editorImage.naturalWidth) {
    setEditorMedia('ready');
    return;
  }
  setEditorMedia('loading');
  if (current === url && editorImage.complete) setEditorMedia('failed');
  else if (current !== url) editorImage.src = url;
}

function renderEditor() {
  if (!editor || editor.mode !== 'edit') return;
  const {view, draft, source, saved} = editor;
  const changed = !sameCrop(draft, saved);
  const stored = cropDraft(view);
  const request = stored?.request;
  const sourceChanged = source.version !== sourceVersion(view.row) || (stored && stored.version !== source.version);
  const cropChanged = !matchesCrop(view.row, request?.expected_crop || saved) &&
    !(request && matchesCrop(view.row, requestedCrop(request, draft)));
  const saving = Boolean(view.cropSaving);
  const locked = saving || Boolean(request);
  const dragging = Boolean(editor.drag);
  const ready = editor.mediaState === 'ready';
  const valid = ready && !sourceChanged;
  show(cropOutline, Boolean(draft.box && valid));
  show($('crop-ranges'), Boolean(draft.box));
  show($('editor-help'), Boolean(draft.box));
  disable(cropHandle, locked);
  if (draft.box) {
    const [x, y, side] = draft.box;
    const limits = [source.width - side, source.height - side, Math.min(source.width, source.height)];
    for (let index = 0; index < ranges.length; index++) {
      const input = ranges[index];
      const value = String(draft.box[index]);
      if (input.max !== String(limits[index])) input.max = limits[index];
      if (input.value !== value) input.value = value;
      text(rangeValues[index], `${value} px`);
      disable(input, !valid || locked || dragging || Number(input.max) === Number(input.min));
    }
    cropOutline.style.left = `${100 * x / source.width}%`;
    cropOutline.style.top = `${100 * y / source.height}%`;
    cropOutline.style.width = `${100 * side / source.width}%`;
    cropOutline.style.height = `${100 * side / source.height}%`;
  }
  const hasDraft = Boolean(stored);
  const canReset = draft.manual && (Boolean(view.row.auto_box) || (saved.manual && Object.hasOwn(view.row, 'auto_box')));
  show($('reset-box'), canReset);
  disable($('reset-box'), !valid || locked || dragging);
  show($('discard-box'), hasDraft);
  disable($('discard-box'), saving || dragging);
  text($('discard-box'), cropChanged || sourceChanged || request ? '放弃草稿并载入最新方裁' : '放弃草稿');
  show($('start-box'), !draft.box);
  disable($('start-box'), !valid || locked);
  const undo = session.cropUndos[view.key];
  const undoPending = undo?.request && !undo.conflict;
  const save = $('save-box');
  disable(save, !saving && (!valid || cropChanged || !changed || undoPending || Boolean(stored?.conflict || view.picks)));
  keepFocusWhileBusy(save, saving || dragging);
  text(save, saving ? '正在保存…' : (request || editor.error ? '重试保存方裁' : '保存方裁'));
  let status = '';
  if (view.picks) status = view.picks.error ? '请先返回图片卡片，处理未保存的选择。' : '正在保存训练图片选择…';
  else if (undoPending) status = '请先返回图片卡片，重试撤销方裁。';
  else if (request && !saving && !cropChanged && !sourceChanged && !stored.conflict) status = '上一次保存的结果尚未确认，请重试。';
  else if (!draft.box) status = view.row.crop_pick ? '保存后将移除方裁并取消选择。' : '这张图片没有自动方裁。';
  else if (hasDraft) status = draft.manual ? '方裁草稿已保留，保存后用于预览和导出。' : '已预览自动方裁，保存后生效。';
  else if (!saved.box) status = '已建议居中方裁，可以微调后保存。';
  text($('crop-status'), status);
  $('crop-status').toggleAttribute('data-draft', hasDraft);
  let error = stored?.conflict || editor.error || '';
  if (cropChanged) error = '已保存的方裁或选择发生了变化。草稿仍保留，可放弃草稿并载入最新方裁。';
  if (sourceChanged) error = hasDraft ? '原图已更新。请放弃旧草稿并检查新原图。' : '原图已更新。请关闭编辑器，再打开并检查新原图。';
  text($('editor-error'), error);
}

function setCropDraft(draft) {
  const {view, source, saved} = editor;
  const hadDraft = Boolean(cropDraft(view));
  editor.draft = draft;
  editor.error = '';
  if (sameCrop(saved, draft)) delete session.crops[view.key];
  else session.crops[view.key] = {...draft, base: saved, library: view.library, version: source.version};
  scheduleSessionSave();
  renderEditor();
  if (hadDraft !== Boolean(cropDraft(view))) {
    renderPhoto(view);
    renderCommands();
  }
}

const clamp = (value, min, max) => Math.max(min, Math.min(max, Math.round(value)));

function adjustCrop(x, y, side, resize = false, preview = false) {
  const {view, source, draft} = editor;
  if (view.cropSaving || cropDraft(view)?.request || source.version !== sourceVersion(view.row) || editor.mediaState !== 'ready') return;
  const max = resize ? Math.min(source.width - x, source.height - y) : Math.min(source.width, source.height);
  side = clamp(side, 16, max);
  x = clamp(x, 0, source.width - side);
  y = clamp(y, 0, source.height - side);
  const adjusted = {manual: true, box: [x, y, side]};
  if (String(adjusted.box) === String(draft.box)) return;
  const next = String(adjusted.box) === String(editor.saved.box) ? editor.saved : adjusted;
  if (preview) {
    editor.draft = next;
    renderEditor();
  } else {
    setCropDraft(next);
  }
}

function pointInImage({clientX, clientY}, source) {
  const rect = cropFrame.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  return [(clientX - rect.left) * source.width / rect.width, (clientY - rect.top) * source.height / rect.height];
}

function startCropDrag(event) {
  if (!editor?.draft.box || editor.view.cropSaving || cropDraft(editor.view)?.request || editor.drag || event.button !== 0) return;
  const origin = pointInImage(event, editor.source);
  if (!origin) return;
  event.preventDefault();
  const resize = event.target === cropHandle;
  (resize ? cropHandle : cropOutline).focus({preventScroll: true});
  cropOutline.setPointerCapture(event.pointerId);
  editor.drag = {id: event.pointerId, origin, pointer: event, draft: editor.draft, resize, frame: 0};
  cropOutline.dataset.dragging = resize ? 'resize' : 'move';
  renderEditor();
}

function updateCropDrag(drag) {
  const point = pointInImage(drag.pointer, editor.source);
  if (!point) return;
  const [x, y, side] = drag.draft.box;
  const dx = point[0] - drag.origin[0];
  const dy = point[1] - drag.origin[1];
  // Project the pointer onto the square's diagonal so the side changes continuously.
  if (drag.resize) adjustCrop(x, y, side + (dx + dy) / 2, true, true);
  else adjustCrop(x + dx, y + dy, side, false, true);
}

function queueCropDrag() {
  const drag = editor?.drag;
  if (!drag || drag.frame) return;
  drag.frame = requestAnimationFrame(() => {
    drag.frame = 0;
    updateCropDrag(drag);
  });
}

function moveCropDrag(event) {
  const drag = editor?.drag;
  if (!drag || drag.id !== event.pointerId) return;
  drag.pointer = event;
  queueCropDrag();
}

function finishCropDrag(event) {
  const drag = editor?.drag;
  if (!drag || (event && drag.id !== event.pointerId)) return;
  cancelAnimationFrame(drag.frame);
  const dropped = event?.type === 'pointerup';
  if (dropped) {
    drag.pointer = event;
    updateCropDrag(drag);
  } else {
    editor.draft = drag.draft;
  }
  editor.drag = null;
  delete cropOutline.dataset.dragging;
  if (cropOutline.hasPointerCapture(drag.id)) cropOutline.releasePointerCapture(drag.id);
  if (sameCrop(editor.draft, drag.draft)) renderEditor();
  else setCropDraft(editor.draft);
}

function cropKeys(event) {
  const movement = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
  if (!movement || !editor?.draft.box || editor.drag) return;
  event.preventDefault();
  const amount = event.shiftKey ? 10 : 1;
  const [dx, dy] = movement;
  const [x, y, side] = editor.draft.box;
  if (event.target === cropHandle) adjustCrop(x, y, side + (dx + dy) * amount, true);
  else adjustCrop(x + dx * amount, y + dy * amount, side);
}

function renderCropUndo(view) {
  let undo = session.cropUndos[view.key];
  const request = undo?.request;
  const atUndoTarget = request && !undo.conflict && matchesCrop(view.row, requestedCrop(request, undo.before));
  if (undo && !view.cropSaving && (undo.version !== sourceVersion(view.row) || (!sameCrop(undo.after, savedCrop(view.row)) && !atUndoTarget))) {
    delete session.cropUndos[view.key];
    scheduleSessionSave();
    view.undoError = '方裁已发生变化。已保留当前方裁。';
    undo = null;
  }
  const selectionChanged = undo && !atUndoTarget && !matchesCrop(view.row, request?.expected_crop || undo.after);
  const busy = view.cropSaving === 'undo';
  const label = busy ? '正在撤销…' : (request || view.undoError ? '重试撤销方裁' : '撤销方裁');
  show(view.undoCrop, Boolean(undo));
  disable(view.undoCrop, !undo || Boolean(view.picks || view.cropSaving || selectionChanged || cropDraft(view)?.request));
  text(view.undoCrop, label);
  describe(view.undoCrop, `${label} · ${view.name}`);
  const error = view.undoError || undo?.conflict || '';
  const message = selectionChanged ? '方裁的选用状态已更改。恢复原来的选择后可以撤销。' : error;
  text(view.undoFeedback, message);
  view.undoFeedback.toggleAttribute('data-error', Boolean(error));
}

function cropRequest(view, before, after, token) {
  const expected = {crop_pick: Boolean(view.row.crop_pick), ...before};
  const payload = {id: view.row.id, project_key: overview?.project_key, request_id: crypto.randomUUID(),
    expected_crop: expected, box: after.manual ? after.box : null};
  if (token) payload.media_version = token;
  if ('crop_pick' in after) payload.crop_pick = after.crop_pick;
  return payload;
}

async function writeCrop(view, record, before, after, token) {
  if (record.request) {
    // Read the photo from its last known page. A moved or missing row cannot confirm a write.
    const row = await readPhoto(view);
    if (sourceVersion(row) !== record.version || (!matchesCrop(row, record.request.expected_crop) &&
        !matchesCrop(row, requestedCrop(record.request, after)))) {
      throw new Error('方裁或选择已在其他页面更新，请重新打开照片。');
    }
  } else {
    record.request = cropRequest(view, before, after, token);
    storeSession();
  }
  // The receipt distinguishes our committed write from an identical edit made in another tab.
  try {
    await api('choose', null, record.request);
  } catch (error) {
    if (error.status === 400 || error.status === 409) {
      record.conflict = error.message;
      storeSession();
    }
    throw error;
  }
  writeVersion++;
  view.row.box = after.box;
  view.row.manual_crop = after.manual;
  if ('crop_pick' in after) applySelectionChange(view, {crop_pick: after.crop_pick});
}

async function undoSavedCrop(view) {
  const undo = session.cropUndos[view.key];
  if (!undo || view.undoCrop.disabled) return;
  if (view.undoCrop.matches(':focus-visible')) view.edit.focus({preventScroll: true});
  view.cropSaving = 'undo';
  view.undoError = '';
  renderPhoto(view);
  renderCommands();
  try {
    await writeCrop(view, undo, undo.after, undo.before, undo.token);
    delete session.cropUndos[view.key];
    // This tab changed the saved baseline. Keep the user's unsaved geometry intact.
    const draft = cropDraft(view);
    if (draft?.base && sameCrop(draft.base, undo.after)) draft.base = savedCrop(view.row);
    storeSession();
    renderPhoto(view, true);
    announce(`已撤销 ${view.name} 的上一次方裁更改。`);
  } catch (error) {
    view.undoError = `${undo.conflict ? '无法撤销方裁。' : '无法确认撤销结果。'}${error.message}`;
    if (view.library === library && view.album === album) reloadPhotoPages();
  } finally {
    view.cropSaving = false;
    renderPhoto(view);
    renderCommands();
    if ((view.undoError || 'crop_pick' in undo.before) && view.library === library) void loadAlbums();
    pruneViews();
  }
}

async function saveCrop() {
  const save = $('save-box');
  if (!editor || save.disabled || editor.drag || editor.view.cropSaving) return;
  const edit = editor;
  const {view, draft, source} = edit;
  const before = {manual: edit.saved.manual, box: edit.saved.box};
  const after = {manual: draft.manual, box: draft.box};
  // Clearing the only crop also clears its selection. Creating one must not later undo a new selection.
  if (!before.box || !after.box) {
    before.crop_pick = cropDraft(view)?.request?.expected_crop.crop_pick ?? Boolean(view.row.crop_pick);
    after.crop_pick = false;
  }
  view.cropSaving = 'save';
  if (!cropDraft(view)) setCropDraft(draft);
  edit.error = '';
  renderEditor();
  renderPhoto(view);
  renderCommands();
  try {
    await writeCrop(view, cropDraft(view), before, after, source.token);
    session.cropUndos[view.key] = {before, after, version: source.version, token: source.token};
    view.undoError = '';
    delete session.crops[view.key];
    storeSession();
    renderPhoto(view, true);
    announce(draft.manual ? '方裁已保存。' : '已恢复自动方裁。');
  } catch (error) {
    edit.error = `无法确认方裁保存结果。${error.message}`;
    if (editor !== edit) announce(edit.error, {error: true});
    if (view.library === library && view.album === album) reloadPhotoPages();
  } finally {
    view.cropSaving = false;
    renderPhoto(view);
    if (!edit.error && editor === edit) closeEditor();
    const focused = editor === edit && document.activeElement === save;
    renderEditor();
    if (focused && save.disabled) ($('discard-box').hidden ? $('close-editor') : $('discard-box')).focus();
    renderCommands();
    if ((edit.error || 'crop_pick' in after) && view.library === library) void loadAlbums();
    pruneViews();
  }
}

$('theme').value = ui?.theme() || 'auto';
$('theme').addEventListener('change', () => ui?.setTheme($('theme').value));
$('library').addEventListener('change', () => {
  userLibraryVersion++;
  changeLibrary($('library').value);
});
$('album').addEventListener('change', () => changeAlbum($('album').value, true));
$('retry-status').addEventListener('click', () => loadOverview());
$('retry-library').addEventListener('click', () => loadAlbums(true));
$('retry-folder').addEventListener('click', () => {
  if (!folderLoading) void browse(folderTarget || '', {defaultRoot: !folder, user: true});
});
$('up').addEventListener('click', () => browse(folder.parent, {user: true}));
$('scan').addEventListener('click', () => launch('folder'));
$('refresh').addEventListener('click', () => launch('rescan'));
$('export').addEventListener('click', () => launch('export'));
$('undo-visibility').addEventListener('click', () => undoVisibility?.run());
$('dismiss-message').addEventListener('click', () => {
  const focus = $('dismiss-message').matches(':focus-visible');
  announce('');
  if (focus) $(album ? 'available-label' : 'album-title').focus({preventScroll: true});
});
window.addEventListener('pagehide', storeSession);

picker.addEventListener('toggle', () => {
  if (picker.open && !folder && !folderLoading && !folderError) void browse('', {defaultRoot: true});
});
$('view-folded').addEventListener('click', () => {
  excluded.open = true;
  $('excluded-label').focus();
});
excluded.addEventListener('toggle', () => {
  if (excluded.open && !excluded.hidden) {
    if (foldedPane.cards.childElementCount) animateVisible($('excluded-label'), 'region');
    void loadPane(foldedPane, {user: true});
  } else {
    foldedPane.request++;
    foldedPane.loading = foldedPane.queued = false;
    renderPane(foldedPane);
    pruneViews();
  }
});
for (const pane of panes) {
  pane.prev.addEventListener('click', () => loadPane(pane, {page: pane.page - 1, user: true, jump: true}));
  pane.next.addEventListener('click', () => loadPane(pane, {page: pane.page + 1, user: true, jump: true}));
  pane.retry.addEventListener('click', () => {
    if (!pane.loading) void loadPane(pane, {user: true, jump: pane.target !== pane.page});
  });
}

$('close-editor').addEventListener('click', closeEditor);
$('edit-from-preview').addEventListener('click', beginCrop);
$('retry-editor-image').addEventListener('click', () => loadEditorMedia(true));
dialog.addEventListener('cancel', event => {
  event.preventDefault();
  closeEditor();
});
editorImage.addEventListener('load', () => {
  if (editor?.mediaURL && new URL(editor.mediaURL, location.href).href === editorImage.currentSrc) setEditorMedia('ready');
});
editorImage.addEventListener('error', () => {
  if (editor?.mediaURL === editorImage.getAttribute('src')) setEditorMedia('failed');
});
for (const range of ranges) {
  range.addEventListener('input', () => adjustCrop(...ranges.map(input => Number(input.value))));
}
cropOutline.addEventListener('pointerdown', startCropDrag);
cropOutline.addEventListener('pointermove', moveCropDrag);
for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) {
  cropOutline.addEventListener(event, finishCropDrag);
}
dialog.addEventListener('scroll', queueCropDrag, {passive: true});
window.addEventListener('resize', queueCropDrag, {passive: true});
cropOutline.addEventListener('keydown', cropKeys);
$('start-box').addEventListener('click', () => {
  setCropDraft(suggestedCrop(editor.view.row));
  cropOutline.focus({preventScroll: true});
});
$('reset-box').addEventListener('click', () => {
  setCropDraft({manual: false, box: editor.view.row.auto_box});
  const target = $('save-box').disabled ? cropOutline : $('save-box');
  target.focus({preventScroll: true});
});
$('discard-box').addEventListener('click', () => {
  const {view} = editor;
  delete session.crops[view.key];
  storeSession();
  beginCrop();
  renderPhoto(view);
  renderCommands();
  (cropOutline.hidden ? $('close-editor') : cropOutline).focus({preventScroll: true});
});
$('save-box').addEventListener('click', saveCrop);

offerLegacyDraftDownload();
void loadOverview();
