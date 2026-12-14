import { useMemo, useState } from 'react';
import Dropdown from '../components/Dropdown';
import GlassTooltip from '../components/GlassTooltip';
import AssigneeCluster, { assigneeNames } from '../components/AssigneeCluster';
import TagPills from '../components/TagPills';
import type { Task, TaskPriority, TaskStatus, TeamMember, SprintConfig } from '../types';
import { GLASS_PANEL, GLASS_PILL, PRIORITY_META, STATUS_COLUMNS } from '../constants';
import { getDueMeta } from '../utils/format';
import { getToken, parseErrorMessage } from '../api';
import { resolveSprintName } from '../utils/sprint';
import { canPullTaskToActive, getActiveSprint } from '../utils/pullToActive';
import ConfirmDialog from '../components/ConfirmDialog';
import { usePermissions } from '../auth/usePermissions';
import { dropPositionFromEvent, rankNeighbors, rankSort, type DropPosition } from '../utils/rank';

// P2 bulk ops (local to this view — BoardApp/api.ts untouched per conflict
// rules, so the POST helper lives here and success refreshes via reload).
type BulkOp = 'set_status' | 'move_sprint' | 'set_priority' | 'set_assignees';

const BULK_OPS: Array<{ id: BulkOp; label: string }> = [
  { id: 'set_status', label: 'Status' },
  { id: 'move_sprint', label: 'Sprint' },
  { id: 'set_priority', label: 'Priority' },
  { id: 'set_assignees', label: 'Assignees' },
];

const BULK_API_BASE: string = import.meta.env.VITE_API_URL || '/api';

async function postBulk(body: Record<string, unknown>): Promise<{ applied_ids: string[]; count: number }> {
  const token = getToken();
  const res = await fetch(`${BULK_API_BASE}/tasks/bulk`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(parseErrorMessage(res.status, text).message);
  }
  return res.json() as Promise<{ applied_ids: string[]; count: number }>;
}

interface BacklogViewProps {
  tasks: Task[];
  team: TeamMember[];
  sprints: SprintConfig[];
  onOpenTask: (task: Task | null, defaultStatus: TaskStatus) => void;
  onOpenDetails: (task: Task) => void;
  onMoveTaskStatus: (taskId: string, status: TaskStatus) => void;
  onPromoteTask: (taskId: string) => void;
  onMoveTaskSprint: (taskId: string, targetSprintId: string) => void;
  onMoveTasksSprint: (taskIds: string[], targetSprintId: string) => void;
  onReorderTask: (taskId: string, beforeId: string | null, afterId: string | null) => void;
  /** Refresh tasks slice after a bulk apply (BoardApp wires refreshTasks). */
  onBulkApplied?: () => void;
}

