import { useCallback, useEffect, useRef, useState } from 'react';
import { Bell, X } from 'lucide-react';
import { GLASS_MENU, GLASS_PILL } from '../constants';
import { TOKEN_KEY } from '../api';
import { useEscapeKey } from '../hooks/useEscapeKey';

export interface NotificationItem {
  id: number | string;
  task_id: string;
  kind: string;
  text: string;
  created_at: string;
  task_title?: string | null;
  actor?: string | null;
}

interface NotificationsBellProps {
  onOpenTask?: (taskId: string) => void;
}

const LAST_SEEN_KEY = 'sf_notif_last_seen';
const POLL_MS = 60000;
const API_BASE: string = import.meta.env.VITE_API_URL || '/api';

function parseCreatedAt(raw: string): number {
  const s = (raw || '').trim();
  if (!s) return 0;
  // SQLite UTC 'YYYY-MM-DD HH:MM:SS' -> ISO; ISO values pass through.
  const iso = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(s) ? `${s.replace(' ', 'T')}Z` : s;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? 0 : t;
}

function relativeTime(createdAt: string): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - parseCreatedAt(createdAt)) / 1000));
  if (diffSec < 60) return 'just now';
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function kindDot(kind: string): string {
  if (kind === 'assigned') return 'bg-sky-500';
  if (kind === 'status') return 'bg-emerald-500';
  if (kind === 'commented') return 'bg-amber-500';
  return 'bg-slate-400';
}

async function fetchNotifications(): Promise<NotificationItem[]> {
  let token: string | null = null;
  try {
    token = localStorage.getItem(TOKEN_KEY);
  } catch {
    token = null;
  }
  const res = await fetch(`${API_BASE}/notifications`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {}
  });
  if (!res.ok) throw new Error(`Notifications fetch failed (${res.status})`);
  return (await res.json()) as NotificationItem[];
}

export function NotificationsBell({ onOpenTask }: NotificationsBellProps) {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [open, setOpen] = useState<boolean>(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const closeMenu = (returnFocus: boolean): void => {
    setOpen(false);
    if (returnFocus) triggerRef.current?.focus();
  };
  const [lastSeen, setLastSeen] = useState<string>(() => {
    try {
      return localStorage.getItem(LAST_SEEN_KEY) || '';
    } catch {
      return '';
    }
  });

  const load = useCallback(async (): Promise<void> => {
    try {
      setItems(await fetchNotifications());
    } catch {
      // Fail-soft: keep the last good list, never break the header.
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const id = setInterval(() => {
      void load();
    }, POLL_MS);
    const onFocus = (): void => {
      void load();
    };
    window.addEventListener('focus', onFocus);
    return () => {
      clearInterval(id);
      window.removeEventListener('focus', onFocus);
    };
  }, [load]);

  useEscapeKey(() => closeMenu(true), open);

  const seenTs = lastSeen ? Date.parse(lastSeen) : 0;
  const unread = items.filter(i => parseCreatedAt(i.created_at) > seenTs).length;

  const handleBellClick = (): void => {
    // Clicking the bell marks everything seen (client-side read-state).
    const now = new Date().toISOString();
    setLastSeen(now);
    try {
      localStorage.setItem(LAST_SEEN_KEY, now);
    } catch {
      // Private-mode storage: badge simply recomputes next load.
    }
    setOpen(o => !o);
    void load();
  };

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={handleBellClick}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="notifications-menu"
        aria-label={unread > 0 ? `Notifications, ${unread} unread` : 'Notifications'}
        className={`relative inline-flex items-center justify-center w-9 h-9 max-lg:w-11 max-lg:h-11 rounded-full ${GLASS_PILL}`}
      >
        <Bell className="w-4 h-4" />
        {unread > 0 && (
          <span className="absolute -top-1 -right-1 min-w-5 h-5 px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center shadow">
            {unread > 9 ? '9+' : unread}
          </span>
        )}
      </button>
      {open && (
        <>
          <button
            type="button"
            aria-label="Close notifications"
            className="fixed inset-0 z-30 cursor-default bg-transparent border-0 p-0"
            onClick={() => setOpen(false)}
          />
          <div id="notifications-menu" role="menu" aria-label="Notifications" className={`absolute right-0 mt-2.5 w-80 max-w-[calc(100vw-2rem)] rounded-3xl z-40 overflow-hidden ${GLASS_MENU}`}>
            <div className="px-4 py-3 flex items-center justify-between border-b border-slate-900/10 dark:border-white/10">
              <span className="text-xs font-semibold">
                Notifications{unread > 0 ? ` (${unread} new)` : ''}
              </span>
              <button
                type="button"
                onClick={() => closeMenu(true)}
                aria-label="Dismiss"
                className="p-1 rounded-full hover:bg-slate-900/5 dark:hover:bg-white/10"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="max-h-80 overflow-y-auto py-1.5">
              {items.length === 0 ? (
                <p className="px-4 py-6 text-center text-xs text-slate-500">
                  You&apos;re all caught up.
                </p>
              ) : (
                items.map(item => (
                  <button
                    key={String(item.id)}
                    type="button"
                    onClick={() => {
                      setOpen(false);
                      if (onOpenTask) onOpenTask(item.task_id);
                    }}
                    className="w-full px-4 py-2.5 text-left hover:bg-slate-900/5 dark:hover:bg-white/10 flex items-start gap-2.5"
                  >
                    <span className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${kindDot(item.kind)}`} />
                    <span className="min-w-0">
                      <span className="block text-xs leading-snug break-words">{item.text}</span>
                      <span className="block mt-0.5 text-[11px] text-slate-500">
                        {item.task_id} · {relativeTime(item.created_at)}
                      </span>
                    </span>
                  </button>
                ))
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
