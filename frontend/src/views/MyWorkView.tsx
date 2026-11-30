import { useMemo } from 'react';
import { ClipboardList, SearchX, UserX } from 'lucide-react';
import AssigneeCluster from '../components/AssigneeCluster';
import GlassTooltip from '../components/GlassTooltip';
import TagPills from '../components/TagPills';
import { useAuth } from '../auth/AuthContext';
import type { Task, TaskAssignee, TaskStatus } from '../types';
import { GLASS_PILL, PRIORITY_META, STATUS_COLUMNS } from '../constants';
import { getDueMeta } from '../utils/format';
import { rankSort } from '../utils/rank';

interface MyWorkViewProps {
  /** Full already-loaded tasks slice — filtering is client-side, no new API. */
  tasks: Task[];
  /** FilterBar search text, reused so global search also narrows My Work. */
  searchQuery: string;
  onOpenDetails: (task: Task) => void;
}

/** My Work covers the active workflow only — backlog lives in its own view. */
const MY_WORK_STATUSES: TaskStatus[] = ['todo', 'in_progress', 'in_review', 'done'];

/**
 * A task is "mine" when any assignee matches the session user: user-type
 * assignees by id, any assignee kind by email (covers member assignees
 * carrying the user's email).
 */
export function taskAssignedToUser(t: Task, userId: string, userEmail: string): boolean {
  const assignees: TaskAssignee[] = t.assignees ?? [];
  return assignees.some(a => {
    if (a.type === 'user' && String(a.id) === userId) return true;
    const email = (a.email ?? '').trim().toLowerCase();
    return email !== '' && email === userEmail;
  });
}

/** Same haystack as BoardApp's FilterBar search, so results stay consistent. */
function taskMatchesSearch(t: Task, q: string): boolean {
  const query = q.trim().toLowerCase();
  if (!query) return true;
  const who = (t.assignees ?? []).map(a => `${a.name} ${a.email ?? ''}`).join(' ');
  const hay = [t.id, t.title, t.description, (t.tags ?? []).join(' '), who, t.sprint].join(' ').toLowerCase();
  return hay.includes(query);
}

