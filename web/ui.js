'use strict';

window.StudioUI = (() => {
  const root = document.documentElement;
  const prefersDark = matchMedia('(prefers-color-scheme: dark)');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const animations = new Map();
  let motion;

  function store(storage) {
    return storage === 'session' ? sessionStorage : storage ?? localStorage;
  }

  function read(key, storage) {
    try { return store(storage).getItem(key); } catch { return null; }
  }

  function write(key, value, storage) {
    try { store(storage).setItem(key, value); } catch { /* The page works without storage. */ }
  }

  function theme() {
    return root.dataset.theme || 'auto';
  }

  function applyTheme(value) {
    const selected = value === 'light' || value === 'dark' ? value : 'auto';
    root.dataset.theme = selected;
    root.dataset.color = selected === 'auto' ? (prefersDark.matches ? 'dark' : 'light') : selected;
    for (const control of document.querySelectorAll('select[data-theme-setting]')) control.value = selected;
  }

  function setTheme(value) {
    applyTheme(value);
    write('review-theme', theme());
  }

  applyTheme(read('review-theme'));
  document.addEventListener('DOMContentLoaded', () => applyTheme(theme()), { once: true });
  prefersDark.addEventListener('change', () => applyTheme(theme()));
  window.addEventListener('storage', event => {
    if (event.key === 'review-theme' || event.key === null) applyTheme(read('review-theme'));
  });
  window.addEventListener('pageshow', event => { if (event.persisted) applyTheme(read('review-theme')); });

  function setOpen(node, open) {
    node.inert = !open;
    node.classList.toggle('open', open);
  }

  function motionSettings() {
    if (!motion) {
      const style = getComputedStyle(root);
      motion = {
        easing: style.getPropertyValue('--ease-standard').trim(),
        media: parseFloat(style.getPropertyValue('--duration-media')),
        feedback: parseFloat(style.getPropertyValue('--duration-feedback')),
      };
    }
    return motion;
  }

  function animateChange(node, kind = 'value') {
    if (reducedMotion.matches || !node.animate) return null;
    if (animations.has(node)) return animations.get(node);
    const { easing, media, feedback } = motionSettings();
    const from = kind === 'media' ? { opacity: 0 } : { opacity: kind === 'region' ? .82 : .7 };
    if (kind === 'region') from.translate = '0 3px';
    const end = kind === 'region' ? { opacity: 1, translate: 'none' } : { opacity: 1 };
    const animation = node.animate([from, end], { duration: kind === 'media' ? media : feedback, easing });
    animations.set(node, animation);
    const forget = () => { if (animations.get(node) === animation) animations.delete(node); };
    animation.finished.then(forget, forget);
    return animation;
  }

  reducedMotion.addEventListener('change', () => {
    if (reducedMotion.matches) {
      for (const animation of animations.values()) animation.finish();
      animations.clear();
    }
  });

  function setText(node, value, animate = false) {
    if (node.textContent === value) return;
    const hadText = Boolean(node.textContent);
    node.textContent = value;
    if (animate && hadText && value) animateChange(node);
  }

  function preferenceLevel(preference, likeness, aesthetic) {
    const level = preference?.score;
    if (Number.isInteger(level) && level >= 1 && level <= 5) return level;
    if (!likeness) return null;
    if (likeness.state === 'pending') return 3;
    return likeness.score === 1 ? (aesthetic?.score === 0 ? 2 : 1) : (aesthetic?.score === 0 ? 4 : 5);
  }

  return { theme, setTheme, read, write, setOpen, animateChange, setText, preferenceLevel };
})();
