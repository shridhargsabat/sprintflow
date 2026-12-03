import { useEffect, useRef, useState } from 'react';
import type React from 'react';
import { ClipboardList, Pencil, Trash2 } from 'lucide-react';
import { GLASS_PILL, GLASS_SUBCARD } from '../constants';
import { api } from '../api';
import type { TaskTemplate, TemplatePayload } from '../api';
import ConfirmDialog from './ConfirmDialog';
import Dropdown from './Dropdown';
import { Modal, MODAL_HEADER_CLASS } from './Modal';
import { ErrorBanner } from './ErrorBanner';
import { ProofreadButton } from './ProofreadButton';
import { usePermissions } from '../auth/usePermissions';
import type { TaskPriority } from '../types';

const FIELD =
  'px-3 py-2 rounded-2xl text-base md:text-xs pointer-coarse:min-h-[44px] field-text bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50';

const PRIORITIES: TaskPriority[] = ['critical', 'high', 'medium', 'low'];

interface FormState {
  name: string;
  title_prefix: string;
  description: string;
  points: string;
  priority: TaskPriority;
  tags: string;
  checklist: string;
}

const EMPTY_FORM: FormState = {
  name: '',
  title_prefix: '',
  description: '',
  points: '3',
  priority: 'medium',
  tags: '',
  checklist: ''
};

function formFromTemplate(t: TaskTemplate): FormState {
  return {
    name: t.name,
    title_prefix: t.title_prefix,
    description: t.description,
    points: String(t.points),
    priority: t.priority,
    tags: t.tags.join(', '),
    checklist: t.checklist.join('\n')
  };
}

function formToPayload(f: FormState): TemplatePayload {
  return {
    name: f.name.trim(),
    title_prefix: f.title_prefix,
    description: f.description,
    points: Number(f.points) || 3,
    priority: f.priority,
    tags: f.tags.split(',').map(s => s.trim()).filter(s => s !== ''),
    checklist: f.checklist.split('\n').map(s => s.trim()).filter(s => s !== '')
  };
}

