import { useMemo } from 'react';
import { AlarmClock } from 'lucide-react';
import type { Task, TeamMember } from '../types';
import { GLASS_PANEL, GLASS_SUBCARD, todayISO } from '../constants';
import { getDueMeta } from '../utils/format';
import { useAuth } from '../auth/AuthContext';
import AssigneeCluster, { assigneeNames } from './AssigneeCluster';

export interface DueDigestProps {
  /** Tasks already scoped by the dashboard's sprint + other filters. */
  tasks: Task[];
  /** Sprint scope label shown in the widget header (e.g. "Sprint 14 · Active"). */
  scopeLabel: string;
  team: TeamMember[];
  onOpenDetails: (task: Task) => void;
}

/** Whole calendar days from runtime-today to iso (same local-midnight math as getDueMeta). */
function diffDaysFromToday(iso: string): number | null {
  if (!iso) return null;
  const today = new Date(todayISO() + 'T00:00:00');
  const due = new Date(iso + 'T00:00:00');
  if (Number.isNaN(due.getTime())) return null;
  return Math.round((due.getTime() - today.getTime()) / 86400000);
}

function sortMineFirst(list: Task[], isMine: (t: Task) => boolean): Task[] {
  return list.toSorted((a, b) => {
    const mine = Number(isMine(b)) - Number(isMine(a));
    if (mine !== 0) return mine;
    return (a.dueDate || '9999').localeCompare(b.dueDate || '9999');
  });
}

/**
 * "Needs attention" digest: overdue + due-in-next-3-days non-done tasks,
 * computed from the already-loaded tasks slice (no new API).
 */
export default function DueDigest({ tasks, scopeLabel, team, onOpenDetails }: DueDigestProps) {
  const { user } = useAuth();

  const isMine = useMemo(() => {
    const email = user?.email?.toLowerCase() ?? null;
    const uid = user ? String(user.id) : null;
    // Team members linked to the logged-in user also count as "mine".
    const linkedMemberIds = new Set(
      team
        .filter(m =>
          (uid !== null && m.userId !== null && m.userId !== undefined && String(m.userId) === uid) ||
          (email !== null && m.linkedUser?.email?.toLowerCase() === email))
        .map(m => String(m.id))
    );
    return (t: Task): boolean =>
      (t.assignees ?? []).some(a =>
        (uid !== null && a.type === 'user' && String(a.id) === uid) ||
        (email !== null && (a.email ?? '').toLowerCase() === email) ||
        (a.type === 'member' && linkedMemberIds.has(String(a.id))));
  }, [user, team]);

  const { overdue, dueSoon } = useMemo(() => {
    const open = tasks.filter(t => t.status !== 'done');
    const overdueList = open.filter(t => {
      const d = diffDaysFromToday(t.dueDate);
      return d !== null && d < 0;
    });
    const soonList = open.filter(t => {
      const d = diffDaysFromToday(t.dueDate);
      return d !== null && d >= 0 && d <= 2;
    });
    return {
      overdue: sortMineFirst(overdueList, isMine),
      dueSoon: sortMineFirst(soonList, isMine),
    };
  }, [tasks, isMine]);

  const renderRow = (t: Task) => {
    const due = getDueMeta(t.dueDate, t.status);
    const names = assigneeNames(t.assignees) || 'Unassigned';
    return (
      <button
        key={t.id}
        type="button"
        data-testid="due-digest-row"
        data-task-id={t.id}
        onClick={() => onOpenDetails(t)}
        className={`w-full text-left p-3 rounded-[20px] ${GLASS_SUBCARD}`}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <span className="text-[10px] font-bold text-slate-500 dark:text-slate-400">{t.id}</span>
            <p className="text-xs font-semibold truncate">{t.title}</p>
          </div>
          <span className={`text-[11px] shrink-0 ${due.cls}`}>{due.text}</span>
        </div>
        <div className="flex items-center gap-1.5 mt-1.5 min-w-0">
          <AssigneeCluster assignees={t.assignees} size="xs" />
          <span className="text-[11px] text-slate-600 dark:text-slate-400 truncate">{names}</span>
        </div>
      </button>
    );
  };

  const renderGroup = (title: string, list: Task[], testid: string) => (
    <div>
      <p data-testid={testid} className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2">
        {title} ({list.length})
      </p>
      {list.length === 0 ? (
        <p className="text-[11px] text-slate-400 italic mb-3">None</p>
      ) : (
        <div className="space-y-2 mb-3">{list.map(renderRow)}</div>
      )}
    </div>
  );

  const empty = overdue.length === 0 && dueSoon.length === 0;

  return (
    <div data-testid="due-digest" className={`lg-enter lg-card-hover rounded-[32px] p-5 flex flex-col ${GLASS_PANEL}`}>
      <div className="flex items-center justify-between gap-2 mb-4">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold tracking-tight">Needs attention</h3>
          <p className="text-[11px] text-slate-600 dark:text-slate-400 truncate">Overdue &amp; due in the next 3 days · {scopeLabel}</p>
        </div>
        <span className="w-9 h-9 rounded-full bg-rose-500/15 border border-rose-400/30 text-rose-600 dark:text-rose-300 flex items-center justify-center shrink-0">
          <AlarmClock className="w-4 h-4" />
        </span>
      </div>
      {empty ? (
        <p data-testid="due-digest-empty" className="py-6 text-center text-xs text-slate-400">
          All clear — nothing overdue or due in the next 3 days.
        </p>
      ) : (
        <div className="space-y-3 overflow-y-auto scroll-slim max-h-[320px] pr-1">
          {renderGroup('Overdue', overdue, 'due-digest-overdue')}
          {renderGroup('Due in the next 3 days', dueSoon, 'due-digest-soon')}
        </div>
      )}
    </div>
  );
}