export default function MyWorkView({ tasks, searchQuery, onOpenDetails }: MyWorkViewProps) {
  const { user } = useAuth();

  const myTasks = useMemo(() => {
    if (!user) return [];
    const uid = String(user.id);
    const email = (user.email ?? '').trim().toLowerCase();
    return tasks.filter(t => taskAssignedToUser(t, uid, email) && taskMatchesSearch(t, searchQuery));
  }, [tasks, searchQuery, user]);

  const totalPts = myTasks.reduce((s, t) => s + Number(t.points || 0), 0);

  // Unknown user (no session): hide the view gracefully instead of guessing.
  if (!user) {
    return (
      <div className="rounded-[32px] px-6 py-16 text-center bg-white/40 dark:bg-white/[0.04] border border-white/65 dark:border-white/[0.10] backdrop-blur-2xl">
        <UserX className="w-8 h-8 mx-auto mb-3 text-slate-400" />
        <h2 className="text-lg font-semibold tracking-tight">My Work</h2>
        <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
          Sign in to see the tasks assigned to you.
        </p>
      </div>
    );
  }

  if (myTasks.length === 0) {
    const searching = searchQuery.trim() !== '';
    return (
      <div>
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="text-lg font-semibold tracking-tight">My Work</h2>
            <p className="text-xs text-slate-600 dark:text-slate-400">Tasks assigned to {user.name}</p>
          </div>
          <span className={`px-3.5 py-1.5 rounded-full text-xs font-medium ${GLASS_PILL}`}>
            0 tasks · 0 story pts
          </span>
        </div>
        <div className="rounded-[32px] px-6 py-16 text-center bg-white/40 dark:bg-white/[0.04] border border-white/65 dark:border-white/[0.10] backdrop-blur-2xl">
          {searching ? (
            <SearchX className="w-8 h-8 mx-auto mb-3 text-slate-400" />
          ) : (
            <ClipboardList className="w-8 h-8 mx-auto mb-3 text-slate-400" />
          )}
          <p className="text-sm font-semibold">
            {searching ? 'No assigned tasks match your search.' : 'Nothing assigned to you yet.'}
          </p>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            {searching
              ? 'Try clearing the search in the filter bar.'
              : 'Tasks assigned to you will show up here, grouped by status.'}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">My Work</h2>
          <p className="text-xs text-slate-600 dark:text-slate-400">Tasks assigned to {user.name}, grouped by status</p>
        </div>
        <span className={`px-3.5 py-1.5 rounded-full text-xs font-medium ${GLASS_PILL}`}>
          {myTasks.length} tasks · {totalPts} story pts
        </span>
      </div>

      <div className="lg-enter grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 items-start">
        {MY_WORK_STATUSES.map((statusId, colIdx) => {
          const col = STATUS_COLUMNS.find(c => c.id === statusId) ?? STATUS_COLUMNS[0];
          const colTasks = myTasks.filter(t => t.status === statusId).sort(rankSort);
          const colPts = colTasks.reduce((s, t) => s + Number(t.points || 0), 0);
          return (
            <section
              key={statusId}
              aria-label={`${col.label} — my tasks`}
              style={{ animationDelay: `${colIdx * 60}ms` }}
              className="lg-enter rounded-[28px] p-3.5 flex flex-col gap-3 min-h-0 md:min-h-[200px] backdrop-blur-2xl backdrop-saturate-150 bg-white/40 dark:bg-white/[0.04] border border-white/65 dark:border-white/[0.10]"
            >
              <div className="flex items-center justify-between px-1.5 pt-0.5">
                <div className="flex items-center gap-2">
                  <span className={`w-2.5 h-2.5 rounded-full ${col.dot}`} />
                  <h3 className="text-xs font-semibold uppercase tracking-wider">{col.label}</h3>
                  <GlassTooltip label={`${colTasks.length} of your tasks in ${col.label}`}>
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${col.badge}`}>{colTasks.length}</span>
                  </GlassTooltip>
                </div>
                <GlassTooltip label={`${colPts} story points`}>
                  <span className="text-[10px] font-semibold text-slate-500 dark:text-slate-400">{colPts} pts</span>
                </GlassTooltip>
              </div>

              <div className="space-y-2.5 flex-1">
                {colTasks.length === 0 ? (
                  <div className="rounded-2xl border border-dashed border-slate-400/40 dark:border-white/15 py-4 md:py-6 px-3 text-center text-[11px] text-slate-500">
                    No tasks here
                  </div>
                ) : colTasks.map(t => {
                  const p = PRIORITY_META[t.priority];
                  const due = getDueMeta(t.dueDate, t.status);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => onOpenDetails(t)}
                      className="group w-full text-left rounded-[22px] p-3.5 bg-white/70 dark:bg-white/[0.08] backdrop-blur-xl border border-white/85 dark:border-white/[0.14] shadow-sm hover:-translate-y-0.5 transition-all"
                    >
                      <span className="flex items-center justify-between gap-2 mb-1.5">
                        <span className="text-[10px] font-bold text-slate-500">{t.id}</span>
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${p.pill}`}>{p.label}</span>
                      </span>
                      <span className="block text-xs font-semibold leading-snug mb-2 group-hover:text-blue-600 dark:group-hover:text-blue-300">
                        {t.title}
                      </span>
                      <span className="flex flex-wrap items-center gap-1.5 mb-2.5">
                        <TagPills tags={t.tags} />
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-slate-900/[0.06] dark:bg-white/10">{t.points} pts</span>
                      </span>
                      <span className="flex items-center justify-between gap-2 pt-2.5 border-t border-slate-900/[0.07] dark:border-white/10">
                        <AssigneeCluster assignees={t.assignees} size="xs" />
                        <span className={`text-[10px] shrink-0 ${due.cls}`}>{due.text}</span>
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