/** Task-template management. Self-contained: fetches + mutates via api. Lead+ can edit; others get a read-only view. */
export function TemplatesModal({ onClose, onChanged }: { onClose: () => void; onChanged?: () => void }): React.JSX.Element {
  // tasks.delete is held by admin+lead only — the lead+ gate (mirrors the API).
  const { can } = usePermissions();
  const canManage = can('tasks.delete');

  const [templates, setTemplates] = useState<TaskTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<TaskTemplate | null>(null);

  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  // Proofread state (TaskComments pattern): description and checklist are independent.
  const [descFixing, setDescFixing] = useState<'fix' | 'improve' | null>(null);
  const descGen = useRef<number>(0);
  const [descPreFix, setDescPreFix] = useState<string | null>(null);
  const [descFixError, setDescFixError] = useState<string | null>(null);
  const [checkFixing, setCheckFixing] = useState<'fix' | 'improve' | null>(null);
  const checkGen = useRef<number>(0);
  const [checkPreFix, setCheckPreFix] = useState<string | null>(null);
  const [checkFixError, setCheckFixError] = useState<string | null>(null);

  const clearFixState = (): void => {
    setDescPreFix(null);
    setDescFixError(null);
    setCheckPreFix(null);
    setCheckFixError(null);
    descGen.current++;
    checkGen.current++;
  };

  const set = (patch: Partial<FormState>): void => setForm(prev => ({ ...prev, ...patch }));

  useEffect(() => {
    let cancelled = false;
    api.listTemplates()
      .then(ts => { if (!cancelled) setTemplates(ts); })
      .catch(e => {
        if (!cancelled) {
          setLoadFailed(true);
          setError(e instanceof Error ? e.message : 'Failed to load templates');
        }
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();
    if (form.name.trim() === '') return;
    setSaving(true);
    setError(null);
    const payload = formToPayload(form);
    const req = editingId === null
      ? api.createTemplate(payload)
      : api.updateTemplate(editingId, payload);
    req
      .then(saved => {
        setTemplates(prev => editingId === null
          ? [...prev, saved]
          : prev.map(x => (x.id === editingId ? saved : x)));
        setForm(EMPTY_FORM);
        setEditingId(null);
        clearFixState();
        onChanged?.();
      })
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to save template'))
      .finally(() => setSaving(false));
  };

  const startEdit = (t: TaskTemplate): void => {
    setEditingId(t.id);
    setForm(formFromTemplate(t));
    setError(null);
    clearFixState();
  };

  const cancelEdit = (): void => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setError(null);
    clearFixState();
  };

  const handleDelete = (t: TaskTemplate): void => {
    setError(null);
    api.deleteTemplate(t.id)
      .then(() => {
        setTemplates(prev => prev.filter(x => x.id !== t.id));
        if (editingId === t.id) cancelEdit();
        onChanged?.();
      })
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to delete template'));
  };

  const confirmDelete = (): void => {
    const target = pendingDelete;
    setPendingDelete(null);
    if (target) handleDelete(target);
  };

  const handleFixDescription = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (form.description.trim().length < 3 || descFixing) return;
    const submitGen = descGen.current;
    setDescFixing(mode);
    setDescFixError(null);
    try {
      const { corrected } = await api.proofreadText(form.description, mode);
      if (descGen.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== form.description) {
        if (descPreFix === null) setDescPreFix(form.description);
        set({ description: corrected });
      }
    } catch {
      if (descGen.current === submitGen) setDescFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setDescFixing(null);
    }
  };

  const handleUndoDescriptionFix = (): void => {
    if (descPreFix === null) return;
    set({ description: descPreFix });
    setDescPreFix(null);
    descGen.current++;
  };

  const handleFixChecklist = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (form.checklist.trim().length < 3 || checkFixing) return;
    const submitGen = checkGen.current;
    setCheckFixing(mode);
    setCheckFixError(null);
    try {
      const { corrected } = await api.proofreadText(form.checklist, mode);
      if (checkGen.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== form.checklist) {
        if (checkPreFix === null) setCheckPreFix(form.checklist);
        set({ checklist: corrected });
      }
    } catch {
      if (checkGen.current === submitGen) setCheckFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setCheckFixing(null);
    }
  };

  const handleUndoChecklistFix = (): void => {
    if (checkPreFix === null) return;
    set({ checklist: checkPreFix });
    setCheckPreFix(null);
    checkGen.current++;
  };

  return (
    <Modal
      onClose={onClose}
      labelledBy="templates-modal-title"
      maxWidth="max-w-lg"
      zClass="z-[60]"
      panelLayout="flex flex-col md:block max-h-[90dvh] md:max-h-none"
      headerClassName={`${MODAL_HEADER_CLASS} shrink-0`}
      bodyClassName="p-6 space-y-4 md:overflow-visible min-h-0"
      bodyMaxH={null}
      title={
        <div>
          <h3 id="templates-modal-title" className="text-base font-semibold flex items-center gap-2">
            <ClipboardList className="w-4 h-4 text-blue-500" /> Manage Templates
          </h3>
          <p className="text-[11px] text-slate-600 dark:text-slate-400">
            {canManage ? 'Reusable starting points for new tasks' : 'Read-only view'}
          </p>
        </div>
      }
      after={
        <ConfirmDialog
          open={pendingDelete !== null}
          title={pendingDelete ? `Delete ${pendingDelete.name}?` : 'Delete template?'}
          message={pendingDelete ? `Delete template "${pendingDelete.name}"? Existing tasks are unaffected.` : ''}
          confirmLabel="Delete"
          danger
          onConfirm={confirmDelete}
          onCancel={() => setPendingDelete(null)}
        />
      }
    >
      {!canManage && (
        <div className="rounded-2xl bg-amber-500/15 border border-amber-400/30 px-4 py-2.5 text-xs text-amber-800 dark:text-amber-200">
          Ask a lead or admin to edit templates.
        </div>
      )}
      {error && (
        <ErrorBanner>{error}</ErrorBanner>
      )}
      <div className="space-y-2.5 max-h-56 overflow-y-auto scroll-slim pr-1">
        {loading && <div className="text-xs text-slate-500 py-4 text-center">Loading templates…</div>}
        {!loading && templates.length === 0 && !loadFailed && (
          <div className="text-xs text-slate-500 py-4 text-center">No templates yet{canManage ? ' — add one below' : ''}</div>
        )}
        {!loading && templates.length === 0 && loadFailed && (
          <div className="text-xs text-slate-500 py-4 text-center">Cannot load templates — check your connection</div>
        )}
        {templates.map(t => (
          <div key={t.id} className={`flex items-center gap-2.5 p-2.5 rounded-2xl ${GLASS_SUBCARD}`}>
            <div className="flex-1 min-w-0">
              <div className="text-xs font-semibold truncate">{t.name}</div>
              <div className="text-[11px] text-slate-500 truncate">
                {t.priority} · {t.points} {t.points === 1 ? 'pt' : 'pts'}{t.tags.length > 0 ? ` · ${t.tags.join(', ')}` : ''}
              </div>
            </div>
            {canManage && (
              <>
                <button type="button" onClick={() => startEdit(t)} title={`Edit ${t.name}`} aria-label={`Edit ${t.name}`} className="p-1.5 rounded-full text-slate-500 hover:text-blue-600 min-w-[44px] min-h-[44px] md:min-w-0 md:min-h-0 flex items-center justify-center">
                  <Pencil className="w-3.5 h-3.5" />
                </button>
                <button type="button" onClick={() => setPendingDelete(t)} title={`Delete ${t.name}`} aria-label={`Delete ${t.name}`} className="p-1.5 rounded-full text-slate-500 hover:text-rose-600 min-w-[44px] min-h-[44px] md:min-w-0 md:min-h-0 flex items-center justify-center">
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </>
            )}
          </div>
        ))}
      </div>
      {canManage && (
        <form onSubmit={handleSubmit} className="pt-3 border-t border-slate-900/10 dark:border-white/10 space-y-2.5">
          <fieldset disabled={loadFailed} className="space-y-2.5 min-w-0">
            <div className="text-xs font-semibold">{editingId === null ? 'New template' : 'Edit template'}</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <input type="text" required value={form.name} onChange={e => set({ name: e.target.value })} placeholder="Template name *" aria-label="Template name" className={`w-full ${FIELD}`} />
              <input type="text" value={form.title_prefix} onChange={e => set({ title_prefix: e.target.value })} placeholder="Title prefix, e.g. [Bug]" aria-label="Title prefix" className={`w-full ${FIELD}`} />
            </div>
            <div data-testid="proofread-field-template-description">
              <textarea rows={2} value={form.description} onChange={e => { set({ description: e.target.value }); setDescPreFix(null); descGen.current++; }} placeholder="Default description…" aria-label="Default description" className={`w-full ${FIELD}`} />
              {descFixError && (
                <p role="alert" data-testid="proofread-error" className="mt-1 text-sm text-rose-600 dark:text-rose-400">{descFixError}</p>
              )}
              <div className="mt-1.5 flex items-center gap-2 flex-wrap justify-end">
                <ProofreadButton mode="fix" disabled={form.description.trim().length < 3 || form.description.length > 2000 || descFixing !== null} loading={descFixing === 'fix'} onFix={() => { void handleFixDescription('fix'); }} />
                <ProofreadButton mode="improve" disabled={form.description.trim().length < 3 || form.description.length > 2000 || descFixing !== null} loading={descFixing === 'improve'} onFix={() => { void handleFixDescription('improve'); }} />
                {descPreFix !== null && (
                  <button
                    type="button"
                    onClick={handleUndoDescriptionFix}
                    data-testid="proofread-undo"
                    className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline px-1 py-2 pointer-coarse:min-h-[44px]"
                  >
                    Undo
                  </button>
                )}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label id="template-priority-label" htmlFor="template-priority" className="block text-[11px] font-semibold mb-1">Priority</label>
                <Dropdown
                  id="template-priority"
                  labelledBy="template-priority-label"
                  value={form.priority}
                  onChange={(v) => set({ priority: v as TaskPriority })}
                  options={PRIORITIES.map(p => ({ value: p, label: p[0].toUpperCase() + p.slice(1) }))}
                  className={`inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] field-text ${''}`}
                />
              </div>
              <div>
                <label htmlFor="template-points" className="block text-[11px] font-semibold mb-1">Story points</label>
                <input id="template-points" type="number" min={1} max={50} value={form.points} onChange={e => set({ points: e.target.value })} aria-label="Story points" className={`w-full ${FIELD}`} />
              </div>
            </div>
            <input type="text" value={form.tags} onChange={e => set({ tags: e.target.value })} placeholder="Tags, comma-separated (must match master list)" aria-label="Template tags" className={`w-full ${FIELD}`} />
            <div data-testid="proofread-field-template-checklist">
              <textarea rows={2} value={form.checklist} onChange={e => { set({ checklist: e.target.value }); setCheckPreFix(null); checkGen.current++; }} placeholder="Checklist, one item per line" aria-label="Template checklist" className={`w-full ${FIELD}`} />
              {checkFixError && (
                <p role="alert" data-testid="proofread-error" className="mt-1 text-sm text-rose-600 dark:text-rose-400">{checkFixError}</p>
              )}
              <div className="mt-1.5 flex items-center gap-2 flex-wrap justify-end">
                <ProofreadButton mode="fix" disabled={form.checklist.trim().length < 3 || form.checklist.length > 2000 || checkFixing !== null} loading={checkFixing === 'fix'} onFix={() => { void handleFixChecklist('fix'); }} />
                <ProofreadButton mode="improve" disabled={form.checklist.trim().length < 3 || form.checklist.length > 2000 || checkFixing !== null} loading={checkFixing === 'improve'} onFix={() => { void handleFixChecklist('improve'); }} />
                {checkPreFix !== null && (
                  <button
                    type="button"
                    onClick={handleUndoChecklistFix}
                    data-testid="proofread-undo"
                    className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline px-1 py-2 pointer-coarse:min-h-[44px]"
                  >
                    Undo
                  </button>
                )}
              </div>
            </div>
            <div className="flex items-center justify-end gap-2">
              {editingId !== null && (
                <button type="button" onClick={cancelEdit} disabled={saving} className={`px-4 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] ${GLASS_PILL}`}>Cancel</button>
              )}
              <button type="submit" disabled={saving || loadFailed} className="px-5 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white disabled:opacity-60">
                {saving ? 'Saving…' : editingId === null ? 'Add template' : 'Save changes'}
              </button>
            </div>
          </fieldset>
        </form>
      )}
    </Modal>
  );
}

export default TemplatesModal;
