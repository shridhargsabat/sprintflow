import { useEffect, useState } from 'react';

/**
 * D-M10: shared reduced-motion signal. True when the OS prefers reduced
 * motion (live-updates if the user toggles the setting mid-session).
 * Pair with `isAnimationActive={!reduced}` on recharts elements — their
 * mount animations are JS-driven and ignore the CSS media query.
 */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(
    () =>
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (e: MediaQueryListEvent): void => setReduced(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  return reduced;
}

export default useReducedMotion;
