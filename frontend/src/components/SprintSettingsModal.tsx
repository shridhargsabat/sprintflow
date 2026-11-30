import { useEffect, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { Plus } from 'lucide-react';
import Calendar from './Calendar';
import Dropdown from './Dropdown';
import ConfirmDialog from './ConfirmDialog';
import { RecurringModal } from './RecurringModal';
import { Modal } from './Modal';
import { EyebrowBadge } from './EyebrowBadge';
import { EmptyState } from './EmptyState';
import { SprintStatusBadge, STATUS_LABEL } from './SprintStatusBadge';
import { GLASS_PILL } from '../constants';
import { formatShortDate } from '../utils/format';
import { suggestNextSprintName } from '../utils/sprint';
import type { SprintConfig, SprintPatch, SprintStatus, Task } from '../types';
import type { CreateSprintPayload } from '../api';
import { usePermissions } from '../auth/usePermissions';

interface SprintSettingsModalProps {
  sprints: SprintConfig[];
  tasks: Task[];
  onClose: () => void;
  onSave: (id: string, patch: SprintPatch) => void;
  onCreate: (payload: CreateSprintPayload) => void;
  onActivate: (id: string) => void;
  onCloseSprint: (id: string, rolloverTo?: string) => void;
  onRolloverSprint: (id: string, targetId: string) => void;
  onNothingToMove: () => void;
}

const LENGTH_PRESETS: Array<{ label: string; days: number }> = [
  { label: '1 week · 5d', days: 5 },
  { label: '2 weeks · 10d', days: 10 },
  { label: '3 weeks · 15d', days: 15 },
  { label: '4 weeks · 20d', days: 20 }
];

const CALENDAR_FIELD = 'inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-xs bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text';
const TEXT_FIELD = 'w-full px-3 py-2 rounded-2xl text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text placeholder-slate-500 dark:placeholder-slate-400';

/** Sprint-length presets as a real radio group (selected state + arrow keys). */
function LengthPresets({ value, onChange, groupLabelId }: { value: number; onChange: (days: number) => void; groupLabelId: string }) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const onKeyDown = (e: KeyboardEvent, idx: number): void => {
    let next: number | null = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') next = (idx + 1) % LENGTH_PRESETS.length;
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') next = (idx - 1 + LENGTH_PRESETS.length) % LENGTH_PRESETS.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = LENGTH_PRESETS.length - 1;
    if (next === null) return;
    e.preventDefault();
    onChange(LENGTH_PRESETS[next].days);
    refs.current[next]?.focus();
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="radiogroup" aria-labelledby={groupLabelId}>
      {LENGTH_PRESETS.map((p, i) => (
        <button
          key={p.days}
          type="button"
          role="radio"
          aria-checked={value === p.days}
          ref={(el) => { refs.current[i] = el; }}
          onClick={() => onChange(p.days)}
          onKeyDown={(e) => onKeyDown(e, i)}
          className={`px-3 py-1.5 rounded-full text-[11px] font-semibold transition-all ${
            value === p.days
              ? 'bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white shadow-sm'
              : 'text-slate-600 dark:text-slate-300 hover:bg-blue-500/10'
          }`}
        >
          {p.label}
        </button>
      ))}
    </div>
  );
}

function statusOf(sprint: SprintConfig): SprintStatus {
  return sprint.status ?? 'planned';
}

