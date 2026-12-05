import { useSyncExternalStore } from 'react';
import { animate } from 'motion/mini';

const motionPreference = matchMedia('(prefers-reduced-motion: reduce)');

function subscribe(listener: () => void) {
  motionPreference.addEventListener('change', listener);
  return () => motionPreference.removeEventListener('change', listener);
}

export function prefersReducedMotion() {
  return motionPreference.matches;
}

export function useReducedMotion() {
  return useSyncExternalStore(subscribe, prefersReducedMotion);
}

function readTiming() {
  const style = getComputedStyle(document.documentElement);
  const milliseconds = (token: string) => {
    const value = style.getPropertyValue(token).trim();
    return (parseFloat(value) || 0) * (value.endsWith('ms') ? 1 : 1000);
  };
  const standard = style.getPropertyValue('--ease-standard').match(/cubic-bezier\(([^)]+)\)/);
  const [x1, y1, x2, y2] = standard?.[1].split(',').map(Number) ?? [];
  const ease = standard ? [x1, y1, x2, y2] as [number, number, number, number] : undefined;
  return { feedbackMs: milliseconds('--duration-feedback'), preview: { duration: milliseconds('--duration-media') / 1000, ease } };
}

let timing: ReturnType<typeof readTiming> | undefined;
export function motionTiming() {
  return timing ??= readTiming();
}

export function revealPreviews(element: HTMLElement) {
  return animate(element, { opacity: [0.78, 1] }, motionTiming().preview);
}
