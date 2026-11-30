import type { Task } from '../types';

export type DropPosition = 'before' | 'after';

/**
 * Manual-rank comparator: rank ascending, unranked (null) last.
 * Array.prototype.sort is stable, so ties keep server order — which is
 * rank NULLS LAST, rowid — matching the backend exactly.
 */
export function rankSort(a: Task, b: Task): number {
  return (a.rank ?? Infinity) - (b.rank ?? Infinity);
}

/**
 * Neighbor ids for a rank move, given the displayed order and a drop
 * target. Only same-bucket (sprint + status) peers are considered, so a
 * reorder never 422s on mixed-bucket lists (Kanban with sprint=all, or
 * the Backlog table) and never changes the mover's bucket.
 */
export function rankNeighbors(
  ordered: Task[],
  mover: Task,
  targetId: string,
  pos: DropPosition
): { beforeId: string | null; afterId: string | null } {
  const dropIdx = ordered.findIndex(t => t.id === targetId);
  const insertAt = pos === 'before' ? dropIdx : dropIdx + 1;
  const inBucket = (t: Task): boolean =>
    t.id !== mover.id && t.sprint === mover.sprint && t.status === mover.status;
  const before = ordered.slice(insertAt < 0 ? 0 : insertAt).find(inBucket) ?? null;
  // MWG-L5: bounded findLast instead of slice().reverse().find() — same
  // window, no throwaway reversed copy on every card drop.
  const after = ordered.slice(0, insertAt < 0 ? 0 : insertAt).findLast(inBucket) ?? null;
  return { beforeId: before?.id ?? null, afterId: after?.id ?? null };
}

/**
 * Card drop position from the pointer Y within the target element's box:
 * upper half = before, lower half = after.
 */
export function dropPositionFromEvent(e: { clientY: number }, rect: { top: number; height: number }): DropPosition {
  return e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
}
