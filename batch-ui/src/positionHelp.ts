import { autoUpdate, computePosition, flip, offset, shift } from '@floating-ui/dom';

export function positionHelp(trigger: HTMLElement, panel: HTMLElement) {
  let current = 0;
  const cleanup = autoUpdate(trigger, panel, () => {
    const revision = ++current;
    computePosition(trigger, panel, {
      strategy: 'fixed', placement: 'bottom-start',
      middleware: [offset(6), flip({ padding: 8 }), shift({ padding: 8 })],
    }).then(({ x, y, placement }) => {
      if (revision !== current) return;
      Object.assign(panel.style, { position: 'fixed', left: `${x}px`, top: `${y}px` });
      panel.dataset.placement = placement;
    });
  });
  return () => {
    current++;
    cleanup();
    panel.style.removeProperty('position');
    panel.style.removeProperty('left');
    panel.style.removeProperty('top');
    delete panel.dataset.placement;
  };
}
