import { useMemo, useState } from 'react';
import Dropdown from '../components/Dropdown';
import GlassTooltip from '../components/GlassTooltip';
import AssigneeCluster, { assigneeNames } from '../components/AssigneeCluster';
import TagPills from '../components/TagPills';
import type { Task, TaskStatus, TeamMember, SprintConfig } from '../types';
import { GLASS_PANEL, GLASS_PILL, PRIORITY_META, STATUS_COLUMNS } from '../constants';
import { getDueMeta } from '../utils/format';
import { resolveSprintName } from '../utils/sprint';
import { dropPositionFromEvent, rankNeighbors, rankSort, type DropPosition } from '../utils/rank';

interface BacklogViewProps {
  tasks: Task[];
  team: TeamMember[];
  sprints: SprintConfig[];
  onOpenTask: (task: Task | null, defaultStatus: TaskStatus) => void;
  onOpenDetails: (task: Task) => void;
  onMoveTaskStatus: (taskId: string, status: TaskStatus) => void;
  onPromoteTask: (taskId: string) => void;
  onReorderTask: (taskId: string, beforeId: string | null, afterId: string | null) => void;
}

export default function BacklogView({ tasks, sprints, onOpenTask, onOpenDetails, onMoveTaskStatus, onPromoteTask, onReorderTask }: BacklogViewProps) {
  const [backlogSort, setBacklogSort] = useState<string>('manual');
  const [draggedTaskId, setDraggedTaskId] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<{ rowId: string; pos: DropPosition } | null>(null);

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
                <th className="py-3.5 px-5">Task (What)</th>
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
                <tr><td colSpan={7} className="py-12 text-center text-slate-500 dark:text-slate-400">No tasks match your current filters.</td></tr>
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
                    <td className="py-3.5 px-5 max-w-xs">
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
    </div>
  );
}
