import { useCallback, useEffect, useRef, useState } from 'react';
import { Clock, X } from 'lucide-react';
import { api } from '../api';
import { useAuth } from '../auth/AuthContext';
import { GLASS_PILL } from '../constants';
import { formatRelativeTime } from '../utils/format';
import { ProofreadButton } from './ProofreadButton';
import type { TimeEntry } from '../types';

interface TaskTimeLogProps {
  taskId: string;
  canLog: boolean;
}

export function formatMinutes(total: number): string {
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

export function TaskTimeLog({ taskId, canLog }: TaskTimeLogProps) {
  const { user } = useAuth();
  const [entries, setEntries] = useState<TimeEntry[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [minutes, setMinutes] = useState<string>('');
  const [note, setNote] = useState<string>('');
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState<boolean>(false);
  // Proofread state (TaskComments pattern) — note input only, never the minutes input.
  const [fixing, setFixing] = useState<'fix' | 'improve' | null>(null);
  const genRef = useRef<number>(0);
  const [preFix, setPreFix] = useState<string | null>(null);
  const [fixError, setFixError] = useState<string | null>(null);

  const load = useCallback(async (cancelled: { current: boolean }): Promise<void> => {
    try {
      const data = await api.getTaskTime(taskId);
      if (!cancelled.current) {
        setEntries(Array.isArray(data) ? data : []);
        setLoadError(null);
      }
    } catch (e) {
      if (!cancelled.current) setLoadError(e instanceof Error ? e.message : 'Time entries unavailable right now');
    }
  }, [taskId]);

  useEffect(() => {
    const cancelled = { current: false };
    setEntries(null);
    setLoadError(null);
    setMinutes('');
    setNote('');
    genRef.current++;
    setFormError(null);
    setPreFix(null);
    setFixError(null);
    void load(cancelled);
    return () => { cancelled.current = true; };
  }, [load, taskId]);

  const total = (entries ?? []).reduce((n, e) => n + (Number(e.minutes) || 0), 0);
  const myId = user !== null ? Number(user.id) : null;

  const handleLog = async (): Promise<void> => {
    if (saving) return;
    const parsed = Number(minutes);
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > 1440) {
      setFormError('Enter whole minutes between 1 and 1440.');
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      await api.logTaskTime(taskId, parsed, note.trim());
      setMinutes('');
      setNote('');
      genRef.current++;
      setPreFix(null);
      setFixError(null);
      await load({ current: false });
    } catch (e) {
      setFormError(e instanceof Error ? e.message : 'Failed to log time');
    } finally {
      setSaving(false);
    }
  };

  const handleFix = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (note.trim().length < 3 || fixing) return;
    const submitGen = genRef.current;
    setFixing(mode);
    setFixError(null);
    try {
      const { corrected } = await api.proofreadText(note, mode);
      if (genRef.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== note) {
        if (preFix === null) setPreFix(note);
        setNote(corrected);
      }
    } catch {
      if (genRef.current === submitGen) setFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setFixing(null);
    }
  };

  const handleUndoFix = (): void => {
    if (preFix === null) return;
    setNote(preFix);
    setPreFix(null);
    genRef.current++;
  };

  const handleDelete = async (entryId: number): Promise<void> => {
    try {
      await api.deleteTaskTime(taskId, entryId);
      await load({ current: false });
    } catch (e) {
      setFormError(e instanceof Error ? e.message : 'Failed to delete entry');
    }
  };

  return (
    <div data-testid="task-time">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-1.5 flex items-center gap-1.5">
        <Clock className="w-3.5 h-3.5" />
        Time{entries !== null && entries.length > 0 ? ` (${formatMinutes(total)} logged)` : ''}
      </p>
      {loadError ? (
        <p className="text-sm italic text-slate-500 dark:text-slate-400">{loadError}</p>
      ) : entries === null ? (
        <p className="text-sm italic text-slate-500 dark:text-slate-400">Loading time entries…</p>
      ) : entries.length === 0 ? (
        <p className="text-sm italic text-slate-500 dark:text-slate-400">No time logged yet</p>
      ) : (
        <ul className="space-y-2.5">
          {entries.map(entry => (
            <li key={entry.id} data-testid={`time-entry-${entry.id}`} className="min-w-0">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm truncate">
                  <span className="font-semibold">{entry.user}</span>
                  <span className="text-slate-500 dark:text-slate-400"> · {formatMinutes(entry.minutes)}</span>
                </span>
                <span
                  className="shrink-0 text-xs text-slate-500 dark:text-slate-400"
                  title={entry.loggedAt}
                >
                  {formatRelativeTime(entry.loggedAt)}
                </span>
              </div>
              <div className="flex items-start justify-between gap-2">
                {entry.note ? (
                  <p className="text-sm text-slate-700 dark:text-slate-200 whitespace-pre-wrap break-words">{entry.note}</p>
                ) : (
                  <p className="text-sm italic text-slate-400 dark:text-slate-500">No note</p>
                )}
                {myId !== null && entry.userId === myId && (
                  <button
                    type="button"
                    onClick={() => { void handleDelete(entry.id); }}
                    aria-label={`Delete time entry ${formatMinutes(entry.minutes)}`}
                    data-testid={`time-entry-delete-${entry.id}`}
                    className="shrink-0 w-7 h-7 pointer-coarse:w-11 pointer-coarse:h-11 rounded-full hover:bg-white/60 dark:hover:bg-white/10 flex items-center justify-center text-slate-500 dark:text-slate-400"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {canLog && (
        <div className="mt-3 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={minutes}
              onChange={e => setMinutes(e.target.value)}
              placeholder="Minutes"
              inputMode="numeric"
              aria-label="Minutes worked"
              data-testid="time-minutes"
              className="w-28 rounded-2xl px-3 py-2 text-sm bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text placeholder:text-slate-500 dark:placeholder:text-slate-400 pointer-coarse:min-h-[44px]"
            />
            <input
              value={note}
              onChange={e => { setNote(e.target.value); setPreFix(null); genRef.current++; }}
              placeholder="What did you work on? (optional)"
              maxLength={280}
              aria-label="Time entry note"
              data-testid="time-note"
              className="flex-1 min-w-[160px] rounded-2xl px-3 py-2 text-sm bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text placeholder:text-slate-500 dark:placeholder:text-slate-400 pointer-coarse:min-h-[44px]"
            />
            <button
              type="button"
              onClick={() => { void handleLog(); }}
              disabled={saving}
              data-testid="time-log"
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] disabled:opacity-50 ${GLASS_PILL}`}
            >
              {saving ? 'Logging…' : 'Log time'}
            </button>
            <ProofreadButton mode="fix" disabled={note.trim().length < 3 || note.length > 2000 || fixing !== null} loading={fixing === 'fix'} onFix={() => { void handleFix('fix'); }} />
            <ProofreadButton mode="improve" disabled={note.trim().length < 3 || note.length > 2000 || fixing !== null} loading={fixing === 'improve'} onFix={() => { void handleFix('improve'); }} />
            {preFix !== null && (
              <button
                type="button"
                onClick={handleUndoFix}
                data-testid="proofread-undo"
                className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline px-1 py-2 pointer-coarse:min-h-[44px]"
              >
                Undo
              </button>
            )}
          </div>
          {fixError && (
            <p role="alert" data-testid="proofread-error" className="text-sm text-rose-600 dark:text-rose-400">{fixError}</p>
          )}
          {formError && (
            <p role="alert" data-testid="time-error" className="text-sm text-rose-600 dark:text-rose-400">{formError}</p>
          )}
        </div>
      )}
    </div>
  );
}

export default TaskTimeLog;
