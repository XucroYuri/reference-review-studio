import { m, useReducedMotion } from 'motion/react';

// Magic UI's masked border and offset path, adapted to one pass on drag pickup.
export function BorderBeam() {
  const reduced = useReducedMotion();
  if (reduced) return <span className="drag-outline" aria-hidden="true" />;
  const duration = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--duration-surface')) / 1000;
  return (
    <span className="border-beam" aria-hidden="true">
      <m.span className="border-beam-light" initial={{ offsetDistance: '0%', opacity: 1 }}
        animate={{ offsetDistance: '100%', opacity: [1, 1, 0] }}
        transition={{ duration: duration * 3, ease: 'linear', repeat: 0 }} />
    </span>
  );
}
