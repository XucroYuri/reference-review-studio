'use strict';

window.StudioUI = (() => {
  const root = document.documentElement;
  const prefersDark = matchMedia('(prefers-color-scheme: dark)');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const changes = new WeakMap();

  function read(key, storage = localStorage) {
    try { return storage.getItem(key); } catch { return null; }
  }

  function write(key, value, storage = localStorage) {
    try { storage.setItem(key, value); } catch { /* The page works without storage. */ }
  }

  function theme() {
    return root.dataset.theme || 'auto';
  }

  function applyColor() {
    root.dataset.color = theme() === 'auto' ? (prefersDark.matches ? 'dark' : 'light') : theme();
  }

  function setTheme(value) {
    root.dataset.theme = value === 'light' || value === 'dark' ? value : 'auto';
    applyColor();
    write('review-theme', theme());
  }

  setTheme(read('review-theme'));
  prefersDark.addEventListener('change', applyColor);

  function setOpen(node, open) {
    node.inert = !open;
    node.classList.toggle('open', open);
  }

  function animateChange(node, kind = 'value') {
    changes.get(node)?.cancel();
    if (reducedMotion.matches || !node.animate) return null;
    const style = getComputedStyle(root);
    const media = kind === 'media';
    const duration = parseFloat(style.getPropertyValue(media ? '--duration-media' : '--duration-feedback'));
    const keyframes = media ? [{ opacity: 0 }, { opacity: 1 }] : [
      { opacity: kind === 'region' ? .7 : .78, translate: kind === 'region' ? '0 4px' : '0 1px' },
      { opacity: 1, translate: 'none' },
    ];
    const animation = node.animate(keyframes, { duration, easing: style.getPropertyValue('--ease-standard').trim() });
    changes.set(node, animation);
    return animation;
  }

  return { theme, setTheme, read, write, setOpen, animateChange };
})();
