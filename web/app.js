const $ = id => document.getElementById(id);
const node = (tag, text, css) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (css) el.className = css;
  return el;
};
let project, active, items = [], refIndex = 0, cursorDim = 'face', blind = false;
const lastEdits = [];
const autoAdvance = () => $('auto-advance').checked;
const media = (item, slot) => `/media/${encodeURIComponent(item.id)}/${slot}`;
const thumb = item => `/thumb/${encodeURIComponent(item.id)}/output`;
const status = text => { $('save-status').textContent = text; };
const reviewerName = () => $('reviewer').value.trim();
function button(text, action, selected) {
  const b = node('button', text);
  b.type = 'button';
  b.addEventListener('click', action);
  if (selected !== undefined) b.setAttribute('aria-pressed', selected);
  return b;
}
function showImage(item, slot, label) {
  const f = node('figure');
  const url = media(item, slot);
  const b = button(undefined, () => { $('zoom-img').src = url; $('zoom').showModal(); });
  b.setAttribute('aria-label', `放大${label}`);
  const im = node('img'); im.src = url; im.alt = label;
  b.append(im); f.append(b, node('figcaption', label));
  return f;
}
function proof() {
  const target = $('proof'); target.replaceChildren();
  if (!active) return;
  const pair = node('div', undefined, 'proof');
  pair.append(showImage(active, 'output', '生成结果'));
  const refs = active.references;
  if (refs.length) pair.append(showImage(active, refIndex, refs[refIndex].label || '参考图'));
  else pair.append(node('figcaption', '未附参考图'));
  target.append(pair);
  const strip = node('div', undefined, 'ref-strip');
  refs.forEach((r, i) => strip.append(button(r.label || `参考 ${i+1}`, () => { refIndex = i; proof(); }, i === refIndex)));
  target.append(strip);
}
function refreshButtons() {
  const i = items.indexOf(active);
  $('prev').disabled = i <= 0;
  $('next').disabled = i < 0 || i >= items.length - 1;
  $('position').textContent = `${i+1} / ${items.length}`;
}
// ---- writes: optimistic UI, per-key queue, rollback on failure ----
const chains = new Map();
let inflight = 0;
function enqueue(key, task) {
  const start = (chains.get(key) || Promise.resolve()).catch(() => {});
  const run = start.then(task);
  chains.set(key, run.catch(() => {}));
  return run;
}
async function persist(payload) {
  const response = await fetch('/api/rating', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)});
  if (!response.ok) {
    let message = `保存失败（HTTP ${response.status}）`;
    try { message = (await response.json()).error || message; } catch {}
    throw Error(message);
  }
}
function setLocal(item, dim, value) {
  project.ratings[item.id] ??= {};
  if (value === null) delete project.ratings[item.id][dim];
  else project.ratings[item.id][dim] = value;
}
function localOf(item, dim) { return project.ratings[item.id]?.[dim]; }
function paintRow(item, dim) {
  const row = document.getElementById(`dim-${dim}`);
  if (row) {
    const human = localOf(item, dim);
    for (const b of row.querySelectorAll('.stars button')) {
      b.setAttribute('aria-pressed', Boolean(human?.state === 'rated' && human.score === Number(b.dataset.score)));
    }
    const selected = row.querySelector('.selected');
    if (selected) selected.textContent = humanLabel(dim, item);
  }
  const badge = document.getElementById(`count-${item.id}`);
  if (badge) badge.textContent = reviewed(item);
  paintProgress();
}
function paintLikeness(item) {
  const judgment = localOf(item, 'likeness');
  for (const b of $('likeness').querySelectorAll('.likeness-actions button')) {
    b.setAttribute('aria-pressed', b.dataset.decision === 'auto' ? false : (judgment?.score ?? null) === (b.dataset.decision === 'p' ? null : Number(b.dataset.decision)));
  }
  const badge = document.getElementById(`count-${item.id}`);
  if (badge) badge.textContent = reviewed(item);
  paintProgress();
}
function localProgress() {
  const rows = {};
  let judged = 0;
  for (const item of project.items) {
    const row = rows[item.batch] || (rows[item.batch] = {total: 0, judged: 0});
    row.total += 1;
    const decision = localOf(item, 'likeness');
    if (decision && decision.state !== 'pending') {
      row.judged += 1;
      judged += 1;
    }
  }
  rows['__all__'] = {total: project.items.length, judged};
  return rows;
}
function paintBatchOptions() {
  const progress = localProgress();
  for (const option of $('batch').options) {
    if (!option.value) continue;
    if (!option.dataset.base) option.dataset.base = option.textContent.replace(/（[^）]*）$/, '');
    const row = progress[option.value];
    option.textContent = row ? `${option.dataset.base}（已判断 ${row.judged}/${row.total}）` : option.dataset.base;
  }
  const current = $('batch').value;
  const row = progress[current] || progress['__all__'];
  $('batch-progress').textContent = `${current ? '本批' : '全部'}已判断 ${row.judged}/${row.total}`;
}
function paintProgress() {
  const decided = project.items.filter(i => { const j = localOf(i, 'likeness'); return j && j.state !== 'pending'; }).length;
  $('progress').textContent = `已判断 ${decided}/${project.items.length}`;
  paintBatchOptions();
}
function save(item, dim, score, state, note) {
  const previous = localOf(item, dim) ? {...localOf(item, dim)} : null;
  setLocal(item, dim, {score, note, state});
  if (active === item) { if (dim === 'likeness') paintLikeness(item); else paintRow(item, dim); }
  inflight += 1;
  status(`保存中 · ${inflight} 项待写入`);
  const payload = {item: item.id, dimension: dim, score, note, state, reviewer: reviewerName(), recheck: blindMode(item),
    seen_automatic: dim === 'likeness' ? (project.auto[item.id] || {}) : (project.auto[item.id]?.[dim] ?? null)};
  const run = enqueue(`${item.id}|${dim}`, () => persist(payload));
  run.then(() => {
    inflight -= 1;
    status(inflight ? `保存中 · ${inflight} 项待写入` : '已保存');
    lastEdits.push({item, dim});
    if (lastEdits.length > 40) lastEdits.shift();
    if (payload.recheck && dim === 'likeness') {
      item.recheck = false;
      blind = false;
      filter();
    } else if (dim === 'likeness' && $('likeness-filter').value) filter();
  }).catch(error => {
    inflight -= 1;
    setLocal(item, dim, previous);
    if (active === item) { if (dim === 'likeness') paintLikeness(item); else paintRow(item, dim); }
    status(`保存失败 · ${error.message}（可重试）`);
  });
  return run;
}
function humanLabel(dim, item) {
  if (blindMode(item)) return '复核中 · 旧判断已隐藏';
  const human = localOf(item, dim);
  if (human?.state === 'not_applicable') return '人工 · 不适用';
  if (human?.state === 'rated') return `人工 · ${human.score}★ ${project.scale[human.score]}`;
  return '人工 · 待复核';
}
function blindMode(item) {
  return blind && Boolean(item && item.recheck);
}
function dimensionRow(key, label, hint, item) {
  const row = node('div', undefined, 'dimension'); row.id = `dim-${key}`;
  const title = node('h3', label); title.tabIndex = -1;
  const applicable = item.applicability?.[key];
  const note_hint = hint.replace(/。$/, '');
  row.append(title, node('p', note_hint + (applicable === false ? '。本取景通常看不到该区域，建议记为不适用。' : ''), 'hint'));
  if (applicable === false) row.classList.add('not-applicable');
  const auto = project.auto[item.id]?.[key];
  const stars = node('div', undefined, 'stars');
  const hide = blindMode(item);
  const note = node('textarea', undefined, 'notes');
  note.placeholder = hide ? '复核中：旧备注已隐藏，请独立判断' : '证据或改分理由';
  note.maxLength = 4000; note.value = hide ? '' : (localOf(item, key)?.note || '');
  note.setAttribute('aria-label', `${label}备注`);
  for (let s=0;s<=5;s++) {
    const b = button(`${s}★`, () => { cursorDim = key; save(item, key, s, 'rated', note.value); },
      !hide && localOf(item, key)?.state === 'rated' && localOf(item, key).score === s);
    b.dataset.score = s; b.title = project.scale[s]; b.setAttribute('aria-label', `${label} ${s} 星`); stars.append(b);
  }
  const summary = node('div', undefined, 'evidence');
  if (auto) {
    summary.append(node('span', Number.isInteger(auto.score) ? `AI ${auto.score}★${auto.provisional ? ' · 预估' : ''}` : 'AI 有证据 · 暂无建议星级', 'suggested'), document.createTextNode(` · ${auto.method}`));
    const detail = node('details'); detail.append(node('summary', '评分依据'));
    if (auto.target) detail.append(node('p', `目标 · ${auto.target}`));
    if (auto.alternative) detail.append(node('p', `对照 · ${auto.alternative}`));
    if (auto.raw !== undefined) detail.append(node('p', `证据数据 · ${JSON.stringify(auto.raw)}`));
    summary.append(detail);
  } else summary.textContent = applicable === false ? '参考范围不足 · 可记不适用' : 'AI 暂无可比证据';
  row.append(stars, summary, node('div', hide ? '复核中 · 旧判断已隐藏' : humanLabel(key, item), 'selected'));
  const actions = node('div', undefined, 'actions');
  if (Number.isInteger(auto?.score)) actions.append(button('采用 AI 分', () => { cursorDim = key; save(item, key, auto.score, 'rated', note.value); }));
  actions.append(button('不适用', () => { cursorDim = key; save(item, key, null, 'not_applicable', note.value); }),
    button('恢复待审', () => { cursorDim = key; save(item, key, null, 'pending', note.value); }),
    button('保存备注', () => { cursorDim = key; const h = localOf(item, key); save(item, key, h?.score ?? null, h?.state || 'pending', note.value); }));
  row.append(actions, note);
  row.addEventListener('focusin', () => { cursorDim = key; });
  return row;
}
function likenessText(judgment) {
  return judgment?.score === 1 ? '像' : judgment?.score === 0 ? '不像' : '待判断';
}
function renderLikeness(item) {
  const target = $('likeness'); target.replaceChildren();
  if (!item) return;
  const hide = blindMode(item);
  const judgment = hide ? null : localOf(item, 'likeness');
  const row = node('section', undefined, 'likeness-card'); row.id = 'dim-likeness';
  const title = node('h3', '整体看起来像这个角色吗？'); title.tabIndex = -1;
  row.append(title, node('p', hide ? '复核中：原判断与备注已隐藏，请独立重判一次。' : '按你对角色的印象判断，可单独保存。判断后自动跳下一张可用下面的开关控制。', 'hint'));
  const note = node('textarea', undefined, 'notes'); note.placeholder = '理由或审美偏好（可选）';
  note.maxLength = 4000; note.value = hide ? '' : (judgment?.note || ''); note.setAttribute('aria-label', '整体判断备注');
  const controls = node('div', undefined, 'likeness-actions');
  for (const [label, score] of [['像', 1], ['不像', 0], ['待判断', null]]) {
    const pick = button(label, () => decideLikeness(item, score, note.value),
      (judgment?.score ?? null) === score);
    pick.dataset.decision = score === null ? 'p' : String(score);
    controls.append(pick);
  }
  row.append(controls);
  const ai = project.auto[item.id]?.face;
  if (ai) {
    const evidence = node('details', undefined, 'evidence');
    evidence.append(node('summary', '查看 AI 面部参考'),
      node('p', `${Number.isInteger(ai.score) ? ai.score + '★ 预估 · ' : ''}${ai.method}`));
    row.append(evidence);
  }
  row.append(note, button('保存整体备注', () => decideLikeness(item, judgment?.score ?? null, note.value)));
  target.append(row);
}
function decideLikeness(item, score, note) {
  const run = save(item, 'likeness', score, score === null ? 'pending' : 'rated', note);
  run.then(() => { if (score !== null && autoAdvance()) advanceToUnreviewed(); });
}
function reviewed(item) {
  const ratings = localOf(item, 'likeness'), map = project.ratings[item.id] || {};
  const n = Object.keys(project.dimensions).filter(key => map[key] && map[key].state !== 'pending').length;
  return `${likenessText(ratings)} · ${n}/${Object.keys(project.dimensions).length} 项`;
}
function selectItem(item, keepBlind = false) {
  active = item; refIndex = 0;
  if (!keepBlind) blind = false;
  $('recheck').hidden = !(item && item.recheck);
  $('recheck').setAttribute('aria-pressed', blind && item && item.recheck ? 'true' : 'false');
  document.querySelector('.review').classList.toggle('blind', Boolean(blind && item && item.recheck));
  refreshButtons();
  $('shot').textContent = item ? `${item.role} · ${item.title}` : '当前筛选没有样片';
  $('prompt').textContent = item?.prompt || '—';
  renderLikeness(item);
  $('ratings').replaceChildren();
  if (item) {
    for (const [key, [label, hint]] of Object.entries(project.dimensions)) $('ratings').append(dimensionRow(key,label,hint,item));
    cursorDim = Object.keys(project.dimensions).find(k => (localOf(item, k)?.state ?? 'pending') === 'pending') || 'face';
  }
  proof();
  document.querySelectorAll('.item').forEach(b => b.setAttribute('aria-current', b.dataset.item === item?.id));
  paintProgress();
}
function nextUnreviewed(after = active) {
  const start = Math.max(0, items.indexOf(after));
  for (let step = 1; step <= items.length; step++) {
    const candidate = items[(start + step) % items.length];
    const j = localOf(candidate, 'likeness');
    if (!j || j.state === 'pending') return candidate;
  }
  return null;
}
function advanceToUnreviewed() {
  const next = nextUnreviewed();
  if (next) selectItem(next);
  else status('当前筛选里没有待判断的样片');
}
function move(step) {
  const i = items.indexOf(active) + step;
  if (i >= 0 && i < items.length) selectItem(items[i]);
}
function filter() {
  const q = $('search').value.toLowerCase().trim();
  items = project.items.filter(i => (!$('batch').value || i.batch === $('batch').value) &&
    (!$('role').value || i.role === $('role').value) &&
    (!$('likeness-filter').value || likenessText(localOf(i, 'likeness')) === $('likeness-filter').value) &&
    `${i.title} ${i.id} ${i.prompt}`.toLowerCase().includes(q));
  $('items').replaceChildren();
  for (const item of items) {
    const b = button(undefined, () => selectItem(item)); b.className = 'item'; b.dataset.item = item.id;
    const im = node('img'); im.loading = 'lazy'; im.decoding = 'async'; im.src = thumb(item); im.alt = '';
    const text = node('span', item.title); const mark = node('small', reviewed(item)); mark.id = `count-${item.id}`;
    text.append(mark);
    if (item.recheck) text.append(node('small', '需复核', 'recheck'));
    b.append(im, text); $('items').append(b);
  }
  $('count').textContent = `${items.length} 张`;
  selectItem(items.includes(active) ? active : items[0]);
}
function noteOf(dim) {
  const row = document.getElementById(`dim-${dim}`);
  return row?.querySelector('textarea')?.value || '';
}
function pendingState(dim, item) {
  return localOf(item, dim)?.state ?? 'pending';
}
function adoptAll(scope = active) {
  if (!scope) return;
  let count = 0;
  for (const key of Object.keys(project.dimensions)) {
    if (!itemApplicable(scope, key) || pendingState(key, scope) !== 'pending') continue;
    const auto = project.auto[scope.id]?.[key];
    if (!Number.isInteger(auto?.score)) continue;
    save(scope, key, auto.score, 'rated', noteOf(key));
    count += 1;
  }
  status(count ? `已提交 ${count} 个 AI 分` : '没有可补齐的 AI 分');
}
function markInapplicable(scope = active) {
  if (!scope) return;
  let count = 0;
  for (const key of Object.keys(project.dimensions)) {
    if (itemApplicable(scope, key) || pendingState(key, scope) !== 'pending') continue;
    save(scope, key, null, 'not_applicable', noteOf(key));
    count += 1;
  }
  status(count ? `已标记 ${count} 个不适用` : '没有需要标记的不适用维度');
}
function toggleBlind() {
  if (!active || !active.recheck) { status('当前样片不在复核抽样里'); return; }
  blind = !blind;
  selectItem(active, true);
  status(blind ? '复核模式：旧判断已隐藏，请独立重判' : '已退出复核模式');
}
function undo() {
  const last = lastEdits.pop();
  if (!last) { status('没有可撤销的操作'); return; }
  const body = {item: last.item.id, dimension: last.dim, reviewer: reviewerName(),
    seen_automatic: last.dim === 'likeness' ? (project.auto[last.item.id] || {}) : (project.auto[last.item.id]?.[last.dim] ?? null)};
  fetch('/api/undo', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
    .then(async r => {
      const data = await r.json();
      if (!r.ok) throw Error(data.error || `HTTP ${r.status}`);
      setLocal(last.item, last.dim, data.state === 'pending' && data.score === null && !data.note ? null : {score: data.score, note: data.note, state: data.state});
      if (active === last.item) { if (last.dim === 'likeness') paintLikeness(last.item); else paintRow(last.item, last.dim); }
      status('已撤销上一步');
    })
    .catch(e => { lastEdits.push(last); status(`撤销失败 · ${e.message}`); });
}
function keydown(event) {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName);
  if (event.key === 'Escape' && typing) { event.target.blur(); return; }
  if (typing) return;
  if (event.metaKey || event.altKey) return;
  if (event.ctrlKey) {
    if (event.key === 'ArrowRight') { event.preventDefault(); advanceToUnreviewed(); }
    else if (event.key === 'ArrowLeft') { event.preventDefault(); move(-1); }
    return;
  }
  if (!active) return;
  const key = event.key;
  if (key >= '0' && key <= '5' && key.length === 1) {
    event.preventDefault();
    if (cursorDim === 'likeness') {
      if (key === '1' || key === '0') {
        decideLikeness(active, Number(key), $('dim-likeness').querySelector('textarea')?.value || '');
      }
      return;
    }
    const row = document.getElementById(`dim-${cursorDim}`);
    const note = row?.querySelector('textarea');
    save(active, cursorDim, Number(key), 'rated', note?.value || '');
    const dims = Object.keys(project.dimensions);
    const next = dims.find((k, i) => i > dims.indexOf(cursorDim) && itemApplicable(active, k)) || null;
    cursorDim = next || 'likeness';
    return;
  }
  if (key === 'R') { event.preventDefault(); return toggleBlind(); }
  if (key === 'y' || key === 'Y') { event.preventDefault(); return decideLikeness(active, 1, $('dim-likeness').querySelector('textarea')?.value || ''); }
  if (key === 'n' || key === 'N') { event.preventDefault(); return decideLikeness(active, 0, $('dim-likeness').querySelector('textarea')?.value || ''); }
  if (key === ' ') {
    event.preventDefault();
    if (cursorDim === 'likeness') return;
    const row = document.getElementById(`dim-${cursorDim}`);
    save(active, cursorDim, null, 'not_applicable', row?.querySelector('textarea')?.value || '');
    return;
  }
  if (key === 'u' || key === 'U') { event.preventDefault(); return undo(); }
  if (key === 'A') { event.preventDefault(); return adoptAll(); }
  if (key === 'N') { event.preventDefault(); return markInapplicable(); }
  if (key === 'ArrowRight' || key === 'ArrowDown') { event.preventDefault(); move(1); return; }
  if (key === 'ArrowLeft' || key === 'ArrowUp') { event.preventDefault(); move(-1); }
}
function itemApplicable(item, key) { return item.applicability?.[key] !== false; }
async function init() {
  const response = await fetch('/api/project');
  if (!response.ok) throw Error('项目数据读取失败');
  project = await response.json();
  $('title').textContent = project.title;
  if (project.coverage) {
    const dims = project.coverage.dimensions || {};
    const scored = Object.values(dims).reduce((sum, row) => sum + row.scored, 0);
    $('coverage').textContent = `AI 证据 ${project.coverage.items}/${project.coverage.total} 张 · 有建议星级 ${scored} 项`;
    $('coverage').title = Object.entries(dims).map(([key, row]) => `${project.dimensions[key]?.[0] || key}: ${row.items} 条（可评分 ${row.scored}）`).join('\n');
  }
  project.scale.forEach(s => $('scale').append(node('li', s)));
  for (const key of ['batch','role']) {
    $(''+key).append(new Option('全部',''));
    for (const value of new Set(project.items.map(i => i[key]))) $(key).append(new Option(value, value));
    $(key).addEventListener('change', filter);
  }
  $('likeness-filter').addEventListener('change', filter);
  $('search').addEventListener('input', filter);
  $('prev').addEventListener('click', () => move(-1));
  $('next').addEventListener('click', () => move(1));
  $('undo').addEventListener('click', undo);
  $('adopt-all').addEventListener('click', () => adoptAll());
  $('na-all').addEventListener('click', () => markInapplicable());
  $('recheck').addEventListener('click', toggleBlind);
  $('next-unreviewed').addEventListener('click', advanceToUnreviewed);
  $('auto-advance').checked = localStorage.getItem('review-auto-advance') !== 'off';
  $('auto-advance').addEventListener('change', e => localStorage.setItem('review-auto-advance', e.target.checked ? 'on' : 'off'));
  $('reviewer').value = localStorage.getItem('review-reviewer') || '';
  $('reviewer').addEventListener('change', e => localStorage.setItem('review-reviewer', e.target.value.trim()));
  document.addEventListener('keydown', keydown);
  filter();
  paintProgress();
}
init().catch(e => status(e.message));
