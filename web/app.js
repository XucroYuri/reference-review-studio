const $ = id => document.getElementById(id);
const node = (tag, text, css) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (css) el.className = css;
  return el;
};
let project, active, items = [], refIndex = 0, saving = false;
const media = (item, slot) => `/media/${encodeURIComponent(item.id)}/${slot}`;
const status = text => { $('save-status').textContent = text; };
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
async function save(item, dim, score, state, note) {
  if (saving) return;
  saving = true;
  status('保存中');
  try {
    const response = await fetch('/api/rating', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({item:item.id, dimension:dim, score, note, state,
        seen_automatic:dim === 'likeness' ? (project.auto[item.id] || {}) : (project.auto[item.id]?.[dim] ?? null)})});
    if (!response.ok) throw Error((await response.json()).error);
    project.ratings[item.id] ??= {};
    project.ratings[item.id][dim] = {score, note, state};
    status('已保存');
    if (dim === 'likeness' && $('likeness-filter').value) {
      filter();
    } else if (active === item) {
      if (dim === 'likeness') renderLikeness(item);
      else {
        const old = document.getElementById(`dim-${dim}`);
        old.replaceWith(dimensionRow(dim, ...project.dimensions[dim], item));
      }
      document.getElementById(`dim-${dim}`).querySelector('h3').focus();
    }
    const badge = document.getElementById(`count-${item.id}`);
    if (badge) badge.textContent = reviewed(item);
  } catch (error) {
    status(`保存失败 · ${error.message}`);
  } finally {
    saving = false;
  }
}
function dimensionRow(key, label, hint, item) {
  const row = node('div', undefined, 'dimension'); row.id = `dim-${key}`;
  const title = node('h3', label); title.tabIndex = -1;
  row.append(title, node('p', hint, 'hint'));
  const auto = project.auto[item.id]?.[key];
  const human = project.ratings[item.id]?.[key];
  const applicable = item.applicability?.[key];
  const stars = node('div', undefined, 'stars');
  const note = node('textarea', undefined, 'notes');
  note.placeholder = '证据或改分理由'; note.maxLength = 4000; note.value = human?.note || '';
  note.setAttribute('aria-label', `${label}备注`);
  for (let s=0;s<=5;s++) {
    const b = button(`${s}★`, () => save(item, key, s, 'rated', note.value), human?.score === s);
    b.title = project.scale[s]; b.setAttribute('aria-label', `${label} ${s} 星`); stars.append(b);
  }
  const summary = node('div', undefined, 'evidence');
  if (auto) {
    summary.append(node('span', Number.isInteger(auto.score) ? `AI ${auto.score}★${auto.provisional ? ' · 预估' : ''}` : 'AI 有证据 · 暂无建议星级', 'suggested'), document.createTextNode(` · ${auto.method}`));
    const detail = node('details'); detail.append(node('summary', '评分依据'));
    if (auto.target) detail.append(node('p', `目标 · ${auto.target}`));
    if (auto.alternative) detail.append(node('p', `对照 · ${auto.alternative}`));
    if (auto.raw !== undefined) detail.append(node('p', `原始余弦 · ${JSON.stringify(auto.raw)}`));
    summary.append(detail);
  } else summary.textContent = applicable === false ? '参考范围不足 · 可记不适用' : 'AI 暂无可比证据';
  const humanLabel = human?.state === 'not_applicable' ? '人工 · 不适用' : human?.state === 'rated' ? `人工 · ${human.score}★ ${project.scale[human.score]}` : '人工 · 待复核';
  row.append(stars, summary, node('div', humanLabel, 'selected'));
  const actions = node('div', undefined, 'actions');
  if (Number.isInteger(auto?.score)) actions.append(button('采用 AI 分', () => save(item, key, auto.score, 'rated', note.value)));
  actions.append(button('不适用', () => save(item, key, null, 'not_applicable', note.value)),
    button('恢复待审', () => save(item, key, null, 'pending', note.value)),
    button('保存备注', () => save(item, key, human?.score ?? null, human?.state || 'pending', note.value)));
  row.append(actions, note);
  return row;
}
function likenessText(judgment) {
  return judgment?.score === 1 ? '像' : judgment?.score === 0 ? '不像' : '待判断';
}
function renderLikeness(item) {
  const target = $('likeness'); target.replaceChildren();
  if (!item) return;
  const judgment = project.ratings[item.id]?.likeness;
  const row = node('section', undefined, 'likeness-card'); row.id = 'dim-likeness';
  const title = node('h3', '整体看起来像这个角色吗？'); title.tabIndex = -1;
  row.append(title, node('p', '按你对角色的印象判断，可单独保存。', 'hint'));
  const note = node('textarea', undefined, 'notes'); note.placeholder = '理由或审美偏好（可选）';
  note.maxLength = 4000; note.value = judgment?.note || ''; note.setAttribute('aria-label', '整体判断备注');
  const controls = node('div', undefined, 'likeness-actions');
  for (const [label, score] of [['像', 1], ['不像', 0], ['待判断', null]]) {
    const pick = button(label, () => save(item, 'likeness', score, score === null ? 'pending' : 'rated', note.value),
      (judgment?.score ?? null) === score);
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
  row.append(note, button('保存整体备注', () => save(item, 'likeness', judgment?.score ?? null, judgment?.state || 'pending', note.value)));
  target.append(row);
}
function reviewed(item) {
  const ratings = project.ratings[item.id] || {};
  const n = Object.keys(project.dimensions).filter(key => ratings[key] && ratings[key].state !== 'pending').length;
  return `${likenessText(ratings.likeness)} · ${n}/${Object.keys(project.dimensions).length} 项`;
}
function selectItem(item) {
  active = item; refIndex = 0;
  refreshButtons();
  $('shot').textContent = item ? `${item.role} · ${item.title}` : '当前筛选没有样片';
  $('prompt').textContent = item?.prompt || '—';
  renderLikeness(item);
  $('ratings').replaceChildren();
  for (const [key, [label, hint]] of Object.entries(project.dimensions)) if (item) $('ratings').append(dimensionRow(key,label,hint,item));
  proof();
  document.querySelectorAll('.item').forEach(b => b.setAttribute('aria-current', b.dataset.item === item?.id));
}
function filter() {
  const q = $('search').value.toLowerCase().trim();
  items = project.items.filter(i => (!$('batch').value || i.batch === $('batch').value) &&
    (!$('role').value || i.role === $('role').value) &&
    (!$('likeness-filter').value || likenessText(project.ratings[i.id]?.likeness) === $('likeness-filter').value) &&
    `${i.title} ${i.id} ${i.prompt}`.toLowerCase().includes(q));
  $('items').replaceChildren();
  for (const item of items) {
    const b = button(undefined, () => selectItem(item)); b.className = 'item'; b.dataset.item = item.id;
    const im = node('img'); im.loading = 'lazy'; im.src = media(item, 'output'); im.alt = '';
    const text = node('span', item.title); const mark = node('small', reviewed(item)); mark.id = `count-${item.id}`;
    text.append(mark); b.append(im, text); $('items').append(b);
  }
  $('count').textContent = `${items.length} 张`;
  selectItem(items.includes(active) ? active : items[0]);
}
async function init() {
  const response = await fetch('/api/project');
  if (!response.ok) throw Error('项目数据读取失败');
  project = await response.json();
  $('title').textContent = project.title;
  project.scale.forEach(s => $('scale').append(node('li', s)));
  for (const key of ['batch','role']) {
    $(''+key).append(new Option('全部',''));
    for (const value of new Set(project.items.map(i => i[key]))) $(key).append(new Option(value, value));
    $(key).addEventListener('change', filter);
  }
  $('likeness-filter').addEventListener('change', filter);
  $('search').addEventListener('input', filter);
  $('prev').addEventListener('click', () => selectItem(items[items.indexOf(active)-1]));
  $('next').addEventListener('click', () => selectItem(items[items.indexOf(active)+1]));
  filter();
}
init().catch(e => status(e.message));
