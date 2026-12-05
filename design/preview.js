'use strict';

const form = document.querySelector('#controls');
const example = document.querySelector('#example');
const theme = document.querySelector('#theme');
const viewport = document.querySelector('#viewport');
const viewer = document.querySelector('#viewer');
const stateStatus = document.querySelector('#state-status');

function visible(element) {
  return element && !element.closest('[hidden], [inert]') && !element.disabled && element.getClientRects().length;
}

function waitFor(doc, find) {
  return new Promise((resolve, reject) => {
    function ready() {
      const result = find();
      if (result) {
        observer.disconnect();
        clearTimeout(timer);
        resolve(result);
      }
    }
    const observer = new MutationObserver(ready);
    const timer = setTimeout(() => {
      observer.disconnect();
      reject(new Error('未能进入这个组件状态。请重播或直接操作预览。'));
    }, 9000);
    observer.observe(doc, { attributes: true, subtree: true, childList: true, characterData: true });
    ready();
  });
}

const shown = (doc, css) => waitFor(doc, () => [...doc.querySelectorAll(css)].find(visible));
async function click(doc, css) {
  const element = await shown(doc, css);
  element.click();
  return element;
}

async function preference(doc) {
  await shown(doc, '#stage[aria-busy="false"] #slot-main .loaded');
  const item = doc.querySelector('#shot-title').textContent;
  await click(doc, '.verdict[data-preference="2"]');
  await waitFor(doc, () => doc.querySelector('#shot-title').textContent !== item);
  await shown(doc, '#toast-reason');
}

const stories = {
  async review(doc) { await shown(doc, '#zoom-output'); },
  preference,
  async reason(doc) {
    await preference(doc);
    await click(doc, '#toast-reason');
  },
  async dimensions(doc) { await click(doc, '#open-inspector'); },
  async details(doc) { await click(doc, '#open-info'); },
  async queue(doc) { await click(doc, '#open-queue'); },
  async settings(doc) { await click(doc, '#open-filters'); },
  async empty(doc) {
    await click(doc, '#open-filters');
    const search = await shown(doc, '#search');
    search.value = '不存在的样片';
    search.dispatchEvent(new Event('input', { bubbles: true }));
    await click(doc, '#close-filters');
    await shown(doc, '#empty');
  },
  async album(doc) { await shown(doc, '#photos .album-photo'); },
  async picks(doc) {
    await click(doc, '#photos .album-photo:first-child input[type="checkbox"]:first-of-type');
    const cards = doc.querySelectorAll('#photos .album-photo:first-child input[type="checkbox"]');
    if (cards.length !== 2) throw new Error('未能加载两个预览选项。');
    cards[1].click();
    await waitFor(doc, () => [...cards].every(card => card.checked) && visible(doc.querySelector('#export')));
  },
  async folded(doc) {
    await click(doc, '#photos [data-photo-visibility]');
    await shown(doc, '#undo-visibility');
  },
  async crop(doc) {
    await click(doc, '#photos [data-edit-crop]');
    await shown(doc, '#editor[open] #crop-handle');
  },
};
const albumStories = new Set(['album', 'picks', 'folded', 'crop']);

let playback = 0;
async function play() {
  const run = ++playback;
  const selected = example.value;
  stateStatus.textContent = '正在准备预览…';
  viewer.src = 'about:blank';
  try {
    const response = await fetch('/design/reset', { method: 'POST' });
    if (!response.ok) throw new Error('演示数据未能重置。');
    if (run !== playback) return;
    StudioUI.write('review-auto-advance', 'on');
    await new Promise(resolve => {
      const path = albumStories.has(selected) ? '/albums' : '/';
      function loaded() {
        if (run !== playback || viewer.contentWindow.location.pathname === path) {
          viewer.removeEventListener('load', loaded);
          resolve();
        }
      }
      viewer.addEventListener('load', loaded);
      viewer.src = path === '/' ? '/?item=design%3A01' : path;
    });
    if (run !== playback) return;
    await stories[selected](viewer.contentDocument);
    if (run === playback) stateStatus.textContent = '合成数据 · 可直接操作';
  } catch (error) {
    if (run === playback) stateStatus.textContent = error.message;
  }
}

function applyAppearance() {
  StudioUI.setTheme(theme.value);
  viewer.contentWindow?.StudioUI?.setTheme(theme.value);
  const albumTheme = viewer.contentDocument?.querySelector('#theme');
  if (albumTheme) albumTheme.value = theme.value;
}

function applyViewport() {
  viewer.dataset.width = viewport.value;
}

form.addEventListener('submit', event => { event.preventDefault(); play(); });
example.addEventListener('change', play);
theme.addEventListener('change', applyAppearance);
viewport.addEventListener('change', applyViewport);
const params = new URLSearchParams(location.search);
if (Object.hasOwn(stories, params.get('story'))) example.value = params.get('story');
if (params.get('viewport') === 'phone') viewport.value = 'phone';
theme.value = ['light', 'dark'].includes(params.get('theme')) ? params.get('theme') : StudioUI.theme();
if (params.get('embed') === '1') {
  document.body.dataset.embed = 'true';
  window.addEventListener('message', event => {
    if (event.source !== window.parent || !['http://127.0.0.1:6006', 'http://localhost:6006'].includes(event.origin)) return;
    const appearance = event.data;
    if (!['light', 'dark'].includes(appearance?.theme) || !['desktop', 'phone'].includes(appearance.viewport)) return;
    theme.value = appearance.theme;
    viewport.value = appearance.viewport;
    applyAppearance();
    applyViewport();
  });
}
applyAppearance();
applyViewport();
play();
