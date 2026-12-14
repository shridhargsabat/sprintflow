import type { SprintConfig, Task } from '../types';
import { getDueMeta } from './format';

/** The single date-converged active sprint, or null when none is active. */
export function getActiveSprint(sprints: SprintConfig[]): SprintConfig | null {
  return sprints.find((s) => s.status === 'active') ?? null;
}

/**
 * Overdue by the exact rule the UI renders: delegates to getDueMeta so the
 * button can never drift from the red '· Overdue' text (including malformed
 * dates and empty/TBD, which getDueMeta treats as not-overdue).
 */
export function isOverdueTask(task: Pick<Task, 'dueDate' | 'status'>, todayRef?: string): boolean {
  if (task.status === 'done') return false;
  if (!task.dueDate) return false;
  return getDueMeta(task.dueDate, task.status, todayRef).text.includes('· Overdue');
}

/**
 * Eligible for one-click pull into the active sprint: overdue in_progress /
 * in_review living outside the active sprint (compared by id AND name —
 * tasks store the stable id but old rows may carry the name).
 */
export function canPullTaskToActive(
  task: Pick<Task, 'dueDate' | 'status' | 'sprint'>,
  sprints: SprintConfig[],
  todayRef?: string,
): boolean {
  if (task.status !== 'in_progress' && task.status !== 'in_review') return false;
  if (!isOverdueTask(task, todayRef)) return false;
  const active = getActiveSprint(sprints);
  if (!active) return false;
  if (task.sprint === active.id) return false;
  if (task.sprint.toLowerCase() === active.name.toLowerCase()) return false;
  return true;
}