function SprintRow({
  sprint,
  canManage,
  unfinishedCount,
  hasRolloverTarget,
  onSave,
  onActivate,
  onRequestClose,
  onRequestRollover
}: {
  sprint: SprintConfig;
  canManage: boolean;
  unfinishedCount: number;
  hasRolloverTarget: boolean;
  onSave: (id: string, patch: SprintPatch) => void;
  onActivate: (id: string) => void;
  onRequestClose: (sprint: SprintConfig) => void;
  onRequestRollover: (sprint: SprintConfig) => void;
}) {
  const [name, setName] = useState<string>(sprint.name);
  const [startDate, setStartDate] = useState<string>(sprint.startDate);
  const [lengthDays, setLengthDays] = useState<number>(sprint.lengthDays);
  const [goal, setGoal] = useState<string>(sprint.goal ?? '');
  const status = statusOf(sprint);
  // Sprint ids can contain spaces ("Sprint 14") — sanitize for id/aria use
  // (aria-labelledby tokenizes on whitespace, so raw ids would unlink).
  const idSfx = sprint.id.replace(/[^A-Za-z0-9_-]/g, '-');

  const dirty = name.trim() !== sprint.name || startDate !== sprint.startDate || lengthDays !== sprint.lengthDays || goal.trim() !== (sprint.goal ?? '');

  return (
    <div className="rounded-2xl bg-white/60 dark:bg-white/[0.06] border border-white/80 dark:border-white/15 p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold truncate">{sprint.name}</p>
          <p className="text-[11px] text-slate-600 dark:text-slate-400">
            Currently {formatShortDate(sprint.startDate)} – {formatShortDate(sprint.endDate)} · {sprint.lengthDays} working days
          </p>
        </div>
        <SprintStatusBadge status={status} />
      </div>
      {status !== 'closed' && (
        <>
          <div>
            <label htmlFor={`sprint-name-${idSfx}`} className="block text-xs font-semibold mb-1">Sprint Name</label>
            <input
              id={`sprint-name-${idSfx}`}
              type="text"
              value={name}
              maxLength={60}
              onChange={e => setName(e.target.value)}
              placeholder="Sprint name"
              className="w-full rounded-2xl px-3 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
            />
          </div>
          <div>
            <label id={`sprint-start-label-${idSfx}`} htmlFor={`sprint-start-${idSfx}`} className="block text-xs font-semibold mb-1">Start Date</label>
            <Calendar
              id={`sprint-start-${idSfx}`}
              labelledBy={`sprint-start-label-${idSfx}`}
              value={startDate}
              onChange={setStartDate}
              className={CALENDAR_FIELD}
            />
          </div>
          <div>
            <label id={`sprint-length-label-${idSfx}`} className="block text-xs font-semibold mb-1">Sprint Length (working days, Mon–Fri)</label>
            <LengthPresets value={lengthDays} onChange={setLengthDays} groupLabelId={`sprint-length-label-${idSfx}`} />
          </div>
          <div>
            <label htmlFor={`sprint-goal-${idSfx}`} className="block text-xs font-semibold mb-1">Sprint Goal</label>
            <textarea
              id={`sprint-goal-${idSfx}`}
              value={goal}
              maxLength={280}
              rows={2}
              onChange={e => setGoal(e.target.value)}
              placeholder="What will this sprint deliver? (blank clears the goal)"
              aria-label={`Sprint goal for ${sprint.name}`}
              className="w-full rounded-2xl px-3 py-2 text-base md:text-xs min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text resize-y"
            />
            <p className="text-[10px] text-slate-500 dark:text-slate-400 mt-1 text-right">{goal.length}/280</p>
          </div>
        </>
      )}
      {canManage && status !== 'closed' && (
      <div className="flex items-center justify-between gap-2 pt-1 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
              {status !== 'active' && (
                <button
                  type="button"
                  onClick={() => onActivate(sprint.id)}
                  className="px-4 py-2 rounded-full text-xs font-semibold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-400/30 hover:bg-emerald-500/25"
                >
                  Activate
                </button>
              )}
              <button
                type="button"
                onClick={() => onRequestClose(sprint)}
                className="px-4 py-2 rounded-full text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-500/10 border border-slate-400/25"
              >
                Close
              </button>
              <button
                type="button"
                disabled={!hasRolloverTarget}
                onClick={() => onRequestRollover(sprint)}
                title={`${unfinishedCount} unfinished ${unfinishedCount === 1 ? 'task' : 'tasks'}`}
                className="px-4 py-2 rounded-full text-xs font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-500/10 border border-blue-400/25 pointer-coarse:min-h-[44px] disabled:opacity-40 disabled:cursor-not-allowed"
              >
                Move unfinished to…
              </button>
        </div>
          <button
            type="button"
            disabled={!dirty || !startDate}
            onClick={() => onSave(sprint.id, { name: name.trim(), startDate, lengthDays, goal })}
            className="px-5 py-2 rounded-full text-xs font-semibold bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Save
          </button>
      </div>
      )}
    </div>
  );
}

