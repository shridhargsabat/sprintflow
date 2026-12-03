import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus, RefreshCw } from 'lucide-react';
import { Modal } from './Modal';
import { EyebrowBadge } from './EyebrowBadge';
import { EmptyState } from './EmptyState';
import ConfirmDialog from './ConfirmDialog';
import { GLASS_PILL } from '../constants';
import { api, getToken } from '../api';
import { ProofreadButton } from './ProofreadButton';
import { usePermissions } from '../auth/usePermissions';

export type RecurringCadence = 'weekly' | 'biweekly' | 'monthly';
export type RecurringPriority = 'critical' | 'high' | 'medium' | 'low';

export interface RecurringAssignee {
  type: 'member' | 'user';
  id: string | number;
}

export interface RecurringTemplate {
  id: number;
  title: string;
  description: string;
  points: number;
  priority: RecurringPriority;
  assignees: RecurringAssignee[];
  tags: string[];
  cadence: RecurringCadence;
  weekday: number;
  active: boolean;
  lastSpawned: string | null;
}

export interface RecurringFormValues {
  title: string;
  description: string;
  points: number;
  priority: RecurringPriority;
  cadence: RecurringCadence;
  weekday: number;
  active: boolean;
}

interface SpawnResult {
  sprint: string;
  count: number;
}

const API_BASE: string = import.meta.env.VITE_API_URL || '/api';
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const PRIORITIES: RecurringPriority[] = ['critical', 'high', 'medium', 'low'];
const CADENCES: Array<{ value: RecurringCadence; label: string }> = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'biweekly', label: 'Biweekly (even ISO weeks)' },
  { value: 'monthly', label: 'Monthly' }
];

const TEXT_FIELD = 'w-full px-3 py-2 rounded-2xl text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text placeholder-slate-500 dark:placeholder-slate-400';