export default function BacklogView({ tasks, team, sprints, onOpenTask, onOpenDetails, onMoveTaskStatus, onPromoteTask, onMoveTaskSprint, onMoveTasksSprint, onReorderTask, onBulkApplied }: BacklogViewProps) {
  const [backlogSort, setBacklogSort] = useState<string>('manual');
  const [draggedTaskId, setDraggedTaskId] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<{ rowId: string; pos: DropPosition } | null>(null);

  // P2 bulk multi-select (visible tasks only).
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOp, setBulkOp] = useState<BulkOp>('set_status');
  const [bulkStatus, setBulkStatus] = useState<TaskStatus>('done');
  const [bulkSprint, setBulkSprint] = useState<string>('');
  const [bulkPriority, setBulkPriority] = useState<TaskPriority>('medium');
  const [bulkMember, setBulkMember] = useState<string>('');
  const [bulkBusy, setBulkBusy] = useState<boolean>(false);
  const [bulkError, setBulkError] = useState<string | null>(null);

  const { can } = usePermissions();
  const canEdit = can('tasks.edit');
  const activeSprint = getActiveSprint(sprints);
  const [confirmBulkPull, setConfirmBulkPull] = useState<boolean>(false);

  const pullable = useMemo(
    () => (activeSprint ? tasks.filter(t => canPullTaskToActive(t, sprints)) : []),
    [tasks, sprints, activeSprint],
  );

  // No busy state: matches the existing 'Pull to Sprint' button (fire-and-toast).
  // The parent useBoard handler toasts success/failure and the row re-renders
  // on local apply, so the button disappears from moved rows by itself.
  const pullOne = (id: string): void => {
    if (!activeSprint) return;
    onMoveTaskSprint(id, activeSprint.id);
  };

  const visibleIds = tasks.map(t => t.id);
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every(id => selected.has(id));

  const toggleSelected = (id: string): void => {
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleSelectAllVisible = (): void => {
    setSelected(allVisibleSelected ? new Set() : new Set(visibleIds));
  };

  const clearBulk = (): void => {
    setSelected(new Set());
    setBulkError(null);
  };

  const applyBulk = async (): Promise<void> => {
    const ids = visibleIds.filter(id => selected.has(id));
    if (ids.length === 0 || bulkBusy) return;
    if (ids.length > 100) {
      setBulkError('Select at most 100 tasks per bulk operation');
      return;
    }
    const body: Record<string, unknown> = { task_ids: ids, op: bulkOp };
    if (bulkOp === 'set_status') body.status = bulkStatus;
    else if (bulkOp === 'move_sprint') {
      if (bulkSprint.trim() === '') {
        setBulkError('Choose a sprint');
        return;
      }
      body.sprint = bulkSprint.trim();
    }
    else if (bulkOp === 'set_priority') body.priority = bulkPriority;
    else {
      if (bulkMember === '') {
        setBulkError('Choose a team member');
        return;
      }
      body.assignees = [{ type: 'member', id: bulkMember }];
    }
    setBulkBusy(true);
    setBulkError(null);
    try {
      await postBulk(body);
      // Targeted refresh via the board's tasks slice (fail-soft); full
      // reload only when the parent didn't wire onBulkApplied.
      setSelected(new Set());
      if (onBulkApplied) onBulkApplied();
      else window.location.reload();
    } catch (e) {
      // Fail-soft: keep the selection, surface the message in the bar.
      setBulkError(e instanceof Error ? e.message : 'Bulk update failed');
    } finally {
      setBulkBusy(false);
    }
  };

  const resetDrag = (): void => {
    setDraggedTaskId(null);
    setDropTarget(null);
  };

  const manualMode = backlogSort === 'manual';

  const sortedBacklog = useMemo(() => {
    const statusOrder = { in_progress: 1, in_review: 2, todo: 3, backlog: 4, done: 5 };
    // Manual (default): server rank order; toSorted is stable so it
    // keeps the backend's rank-NULLS-LAST + rowid order on ties.
    if (backlogSort === 'manual') return tasks.toSorted(rankSort);
    return tasks.toSorted((a, b) => {
      if (backlogSort === 'priority') return PRIORITY_META[b.priority].weight - PRIORITY_META[a.priority].weight;
      if (backlogSort === 'due') return (a.dueDate || '9999').localeCompare(b.dueDate || '9999');
      if (backlogSort === 'status') return (statusOrder[a.status] || 9) - (statusOrder[b.status] || 9);
      if (backlogSort === 'points') return Number(b.points || 0) - Number(a.points || 0);
      return 0;
    });
  }, [tasks, backlogSort]);

  // Shared drop: compute same-bucket neighbors from the displayed order.
  const dropOnRow = (targetId: string, pos: DropPosition, dataId: string): void => {
    const mover = tasks.find(t => t.id === dataId);
    resetDrag();
    if (!dataId || !mover || dataId === targetId) return;
    const { beforeId, afterId } = rankNeighbors(sortedBacklog, mover, targetId, pos);
    onReorderTask(dataId, beforeId, afterId);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Backlog &amp; Team Schedule</h2>
          <p className="text-xs text-slate-600 dark:text-slate-400">Management overview of who owns what, when it is due, priority, and sprint status{manualMode ? ' — drag rows to reorder, order persists' : ''}</p>
        </div>
        <div className="flex items-center gap-2">
          {activeSprint !== null && pullable.length > 0 && (
            <GlassTooltip label={canEdit ? `Move ${pullable.length} overdue unfinished ${pullable.length === 1 ? 'task' : 'tasks'} to ${activeSprint.name}` : 'Requires editor role'}>
              <button
                type="button"
                data-testid="pull-overdue-bulk"
                onClick={() => setConfirmBulkPull(true)}
                disabled={!canEdit}
                title={canEdit ? `Move ${pullable.length} overdue unfinished ${pullable.length === 1 ? 'task' : 'tasks'} to ${activeSprint.name}` : 'Requires editor role'}
                className="px-3.5 py-1.5 rounded-full text-xs font-semibold bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap"
              >
                Pull {pullable.length} overdue → {activeSprint.name}
              </button>
            </GlassTooltip>
          )}
          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600 dark:text-slate-400 cursor-pointer select-none">
            <input
              type="checkbox"
              data-testid="bulk-select-all"
              checked={allVisibleSelected}
              onChange={toggleSelectAllVisible}
              disabled={visibleIds.length === 0}
              aria-label="Select all visible tasks"
              className="w-4 h-4 rounded accent-blue-600"
            />
            Select all
          </label>
          <label htmlFor="backlog-sort" className="text-xs font-medium text-slate-600 dark:text-slate-400">Sort by:</label>
          <div className="shrink-0 min-w-52">
            <Dropdown
              id="backlog-sort"
              value={backlogSort}
              onChange={setBacklogSort}
              options={[
                { value: 'manual', label: 'Manual order (drag to reorder)' },
                { value: 'priority', label: 'Priority (Highest first)' },
                { value: 'due', label: 'Due Date (Soonest first)' },
                { value: 'status', label: 'Status Workflow' },
                { value: 'points', label: 'Story Points' }
              ]}
              className={`inline-flex w-full items-center justify-between gap-2 rounded-full px-3.5 py-1.5 text-xs font-semibold ${GLASS_PILL}`}
            />
          </div>
        </div>
      </div>

      <div className={`lg-enter lg-delay-1 rounded-[32px] overflow-hidden ${GLASS_PANEL}`}>
        <div className="overflow-x-auto scroll-slim hidden md:block">
          <table className="w-full text-left border-collapse min-w-[760px]">
            <thead>
              <tr className="border-b border-slate-900/10 dark:border-white/10 bg-white/40 dark:bg-white/[0.04] text-[11px] font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-400">
                <th className="py-3.5 pl-5 pr-1 w-10"><span className="sr-only">Select</span></th>
                <th className="py-3.5 px-3">Task (What)</th>
                <th className="py-3.5 px-3">Assignee (Who)</th>
                <th className="py-3.5 px-3">Due Date (When)</th>
                <th className="py-3.5 px-3">Priority</th>
                <th className="py-3.5 px-3">Status</th>
                <th className="py-3.5 px-3">Sprint / Pts</th>
                <th className="py-3.5 px-5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-900/[0.06] dark:divide-white/[0.07] text-xs">
              {sortedBacklog.length === 0 ? (
                <tr><td colSpan={8} className="py-12 text-center text-slate-500 dark:text-slate-400">No tasks match your current filters.</td></tr>
              ) : sortedBacklog.map(t => {
                const p = PRIORITY_META[t.priority];
                const due = getDueMeta(t.dueDate, t.status);
                const col = STATUS_COLUMNS.find(c => c.id === t.status) || STATUS_COLUMNS[0];
                const names = assigneeNames(t.assignees);
                const indicator = manualMode && dropTarget && dropTarget.rowId === t.id && draggedTaskId !== t.id ? dropTarget.pos : null;
                return (
                  <tr
                    key={t.id}
                    draggable={manualMode}
                    onDragStart={e => { if (!manualMode) return; setDraggedTaskId(t.id); e.dataTransfer.setData('text/plain', t.id); }}
                    onDragEnd={resetDrag}
                    onDragOver={e => {
                      if (!manualMode) return;
                      e.preventDefault();
                      const rect = e.currentTarget.getBoundingClientRect();
                      setDropTarget({ rowId: t.id, pos: dropPositionFromEvent(e, rect) });
                    }}
                    onDrop={e => {
                      if (!manualMode) return;
                      e.preventDefault();
                      const id = draggedTaskId || e.dataTransfer.getData('text/plain');
                      const rect = e.currentTarget.getBoundingClientRect();
                      dropOnRow(t.id, dropPositionFromEvent(e, rect), id);
                    }}
                    className={`hover:bg-white/50 dark:hover:bg-white/[0.06] transition-colors ${manualMode ? 'cursor-grab active:cursor-grabbing' : ''} ${draggedTaskId === t.id ? 'opacity-45' : ''} ${indicator === 'before' ? 'shadow-[inset_0_2px_0_0_rgba(59,130,246,0.7)]' : ''} ${indicator === 'after' ? 'shadow-[inset_0_-2px_0_0_rgba(59,130,246,0.7)]' : ''}`}
                  >
                    <td className="py-3.5 pl-5 pr-1">
                      <input
                        type="checkbox"
                        data-testid={`bulk-checkbox-${t.id}`}
                        checked={selected.has(t.id)}
                        onChange={() => toggleSelected(t.id)}
                        onClick={e => e.stopPropagation()}
                        aria-label={`Select ${t.id} for bulk update`}
                        className="w-4 h-4 rounded accent-blue-600"
                      />
                    </td>
                    <td className="py-3.5 px-3 max-w-xs">
                      <button type="button" onClick={() => onOpenDetails(t)} className="group w-full text-left">
                        <div className="flex items-center gap-2 mb-0.5">
                          <span className="text-[10px] font-bold text-slate-500">{t.id}</span>
                          <TagPills tags={t.tags} />
                        </div>
                        <p className="font-semibold group-hover:text-blue-600 dark:group-hover:text-blue-300 truncate">{t.title}</p>
                      </button>
                    </td>
                    <td className="py-3.5 px-3">
                      <div className="flex items-center gap-2 min-w-0 max-w-56">
                        <AssigneeCluster assignees={t.assignees} size="sm" />
                        {names !== '' && <span className="font-medium truncate">{names}</span>}
                      </div>
                    </td>
                    <td className={`py-3.5 px-3 whitespace-nowrap ${due.cls}`}>{due.text}</td>
                    <td className="py-3.5 px-3 whitespace-nowrap">
                      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-semibold border ${p.pill}`}>{p.label}</span>
                    </td>
                    <td className="py-3.5 px-3 whitespace-nowrap">
                      <Dropdown
                        value={t.status}
                        onChange={(v) => onMoveTaskStatus(t.id, v as TaskStatus)}
                        options={STATUS_COLUMNS.map(s => ({ value: s.id, label: s.label }))}
                        className={`inline-flex w-full items-center justify-between gap-2 rounded-full px-2.5 py-1 text-[11px] font-semibold cursor-pointer ${col.badge}`}
                      />
                    </td>
                    <td className="py-3.5 px-3 whitespace-nowrap">
                      <span className="font-semibold">{resolveSprintName(sprints, t.sprint)}</span>
                      <GlassTooltip label="Story point estimate">
                        <span className="text-slate-500 dark:text-slate-400 ml-1">· {t.points} pts</span>
                      </GlassTooltip>
                      {(t.subtasks ?? []).length > 0 && (
                        <span className="text-slate-500 dark:text-slate-400 ml-1">· {(t.subtasks ?? []).length} subtasks ({(t.subtasks ?? []).filter(s => s.status === 'done').length} done)</span>
                      )}
                    </td>
                    <td className="py-3.5 px-5 whitespace-nowrap text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {t.status === 'backlog' && (
                          <GlassTooltip label="Pull into sprint">
                            <button type="button" onClick={() => onPromoteTask(t.id)} className="px-3 py-1 rounded-full text-[11px] font-semibold bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-400/30">
                              Pull to Sprint
                            </button>
                          </GlassTooltip>
                        )}
                        {activeSprint !== null && canPullTaskToActive(t, sprints) && (
                          <GlassTooltip label={canEdit ? `Move to ${activeSprint.name} (active sprint)` : 'Requires editor role'}>
                            <button
                              type="button"
                              data-testid={`pull-active-${t.id}`}
                              onClick={() => pullOne(t.id)}
                              disabled={!canEdit}
                              title={canEdit ? `Move to ${activeSprint.name} (active sprint)` : 'Requires editor role'}
                              className="px-3 py-1 rounded-full text-[11px] font-semibold bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-400/30 disabled:opacity-50 disabled:cursor-not-allowed max-w-36 truncate"
                            >
                              Pull to {activeSprint.name}
                            </button>
                          </GlassTooltip>
                        )}
                        <GlassTooltip label="Edit this task">
                          <button type="button" onClick={() => onOpenTask(t, t.status)} className={`px-3 py-1 rounded-full text-[11px] font-semibold ${GLASS_PILL}`}>
                            Edit
                          </button>
                        </GlassTooltip>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {/* Mobile card layout (below md): same data + actions as the table, no sideways scroll.
            Edit / Pull-to-Sprint are full-width 44px-min buttons, always in-viewport. */}
        <div className="md:hidden divide-y divide-slate-900/[0.06] dark:divide-white/[0.07]">
          {sortedBacklog.length === 0 ? (
            <p className="py-12 px-5 text-center text-xs text-slate-500 dark:text-slate-400">No tasks match your current filters.</p>
          ) : sortedBacklog.map(t => {
            const p = PRIORITY_META[t.priority];
            const due = getDueMeta(t.dueDate, t.status);
            const col = STATUS_COLUMNS.find(c => c.id === t.status) || STATUS_COLUMNS[0];
            const names = assigneeNames(t.assignees);
            const indicator = manualMode && dropTarget && dropTarget.rowId === t.id && draggedTaskId !== t.id ? dropTarget.pos : null;
            return (
              <article
                key={t.id}
                data-m2-card
                draggable={manualMode}
                onDragStart={e => { if (!manualMode) return; setDraggedTaskId(t.id); e.dataTransfer.setData('text/plain', t.id); }}
                onDragEnd={resetDrag}
                onDragOver={e => {
                  if (!manualMode) return;
                  e.preventDefault();
                  const rect = e.currentTarget.getBoundingClientRect();
                  setDropTarget({ rowId: t.id, pos: dropPositionFromEvent(e, rect) });
                }}
                onDrop={e => {
                  if (!manualMode) return;
                  e.preventDefault();
                  const id = draggedTaskId || e.dataTransfer.getData('text/plain');
                  const rect = e.currentTarget.getBoundingClientRect();
                  dropOnRow(t.id, dropPositionFromEvent(e, rect), id);
                }}
                className={`p-4 space-y-2.5 ${draggedTaskId === t.id ? 'opacity-45' : ''} ${indicator === 'before' ? 'shadow-[inset_0_2px_0_0_rgba(59,130,246,0.7)]' : ''} ${indicator === 'after' ? 'shadow-[inset_0_-2px_0_0_rgba(59,130,246,0.7)]' : ''}`}
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                  <input
                    type="checkbox"
                    data-testid={`bulk-checkbox-m-${t.id}`}
                    checked={selected.has(t.id)}
                    onChange={() => toggleSelected(t.id)}
                    onClick={e => e.stopPropagation()}
                    aria-label={`Select ${t.id} for bulk update`}
                    className="w-4 h-4 rounded accent-blue-600"
                  />
                  <span className="text-[10px] font-bold text-slate-500">{t.id}</span>
                  <TagPills tags={t.tags} />
                  <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-semibold border ${p.pill}`}>{p.label}</span>
                  <span className={`ml-auto text-[11px] font-medium whitespace-nowrap ${due.cls}`}>{due.text}</span>
                </div>
                <button type="button" onClick={() => onOpenDetails(t)} className="group w-full text-left">
                  <p className="text-sm font-semibold leading-snug break-words group-hover:text-blue-600 dark:group-hover:text-blue-300">{t.title}</p>
                </button>
                <div className="flex items-center gap-2 min-w-0">
                  <AssigneeCluster assignees={t.assignees} size="sm" />
                  {names !== '' && <span className="text-xs font-medium truncate">{names}</span>}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Dropdown
                    value={t.status}
                    onChange={(v) => onMoveTaskStatus(t.id, v as TaskStatus)}
                    options={STATUS_COLUMNS.map(s => ({ value: s.id, label: s.label }))}
                    className={`inline-flex items-center justify-between gap-2 rounded-full px-2.5 py-1 text-[11px] font-semibold cursor-pointer ${col.badge}`}
                  />
                  <span className="text-xs whitespace-nowrap">
                    <span className="font-semibold">{resolveSprintName(sprints, t.sprint)}</span>
                    <GlassTooltip label="Story point estimate">
                      <span className="text-slate-500 dark:text-slate-400 ml-1">· {t.points} pts</span>
                    </GlassTooltip>
                    {(t.subtasks ?? []).length > 0 && (
                      <span className="text-slate-500 dark:text-slate-400 ml-1">· {(t.subtasks ?? []).length} subtasks ({(t.subtasks ?? []).filter(s => s.status === 'done').length} done)</span>
                    )}
                  </span>
                </div>
                <div className="flex items-center gap-2 pt-1">
                  {t.status === 'backlog' && (
                    <GlassTooltip label="Pull into sprint" className="inline-flex flex-1">
                      <button type="button" onClick={() => onPromoteTask(t.id)} className="w-full min-h-[44px] inline-flex items-center justify-center px-4 rounded-full text-xs font-semibold bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-400/30">
                        Pull to Sprint
                      </button>
                    </GlassTooltip>
                  )}
                  {activeSprint !== null && canPullTaskToActive(t, sprints) && (
                    <GlassTooltip label={canEdit ? `Move to ${activeSprint.name} (active sprint)` : 'Requires editor role'} className="inline-flex flex-1">
                      <button
                        type="button"
                        data-testid={`pull-active-m-${t.id}`}
                        onClick={() => pullOne(t.id)}
                        disabled={!canEdit}
                        title={canEdit ? `Move to ${activeSprint.name} (active sprint)` : 'Requires editor role'}
                        className="w-full min-h-[44px] inline-flex items-center justify-center px-4 rounded-full text-xs font-semibold bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-400/30 disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        Pull to {activeSprint.name}
                      </button>
                    </GlassTooltip>
                  )}
                  <GlassTooltip label="Edit this task" className="inline-flex flex-1">
                    <button type="button" onClick={() => onOpenTask(t, t.status)} className={`w-full min-h-[44px] inline-flex items-center justify-center px-4 rounded-full text-xs font-semibold ${GLASS_PILL}`}>
                      Edit
                    </button>
                  </GlassTooltip>
                </div>
              </article>
            );
          })}
        </div>
      </div>

      {selected.size > 0 && (
        <div
          data-testid="bulk-bar"
          className="fixed bottom-4 left-1/2 -translate-x-1/2 z-40 flex flex-wrap items-center gap-2 px-4 py-2.5 rounded-2xl bg-white/90 dark:bg-slate-900/90 backdrop-blur-xl border border-white/80 dark:border-white/15 shadow-[0_16px_40px_rgba(15,23,42,0.18)]"
        >
          <span data-testid="bulk-count" className="text-xs font-semibold whitespace-nowrap">
            {selected.size} selected
          </span>
          <select
            data-testid="bulk-op"
            value={bulkOp}
            onChange={e => { setBulkOp(e.target.value as BulkOp); setBulkError(null); }}
            aria-label="Bulk operation"
            className="rounded-full px-3 py-1.5 text-xs font-medium bg-white/70 dark:bg-white/10 border border-slate-900/10 dark:border-white/15"
          >
            {BULK_OPS.map(o => (
              <option key={o.id} value={o.id}>{o.label}</option>
            ))}
          </select>
          {bulkOp === 'set_status' && (
            <select
              data-testid="bulk-value"
              value={bulkStatus}
              onChange={e => setBulkStatus(e.target.value as TaskStatus)}
              aria-label="Bulk status value"
              className="rounded-full px-3 py-1.5 text-xs font-medium bg-white/70 dark:bg-white/10 border border-slate-900/10 dark:border-white/15"
            >
              {STATUS_COLUMNS.map(s => (
                <option key={s.id} value={s.id}>{s.label}</option>
              ))}
            </select>
          )}
          {bulkOp === 'move_sprint' && (
            sprints.length > 0 ? (
              <select
                data-testid="bulk-value"
                value={bulkSprint}
                onChange={e => setBulkSprint(e.target.value)}
                aria-label="Bulk sprint value"
                className="rounded-full px-3 py-1.5 text-xs font-medium bg-white/70 dark:bg-white/10 border border-slate-900/10 dark:border-white/15 max-w-44"
              >
                <option value="">Choose sprint…</option>
                {sprints.map(s => (
                  <option key={s.id} value={s.name}>{s.name}</option>
                ))}
              </select>
            ) : (
              <input
                data-testid="bulk-value"
                type="text"
                value={bulkSprint}
                onChange={e => setBulkSprint(e.target.value)}
                placeholder="Sprint name"
                aria-label="Bulk sprint value"
                className="rounded-full px-3 py-1.5 text-xs font-medium bg-white/70 dark:bg-white/10 border border-slate-900/10 dark:border-white/15 w-32"
              />
            )
          )}
          {bulkOp === 'set_priority' && (
            <select
              data-testid="bulk-value"
              value={bulkPriority}
              onChange={e => setBulkPriority(e.target.value as TaskPriority)}
              aria-label="Bulk priority value"
              className="rounded-full px-3 py-1.5 text-xs font-medium bg-white/70 dark:bg-white/10 border border-slate-900/10 dark:border-white/15"
            >
              {(Object.keys(PRIORITY_META) as TaskPriority[]).map(k => (
                <option key={k} value={k}>{PRIORITY_META[k].label}</option>
              ))}
            </select>
          )}
          {bulkOp === 'set_assignees' && (
            <select
              data-testid="bulk-value"
              value={bulkMember}
              onChange={e => setBulkMember(e.target.value)}
              aria-label="Bulk assignee value"
              className="rounded-full px-3 py-1.5 text-xs font-medium bg-white/70 dark:bg-white/10 border border-slate-900/10 dark:border-white/15 max-w-44"
            >
              <option value="">Choose member…</option>
              {team.map(m => (
                <option key={m.id} value={m.id}>{m.name}</option>
              ))}
            </select>
          )}
          <button
            type="button"
            data-testid="bulk-apply"
            onClick={() => void applyBulk()}
            disabled={bulkBusy}
            className="px-4 py-1.5 rounded-full text-xs font-semibold bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {bulkBusy ? 'Applying…' : 'Apply'}
          </button>
          <button
            type="button"
            data-testid="bulk-clear"
            onClick={clearBulk}
            disabled={bulkBusy}
            className={`px-3 py-1.5 rounded-full text-xs font-semibold ${GLASS_PILL}`}
          >
            Clear
          </button>
          {bulkError !== null && (
            <span data-testid="bulk-error" role="alert" className="text-xs font-medium text-rose-600 dark:text-rose-300 max-w-64 truncate">
              {bulkError}
            </span>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirmBulkPull}
        title={activeSprint ? `Pull ${pullable.length} overdue into ${activeSprint.name}?` : 'Pull overdue?'}
        message={
          activeSprint
            ? `Move ${pullable.length} overdue ${pullable.length === 1 ? 'task' : 'tasks'} (In Progress / In Review) into ${activeSprint.name}? Status, points, and assignees are preserved.`
            : ''
        }
        confirmLabel="Pull tasks"
        onConfirm={() => {
          if (activeSprint) onMoveTasksSprint(pullable.map(t => t.id), activeSprint.id);
          setConfirmBulkPull(false);
        }}
        onCancel={() => setConfirmBulkPull(false)}
      />
    </div>
  );
}