function CreateSprintForm({ sprints, onCreate }: { sprints: SprintConfig[]; onCreate: (payload: CreateSprintPayload) => void }) {
  const [open, setOpen] = useState<boolean>(false);
  const [name, setName] = useState<string>('');
  const [startDate, setStartDate] = useState<string>('');
  const [lengthDays, setLengthDays] = useState<number>(14);
  // Suggestion only: prefill from the live sprint list, but any keystroke
  // marks the field user-edited and stops syncing so edits are never forced.
  const [edited, setEdited] = useState<boolean>(false);

  const suggestion = useMemo(() => suggestNextSprintName(sprints), [sprints]);

  useEffect(() => {
    if (open && !edited) setName(suggestion);
  }, [open, suggestion, edited]);

  const toggleOpen = (): void => {
    if (!open) {
      setEdited(false);
      setName(suggestion);
    }
    setOpen(!open);
  };

  const valid = name.trim() !== '' && startDate !== '';

  const handleCreate = (): void => {
    if (!valid) return;
    onCreate({ name: name.trim(), startDate, lengthDays });
    setName('');
    setStartDate('');
    setLengthDays(14);
    setEdited(false);
    setOpen(false);
  };

  return (
    <div className="rounded-2xl bg-blue-500/[0.07] dark:bg-blue-500/10 border border-blue-400/25 p-4">
      <button
        type="button"
        onClick={toggleOpen}
        className="w-full flex items-center justify-between gap-2 text-sm font-semibold text-blue-700 dark:text-blue-300"
      >
        <span className="flex items-center gap-1.5">
          <Plus className="w-4 h-4" /> New Sprint
        </span>
        <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">{open ? 'Hide' : 'Show'}</span>
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          <div>
            <label htmlFor="create-sprint-name" className="block text-xs font-semibold mb-1">Name</label>
            <input
              id="create-sprint-name"
              type="text"
              value={name}
              onChange={e => { setName(e.target.value); setEdited(true); }}
              placeholder="Sprint name"
              className={TEXT_FIELD}
            />
          </div>
          <div>
            <label id="create-sprint-start-label" htmlFor="create-sprint-start" className="block text-xs font-semibold mb-1">Start Date</label>
            <Calendar id="create-sprint-start" labelledBy="create-sprint-start-label" value={startDate} onChange={setStartDate} className={CALENDAR_FIELD} />
          </div>
          <div>
            <label id="create-sprint-length-label" className="block text-xs font-semibold mb-1">Sprint Length</label>
            <LengthPresets value={lengthDays} onChange={setLengthDays} groupLabelId="create-sprint-length-label" />
          </div>
          <div className="flex items-center justify-end">
            <button
              type="button"
              disabled={!valid}
              onClick={handleCreate}
              className="px-5 py-2 rounded-full text-xs font-semibold bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white disabled:opacity-40 disabled:cursor-not-allowed"
            >
              Create Sprint
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function SprintSettingsModal({ sprints, tasks, onClose, onSave, onCreate, onActivate, onCloseSprint, onRolloverSprint, onNothingToMove }: SprintSettingsModalProps) {
  const { can } = usePermissions();
  const canManage = can('sprints.manage');

  const [pendingClose, setPendingClose] = useState<SprintConfig | null>(null);
  const [recurringOpen, setRecurringOpen] = useState<boolean>(false);
  const [rollover, setRollover] = useState<string>('Backlog');
  const [pendingRollover, setPendingRollover] = useState<SprintConfig | null>(null);
  const [rolloverTarget, setRolloverTarget] = useState<string>('');

  const openSprints = sprints.filter(s => statusOf(s) !== 'closed');
  const rolloverOptions =
    pendingClose === null
      ? []
      : [
          ...openSprints
            .filter(s => s.id !== pendingClose.id)
            .map(s => ({ value: s.id, label: `${s.name} (${STATUS_LABEL[statusOf(s)]})` })),
          { value: 'Backlog', label: 'Move to Backlog' }
        ];

  const handleRequestClose = (sprint: SprintConfig): void => {
    const firstOpen = openSprints.find(s => s.id !== sprint.id);
    setRollover(firstOpen ? firstOpen.id : 'Backlog');
    setPendingClose(sprint);
  };

  const handleConfirmClose = (): void => {
    if (!pendingClose) return;
    onCloseSprint(pendingClose.id, rollover === 'Backlog' ? undefined : rollover);
    setPendingClose(null);
  };

  // Unfinished (status != 'done') tasks currently in each sprint, mirroring
  // the backend rollover filter (tasks store the stable sprint id).
  const unfinishedCountFor = (sprintId: string): number =>
    tasks.filter(t => t.sprint === sprintId && t.status !== 'done').length;

  const rolloverTargetsFor = (sprintId: string): SprintConfig[] =>
    openSprints.filter(s => s.id !== sprintId);

  // Default target: the next sprint in list order after the source, else the
  // first other open sprint ('' when no valid target exists).
  const defaultTargetFor = (sprintId: string): string => {
    const idx = sprints.findIndex(s => s.id === sprintId);
    const after = idx >= 0 ? sprints.slice(idx + 1) : [];
    const next = after.find(s => s.id !== sprintId && statusOf(s) !== 'closed');
    if (next) return next.id;
    return rolloverTargetsFor(sprintId)[0]?.id ?? '';
  };

  const rolloverTargetOptions =
    pendingRollover === null
      ? []
      : rolloverTargetsFor(pendingRollover.id).map(s => ({
          value: s.id,
          label: `${s.name} (${STATUS_LABEL[statusOf(s)]})`
        }));

  const pendingRolloverTargetName =
    sprints.find(s => s.id === rolloverTarget)?.name ?? rolloverTarget;
  const pendingRolloverCount =
    pendingRollover === null ? 0 : unfinishedCountFor(pendingRollover.id);

  const handleRequestRollover = (sprint: SprintConfig): void => {
    if (unfinishedCountFor(sprint.id) === 0) {
      onNothingToMove();
      return;
    }
    const def = defaultTargetFor(sprint.id);
    if (!def) return;
    setRolloverTarget(def);
    setPendingRollover(sprint);
  };

  const handleConfirmRollover = (): void => {
    if (!pendingRollover || !rolloverTarget) return;
    onRolloverSprint(pendingRollover.id, rolloverTarget);
    setPendingRollover(null);
  };

  return (
    <Modal
      onClose={onClose}
      labelledBy="sprint-settings-title"
      closeButtonClassName="w-8 h-8 rounded-full hover:bg-white/60 dark:hover:bg-white/10 flex items-center justify-center"
      title={
        <div className="flex items-center gap-2">
          <EyebrowBadge shrink={false}>SPRINTS</EyebrowBadge>
          <h3 id="sprint-settings-title" className="text-base font-semibold">Sprint Settings</h3>
        </div>
      }
      footer={
        <div className="pt-3 border-t border-slate-900/10 dark:border-white/10 flex items-center justify-end gap-2">
          <button type="button" onClick={onClose} className={`px-4 py-2 rounded-full text-xs font-semibold ${GLASS_PILL}`}>
            Close
          </button>
        </div>
      }
      after={
        <>
          {recurringOpen && <RecurringModal onClose={() => setRecurringOpen(false)} />}
          <ConfirmDialog
            open={pendingRollover !== null}
            title={pendingRollover ? `Move unfinished to ${pendingRolloverTargetName}?` : 'Move unfinished?'}
            message={
              pendingRollover
                ? `Move ${pendingRolloverCount} unfinished ${pendingRolloverCount === 1 ? 'task' : 'tasks'} from ${pendingRollover.name} to ${pendingRolloverTargetName}?`
                : ''
            }
            confirmLabel="Move tasks"
            onConfirm={handleConfirmRollover}
            onCancel={() => setPendingRollover(null)}
          >
            <div>
              <label id="rollover-target-label" htmlFor="rollover-target" className="block text-xs font-semibold mb-1">Target sprint</label>
              <Dropdown
                id="rollover-target"
                labelledBy="rollover-target-label"
                value={rolloverTarget}
                onChange={setRolloverTarget}
                options={rolloverTargetOptions}
                className="inline-flex w-full pointer-coarse:min-h-[44px] items-center justify-between gap-2 rounded-2xl px-3 py-2 text-base md:text-xs bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] outline-none field-text"
              />
            </div>
          </ConfirmDialog>

          <ConfirmDialog
            open={pendingClose !== null}
            title={pendingClose ? `Close ${pendingClose.name}?` : 'Close sprint?'}
            message={
              pendingClose
                ? `Closing ${pendingClose.name} moves its open tasks to the selected destination. This cannot be undone.`
                : ''
            }
            confirmLabel="Close Sprint"
            danger
            onConfirm={handleConfirmClose}
            onCancel={() => setPendingClose(null)}
          >
            <div>
              <label id="close-rollover-label" htmlFor="close-rollover" className="block text-xs font-semibold mb-1">Move open tasks to</label>
              <Dropdown
                id="close-rollover"
                labelledBy="close-rollover-label"
                value={rollover}
                onChange={setRollover}
                options={rolloverOptions}
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-xs bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] outline-none field-text"
              />
            </div>
          </ConfirmDialog>
        </>
      }
    >
      {!canManage && (
        <div className="rounded-2xl bg-amber-500/10 border border-amber-400/30 px-4 py-3 text-xs text-amber-800 dark:text-amber-200">
          Sprint management requires admin or lead access. You have read-only access.
        </div>
      )}
      {canManage && <CreateSprintForm sprints={sprints} onCreate={onCreate} />}
      <div className="rounded-2xl bg-violet-500/[0.07] dark:bg-violet-500/10 border border-violet-400/25 p-4 flex items-center justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-violet-800 dark:text-violet-200">Recurring tasks</p>
          <p className="text-[11px] text-slate-600 dark:text-slate-400">
            Weekly, biweekly, or monthly templates that spawn into the active sprint.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setRecurringOpen(true)}
          className="px-4 py-2 rounded-full text-xs font-semibold text-violet-700 dark:text-violet-300 hover:bg-violet-500/10 border border-violet-400/25 pointer-coarse:min-h-[44px]"
        >
          Manage templates
        </button>
      </div>
      {sprints.length === 0 ? (
        <EmptyState as="div">No sprints configured yet.</EmptyState>
      ) : (
        sprints.map(s => (
          <SprintRow
            key={s.id}
            sprint={s}
            canManage={canManage}
            unfinishedCount={unfinishedCountFor(s.id)}
            hasRolloverTarget={rolloverTargetsFor(s.id).length > 0}
            onSave={onSave}
            onActivate={onActivate}
            onRequestClose={handleRequestClose}
            onRequestRollover={handleRequestRollover}
          />
        ))
      )}
    </Modal>
  );
}