async function recurringRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const token = getToken();
  if (token) headers['Authorization'] = `Bearer ${token}`;
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data.detail === 'string' && data.detail.trim() !== '') message = data.detail;
    } catch {
      /* keep default */
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

const recurringApi = {
  list: (): Promise<RecurringTemplate[]> => recurringRequest<RecurringTemplate[]>('/recurring'),
  create: (payload: RecurringFormValues): Promise<RecurringTemplate> =>
    recurringRequest<RecurringTemplate>('/recurring', { method: 'POST', body: JSON.stringify(payload) }),
  update: (id: number, payload: RecurringFormValues): Promise<RecurringTemplate> =>
    recurringRequest<RecurringTemplate>(`/recurring/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  remove: (id: number): Promise<{ deleted: number }> =>
    recurringRequest<{ deleted: number }>(`/recurring/${id}`, { method: 'DELETE' }),
  spawn: (): Promise<SpawnResult> =>
    recurringRequest<SpawnResult>('/recurring/spawn', { method: 'POST', body: JSON.stringify({}) })
};

function dayLabel(t: RecurringTemplate): string {
  if (t.cadence === 'monthly') return `day ${t.weekday}`;
  return WEEKDAYS[t.weekday] ?? `day ${t.weekday}`;
}

function cadenceLabel(cadence: RecurringCadence): string {
  return CADENCES.find(c => c.value === cadence)?.label ?? cadence;
}

function defaultForm(): RecurringFormValues {
  // JS Sunday=0..Saturday=6 -> Python Monday=0..Sunday=6.
  const pyWeekday = (new Date().getDay() + 6) % 7;
  return { title: '', description: '', points: 3, priority: 'medium', cadence: 'weekly', weekday: pyWeekday, active: true };
}

function RecurringForm({
  initial,
  saving,
  onSave,
  onCancel
}: {
  initial: RecurringFormValues;
  saving: boolean;
  onSave: (values: RecurringFormValues) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<RecurringFormValues>(initial);
  const set = <K extends keyof RecurringFormValues>(key: K, value: RecurringFormValues[K]): void =>
    setForm(prev => ({ ...prev, [key]: value }));
  // Proofread state (TaskComments pattern) — description only.
  const [fixing, setFixing] = useState<'fix' | 'improve' | null>(null);
  const genRef = useRef<number>(0);
  const [preFix, setPreFix] = useState<string | null>(null);
  const [fixError, setFixError] = useState<string | null>(null);

  const handleFix = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (form.description.trim().length < 3 || fixing) return;
    const submitGen = genRef.current;
    setFixing(mode);
    setFixError(null);
    try {
      const { corrected } = await api.proofreadText(form.description, mode);
      if (genRef.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== form.description) {
        if (preFix === null) setPreFix(form.description);
        set('description', corrected);
      }
    } catch {
      if (genRef.current === submitGen) setFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setFixing(null);
    }
  };

  const handleUndoFix = (): void => {
    if (preFix === null) return;
    set('description', preFix);
    setPreFix(null);
    genRef.current++;
  };

  const handleCadence = (cadence: RecurringCadence): void => {
    // Keep a valid day when switching between weekday (0-6) and month-day (1-31).
    const weekday = cadence === 'monthly'
      ? Math.min(Math.max(form.weekday, 1), 28)
      : Math.min(form.weekday, 6);
    setForm(prev => ({ ...prev, cadence, weekday: cadence === 'monthly' && prev.weekday < 1 ? 1 : weekday }));
  };

  const valid = form.title.trim() !== '' && Number.isFinite(form.points) && form.points >= 1;

  return (
    <div className="rounded-2xl bg-blue-500/[0.07] dark:bg-blue-500/10 border border-blue-400/25 p-4 space-y-3">
      <div>
        <label htmlFor="recurring-title" className="block text-xs font-semibold mb-1">Title</label>
        <input
          id="recurring-title"
          type="text"
          value={form.title}
          maxLength={200}
          onChange={e => set('title', e.target.value)}
          placeholder="e.g. Weekly grooming"
          className={TEXT_FIELD}
        />
      </div>
      <div data-testid="proofread-field-recurring-description">
        <label htmlFor="recurring-description" className="block text-xs font-semibold mb-1">Description</label>
        <textarea
          id="recurring-description"
          value={form.description}
          rows={2}
          onChange={e => { set('description', e.target.value); setPreFix(null); genRef.current++; }}
          placeholder="Spawned onto each generated task (optional)"
          className={`${TEXT_FIELD} resize-y`}
        />
        {fixError && (
          <p role="alert" data-testid="proofread-error" className="mt-1 text-sm text-rose-600 dark:text-rose-400">{fixError}</p>
        )}
        <div className="mt-1.5 flex items-center gap-2 flex-wrap justify-end">
          <ProofreadButton mode="fix" disabled={form.description.trim().length < 3 || form.description.length > 2000 || fixing !== null} loading={fixing === 'fix'} onFix={() => { void handleFix('fix'); }} />
          <ProofreadButton mode="improve" disabled={form.description.trim().length < 3 || form.description.length > 2000 || fixing !== null} loading={fixing === 'improve'} onFix={() => { void handleFix('improve'); }} />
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
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="recurring-points" className="block text-xs font-semibold mb-1">Points</label>
          <input
            id="recurring-points"
            type="number"
            min={1}
            max={50}
            value={form.points}
            onChange={e => set('points', Number(e.target.value))}
            className={TEXT_FIELD}
          />
        </div>
        <div>
          <label htmlFor="recurring-priority" className="block text-xs font-semibold mb-1">Priority</label>
          <select
            id="recurring-priority"
            value={form.priority}
            onChange={e => set('priority', e.target.value as RecurringPriority)}
            className={TEXT_FIELD}
          >
            {PRIORITIES.map(p => (
              <option key={p} value={p}>{p}</option>
            ))}
          </select>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="recurring-cadence" className="block text-xs font-semibold mb-1">Cadence</label>
          <select
            id="recurring-cadence"
            value={form.cadence}
            onChange={e => handleCadence(e.target.value as RecurringCadence)}
            className={TEXT_FIELD}
          >
            {CADENCES.map(c => (
              <option key={c.value} value={c.value}>{c.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="recurring-weekday" className="block text-xs font-semibold mb-1">
            {form.cadence === 'monthly' ? 'Day of month' : 'Weekday'}
          </label>
          {form.cadence === 'monthly' ? (
            <input
              id="recurring-weekday"
              type="number"
              min={1}
              max={31}
              value={form.weekday}
              onChange={e => set('weekday', Number(e.target.value))}
              className={TEXT_FIELD}
            />
          ) : (
            <select
              id="recurring-weekday"
              value={form.weekday}
              onChange={e => set('weekday', Number(e.target.value))}
              className={TEXT_FIELD}
            >
              {WEEKDAYS.map((day, idx) => (
                <option key={day} value={idx}>{day}</option>
              ))}
            </select>
          )}
        </div>
      </div>
      <label htmlFor="recurring-active" className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
        <input
          id="recurring-active"
          type="checkbox"
          checked={form.active}
          onChange={e => set('active', e.target.checked)}
          className="w-4 h-4 rounded accent-blue-600"
        />
        Active (spawns on schedule)
      </label>
      <div className="flex items-center justify-end gap-2 pt-1">
        <button
          type="button"
          onClick={onCancel}
          className="px-4 py-2 rounded-full text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-500/10 border border-slate-400/25"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={!valid || saving}
          onClick={() => onSave({ ...form, title: form.title.trim() })}
          className="px-5 py-2 rounded-full text-xs font-semibold bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {saving ? 'Saving…' : 'Save template'}
        </button>
      </div>
    </div>
  );
}

export function RecurringModal({ onClose }: { onClose: () => void }) {
  const { can } = usePermissions();
  const canManage = can('sprints.manage');
  const [templates, setTemplates] = useState<RecurringTemplate[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showForm, setShowForm] = useState<boolean>(false);
  const [editing, setEditing] = useState<RecurringTemplate | null>(null);
  const [saving, setSaving] = useState<boolean>(false);
  const [spawning, setSpawning] = useState<boolean>(false);
  const [pendingDelete, setPendingDelete] = useState<RecurringTemplate | null>(null);

  const refresh = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      setTemplates(await recurringApi.list());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load recurring templates');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const handleSave = async (values: RecurringFormValues): Promise<void> => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      if (editing) {
        await recurringApi.update(editing.id, values);
        setNotice(`Template “${values.title}” updated.`);
      } else {
        await recurringApi.create(values);
        setNotice(`Template “${values.title}” created.`);
      }
      setEditing(null);
      setShowForm(false);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save template');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (): Promise<void> => {
    if (!pendingDelete) return;
    setError(null);
    setNotice(null);
    try {
      await recurringApi.remove(pendingDelete.id);
      setNotice(`Template “${pendingDelete.title}” deleted.`);
      setPendingDelete(null);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to delete template');
      setPendingDelete(null);
    }
  };

  const handleSpawn = async (): Promise<void> => {
    setSpawning(true);
    setError(null);
    setNotice(null);
    try {
      const result = await recurringApi.spawn();
      setNotice(
        result.count === 0
          ? 'Nothing due right now — no tasks spawned.'
          : `Spawned ${result.count} task${result.count === 1 ? '' : 's'} into ${result.sprint}.`
      );
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Spawn failed');
    } finally {
      setSpawning(false);
    }
  };

  const startCreate = (): void => {
    setEditing(null);
    setShowForm(true);
  };

  const startEdit = (t: RecurringTemplate): void => {
    setEditing(t);
    setShowForm(true);
  };

  return (
    <Modal
      onClose={onClose}
      labelledBy="recurring-title-heading"
      maxWidth="max-w-xl"
      zClass="z-[60]"
      title={
        <div className="flex items-center gap-2">
          <EyebrowBadge shrink={false}>AUTOMATION</EyebrowBadge>
          <h3 id="recurring-title-heading" className="text-base font-semibold">Recurring tasks</h3>
        </div>
      }
      footer={
        <div className="pt-3 border-t border-slate-900/10 dark:border-white/10 flex items-center justify-between gap-2 flex-wrap">
          {canManage ? (
            <button
              type="button"
              disabled={spawning}
              onClick={() => void handleSpawn()}
              className="px-4 py-2 rounded-full text-xs font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-400/30 hover:bg-emerald-500/25 disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1.5"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${spawning ? 'animate-spin' : ''}`} />
              {spawning ? 'Spawning…' : 'Spawn now'}
            </button>
          ) : (
            <span className="text-[11px] text-slate-500 dark:text-slate-400">Read-only: lead or admin to manage.</span>
          )}
          <button type="button" onClick={onClose} className={`px-4 py-2 rounded-full text-xs font-semibold ${GLASS_PILL}`}>
            Close
          </button>
        </div>
      }
      after={
        <ConfirmDialog
          open={pendingDelete !== null}
          title={pendingDelete ? `Delete “${pendingDelete.title}”?` : 'Delete template?'}
          message="Scheduled spawns for this template stop immediately. Already-spawned tasks are kept."
          confirmLabel="Delete"
          danger
          onConfirm={() => void handleDelete()}
          onCancel={() => setPendingDelete(null)}
        />
      }
    >
      {error && (
        <div className="rounded-2xl bg-rose-500/10 border border-rose-400/30 px-4 py-3 text-xs text-rose-800 dark:text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-2xl bg-emerald-500/10 border border-emerald-400/30 px-4 py-3 text-xs text-emerald-800 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {canManage && !showForm && (
        <button
          type="button"
          onClick={startCreate}
          className="w-full flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-2xl text-xs font-semibold text-blue-700 dark:text-blue-300 bg-blue-500/[0.07] dark:bg-blue-500/10 border border-blue-400/25 hover:bg-blue-500/[0.12]"
        >
          <Plus className="w-4 h-4" /> New recurring template
        </button>
      )}
      {canManage && showForm && (
        <RecurringForm
          key={editing ? editing.id : 'new'}
          initial={
            editing
              ? {
                  title: editing.title,
                  description: editing.description,
                  points: editing.points,
                  priority: editing.priority,
                  cadence: editing.cadence,
                  weekday: editing.weekday,
                  active: editing.active
                }
              : defaultForm()
          }
          saving={saving}
          onSave={(values) => void handleSave(values)}
          onCancel={() => { setShowForm(false); setEditing(null); }}
        />
      )}
      {loading ? (
        <p className="text-xs text-slate-500 dark:text-slate-400 text-center py-4">Loading templates…</p>
      ) : templates.length === 0 ? (
        <EmptyState as="div">No recurring templates yet.</EmptyState>
      ) : (
        templates.map(t => (
          <div key={t.id} className="rounded-2xl bg-white/60 dark:bg-white/[0.06] border border-white/80 dark:border-white/15 p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-semibold truncate">{t.title}</p>
              <span className={`shrink-0 px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wide ${t.active ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300' : 'bg-slate-500/15 text-slate-500 dark:text-slate-400'}`}>
                {t.active ? 'Active' : 'Paused'}
              </span>
            </div>
            <p className="text-[11px] text-slate-600 dark:text-slate-400">
              {cadenceLabel(t.cadence)} · {dayLabel(t)} · {t.points} pts · {t.priority}
              {t.lastSpawned ? ` · last spawned ${t.lastSpawned}` : ' · never spawned'}
            </p>
            {t.description !== '' && (
              <p className="text-xs text-slate-600 dark:text-slate-300 line-clamp-2">{t.description}</p>
            )}
            {canManage && (
              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => startEdit(t)}
                  className="px-4 py-1.5 rounded-full text-xs font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-500/10 border border-blue-400/25"
                >
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => setPendingDelete(t)}
                  className="px-4 py-1.5 rounded-full text-xs font-semibold text-rose-700 dark:text-rose-300 hover:bg-rose-500/10 border border-rose-400/25"
                >
                  Delete
                </button>
              </div>
            )}
          </div>
        ))
      )}
    </Modal>
  );
}

export default RecurringModal;
