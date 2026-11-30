import { useCallback, useEffect, useState } from 'react';

/** localStorage key for the explicit theme choice. Must match index.html pre-paint. */
export const DARK_MODE_STORAGE_KEY = 'sprintflow:dark-mode';

function resolveInitialDarkMode(): boolean {
  try {
    const stored = window.localStorage.getItem(DARK_MODE_STORAGE_KEY);
    if (stored === 'dark') return true;
    if (stored === 'light') return false;
  } catch {
    /* private mode / no storage — fall through to OS */
  }
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

/**
 * MWG-M20/H5: dark mode honors the OS, persists the explicit toggle, and
 * syncs <html> (.dark class + color-scheme) so UA chrome, scrollbars, and
 * form controls follow the theme without a first-paint flash.
 */
export function useDarkMode(): { darkMode: boolean; toggleDarkMode: () => void } {
  const [darkMode, setDarkMode] = useState<boolean>(resolveInitialDarkMode);

  // Follow OS changes while the user has no explicit stored choice; an
  // explicit toggle wins permanently (persisted below).
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (e: MediaQueryListEvent): void => {
      let stored: string | null = null;
      try {
        stored = window.localStorage.getItem(DARK_MODE_STORAGE_KEY);
      } catch {
        /* unreadable storage — treat as no explicit choice */
      }
      if (stored === null) setDarkMode(e.matches);
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  // Sync the root with state (pre-paint script sets the initial values).
  useEffect(() => {
    document.documentElement.classList.toggle('dark', darkMode);
    document.documentElement.style.colorScheme = darkMode ? 'dark' : 'light';
  }, [darkMode]);

  const toggleDarkMode = useCallback(() => {
    setDarkMode(prev => {
      const next = !prev;
      try {
        window.localStorage.setItem(DARK_MODE_STORAGE_KEY, next ? 'dark' : 'light');
      } catch {
        /* private mode — state still updates for this session */
      }
      return next;
    });
  }, []);

  return { darkMode, toggleDarkMode };
}
