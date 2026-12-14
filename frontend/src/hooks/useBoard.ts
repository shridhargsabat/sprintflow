import React, { useEffect, useRef, useState } from 'react';
import { api, type CloseSprintResult, type CreateSprintPayload, type RolloverSprintResult } from '../api';
import { DEFAULT_POINTS_SCALE, STATUS_COLUMNS } from '../constants';
import { resolveSprintName } from '../utils/sprint';
import type { BoardImport, BoardLink, SprintConfig, SprintPatch, Task, TaskFormValues, TaskStatus, TeamMember, Toast, ToastType } from '../types';

/** Runtime-only epic id riding on the create payload (P2 epics wiring). */
export async function patchCreatedTaskEpic(taskId: string, epicId: string | null): Promise<void> {
  const base = (import.meta.env.VITE_API_URL as string | undefined) || '/api';
  let token: string | null = null;
  try {
    token = localStorage.getItem('sf_token');
  } catch {
    token = null;
  }
  const res = await fetch(`${base}/tasks/${encodeURIComponent(taskId)}/epic`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify({ epic_id: epicId })
  });
  if (!res.ok) throw new Error(await res.text().catch(() => `Epic update failed (${res.status})`));
}

export interface UseBoardDeps {
  setTaskModal: (v: { open: boolean; task: Task | null; defaultStatus: TaskStatus }) => void;
  clearFilters: () => void;
  newMemberName: string;
  newMemberRole: string;
  setNewMemberName: (v: string) => void;
  setNewMemberRole: (v: string) => void;
}

/** One parsed bulk-add line; `line` is the 1-based source line for error reports. */
export interface BulkMemberEntry {
  line: number;
  name: string;
  role?: string;
}

export interface BulkMemberLineError {
  line: number;
  name: string;
  error: string;
}

export interface BulkAddMembersResult {
  added: TeamMember[];
  errors: BulkMemberLineError[];
}

/**
 * HG-20: surface the server's real detail in error toasts instead of a
 * generic fallback. ApiError.message is already parsed by parseErrorMessage
 * in api.ts, so (like TagsModal) `e.message` IS the specific message
 * (e.g. 'Cannot roll over to closed sprint: Sprint 14').
 */
function errorMessage(e: unknown, fallback: string): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

// HG-19: tasks page size for the fetchAllTasks pager — matches the backend
// TASKS_DEFAULT_LIMIT so each page is one bounded response. Boards under
// 200 tasks converge in a single request (transparent at current scale).
const TASKS_PAGE_SIZE = 200;
// Sanity cap: 10k tasks per board load (50 pages) guards the pager against
// a pathological never-short page looping forever.
const MAX_PAGED_TASKS = 10000;

/**
 * HG-19: exhaust the paged GET /tasks into the full task list. The server
 * keeps the same array envelope per page, so paging is transparent to the
 * UI: loop limit/offset until a short page (an exact multiple terminates
 * on the following empty page).
 */
async function fetchAllTasks(): Promise<Task[]> {
  const all: Task[] = [];
  let offset = 0;
  for (;;) {
    const page = await api.getTasks({ limit: TASKS_PAGE_SIZE, offset });
    all.push(...page);
    if (page.length < TASKS_PAGE_SIZE || all.length >= MAX_PAGED_TASKS) break;
    offset += page.length;
  }
  return all;
}

export interface UseBoard {
  team: TeamMember[];
  tasks: Task[];
  sprints: SprintConfig[];
  pointsScale: number[];
  loading: boolean;
  apiError: string;
  toasts: Toast[];
  setTeam: React.Dispatch<React.SetStateAction<TeamMember[]>>;
  fileInputRef: React.RefObject<HTMLInputElement | null>;
  showToast: (message: string, type?: ToastType) => void;
  refreshAll: () => Promise<void>;
  refreshTasks: () => Promise<void>;
  refreshSprints: () => Promise<void>;
  updateSprint: (id: string, patch: SprintPatch) => Promise<void>;
  createSprint: (payload: CreateSprintPayload) => Promise<void>;
  activateSprint: (id: string) => Promise<void>;
  closeSprint: (id: string, rolloverTo?: string) => Promise<CloseSprintResult | null>;
  rolloverSprint: (id: string, targetId: string) => Promise<RolloverSprintResult | null>;
  updatePointsScale: (scale: number[]) => Promise<void>;
  moveTaskStatus: (taskId: string, newStatus: TaskStatus) => Promise<void>;
  promoteTask: (taskId: string) => Promise<void>;
  moveTaskSprint: (taskId: string, targetSprintId: string) => Promise<void>;
  moveTasksSprint: (taskIds: string[], targetSprintId: string) => Promise<void>;
  reorderTask: (taskId: string, beforeId: string | null, afterId: string | null) => Promise<void>;
  saveTask: (formValues: TaskFormValues) => Promise<void>;
  deleteTask: (taskId: string) => Promise<void>;
  handleUpdateMember: (member: TeamMember) => Promise<void>;
  handleAddMember: (e: React.FormEvent) => Promise<void>;
  handleAddMemberFromUser: (user: { id: number; name: string }) => Promise<void>;
  handleBulkAddMembers: (entries: BulkMemberEntry[]) => Promise<BulkAddMembersResult>;
  handleRemoveMember: (id: string) => Promise<void>;
  handleExportJson: () => void;
  handleImportJson: (e: React.ChangeEvent<HTMLInputElement>) => void;
}

export function useBoard(deps: UseBoardDeps): UseBoard {
  const [team, setTeam] = useState<TeamMember[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [sprints, setSprints] = useState<SprintConfig[]>([]);
  const [pointsScale, setPointsScale] = useState<number[]>(DEFAULT_POINTS_SCALE);
  const [loading, setLoading] = useState<boolean>(true);
  const [apiError, setApiError] = useState<string>('');
  const [toasts, setToasts] = useState<Toast[]>([]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const showToast = (message: string, type: ToastType = 'info'): void => {
    const id = Date.now() + Math.random();
    setToasts(prev => [...prev, { id, message, type }]);
    setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), 2600);
  };

  const refreshAll = async (): Promise<void> => {
    try {
      setApiError('');
      // HG-01: per-slice fail-soft — a viewer 403 on /team must not discard
      // the permitted tasks+sprints (Promise.all rejected the whole batch,
      // leaving an empty board). Each slice settles independently.
      // HG-19: the tasks slice pages until exhausted (one request at
      // current scale); team/sprints/scale stay single bounded reads.
      const [teamRes, tasksRes, sprintsRes] = await Promise.allSettled([
        api.getTeam(), fetchAllTasks(), api.getSprints()
      ]);
      if (teamRes.status === 'fulfilled') {
        setTeam(teamRes.value);
      } else {
        setTeam([]);
      }
      if (tasksRes.status === 'fulfilled') {
        setTasks(tasksRes.value);
      }
      if (sprintsRes.status === 'fulfilled') {
        setSprints(sprintsRes.value);
      }
      // Banner: a connectivity failure wins (board is actually broken);
      // a pure permission failure keeps the role banner.
      const failures = [teamRes, tasksRes, sprintsRes].filter(
        (r): r is PromiseRejectedResult => r.status === 'rejected'
      );
      if (failures.length > 0) {
        const msgs = failures.map(f => (f.reason instanceof Error ? f.reason.message : ''));
        const permissionOnly = msgs.every(
          msg => msg.includes('Missing permissions') || msg.includes('Forbidden')
        );
        setApiError(
          permissionOnly
            ? 'Your role cannot access some data. Contact an admin.'
            : 'Unable to reach the Python SQLite backend. Start uvicorn on port 8000 and retry.'
        );
      }
      // Fail-soft: an older backend without the scale endpoint (or a
      // transient failure) keeps the default picker options.
      try {
        const scaleData = await api.getPointsScale();
        if (Array.isArray(scaleData?.scale) && scaleData.scale.length > 0) {
          setPointsScale(scaleData.scale);
        }
      } catch {
        /* keep DEFAULT_POINTS_SCALE */
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : '';
      setApiError(
        msg.includes('Missing permissions') || msg.includes('Forbidden')
          ? 'Your role cannot access some data. Contact an admin.'
          : 'Unable to reach the Python SQLite backend. Start uvicorn on port 8000 and retry.'
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refreshAll();
  }, []);

  // HG-19: tasks-slice-only refresh (paged until exhausted). Task mutations
  // that cannot apply the server object locally (links return a TaskLink,
  // not a Task; subtask create-then-link spans two calls) refetch ONLY this
  // slice instead of the full team+tasks+sprints+scale refreshAll.
  const refreshTasks = async (): Promise<void> => {
    try {
      setTasks(await fetchAllTasks());
    } catch (e) {
      const msg = e instanceof Error ? e.message : '';
      setApiError(
        msg.includes('Missing permissions') || msg.includes('Forbidden')
          ? 'Your role cannot access some data. Contact an admin.'
          : 'Unable to reach the Python SQLite backend. Start uvicorn on port 8000 and retry.'
      );
    }
  };

  // HG-19: sprints-slice-only refresh. Sprint creation touches no other
  // slice (no task moves, unlike close/activate/rollover which keep the
  // full refreshAll), so a single bounded sprints read suffices.
  const refreshSprints = async (): Promise<void> => {
    try {
      setSprints(await api.getSprints());
    } catch {
      /* keep stale sprints — caller toasts the real error */
    }
  };

  // HG-19: task mutations (status/promote/save/delete) apply the server's
  // returned object locally and refetch NOTHING — no refreshAll. Link
  // mutations (TaskLink payloads, not Tasks) use refreshTasks via onChanged.
  const moveTaskStatus = async (taskId: string, newStatus: TaskStatus): Promise<void> => {
    try {
      const updated = await api.moveTaskStatus(taskId, newStatus);
      setTasks(prev => prev.map(t => (t.id === taskId ? updated : t)));
      const col = STATUS_COLUMNS.find(c => c.id === newStatus);
      showToast(`Saved ${taskId} to ${col ? col.label : newStatus}`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to update task status'), 'error');
    }
  };

  const promoteTask = async (taskId: string): Promise<void> => {
    try {
      const updated = await api.promoteTask(taskId);
      setTasks(prev => prev.map(t => (t.id === taskId ? updated : t)));
      showToast(`Pulled ${taskId} into ${resolveSprintName(sprints, updated.sprint)}`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to promote task'), 'error');
    }
  };

  const moveTaskSprint = async (taskId: string, targetSprintId: string): Promise<void> => {
    try {
      const res = await api.moveTasksSprint([taskId], targetSprintId);
      if (res.count === 0) {
        showToast('Nothing to move', 'info');
        return;
      }
      setTasks(prev => prev.map(t => (t.id === taskId ? { ...t, sprint: targetSprintId } : t)));
      showToast(`Pulled ${taskId} into ${resolveSprintName(sprints, targetSprintId)}`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to move task'), 'error');
    }
  };

  const moveTasksSprint = async (taskIds: string[], targetSprintId: string): Promise<void> => {
    if (taskIds.length === 0) return;
    if (taskIds.length > 100) {
      showToast('Select at most 100 tasks per move', 'error');
      return;
    }
    try {
      const res = await api.moveTasksSprint(taskIds, targetSprintId);
      if (res.count === 0) {
        showToast('Nothing to move', 'info');
        return;
      }
      const moved = new Set(res.applied_ids);
      setTasks(prev => prev.map(t => (moved.has(t.id) ? { ...t, sprint: targetSprintId } : t)));
      const targetName = resolveSprintName(sprints, targetSprintId);
      showToast(`Pulled ${res.count} ${res.count === 1 ? 'task' : 'tasks'} into ${targetName}`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to move tasks'), 'error');
    }
  };

  // Manual-rank reorder: optimistic move (local fractional rank so the card
  // visibly lands before the server round-trips), server truth on success,
  // snapshot rollback + error toast on failure.
  const reorderTask = async (
    taskId: string, beforeId: string | null, afterId: string | null
  ): Promise<void> => {
    const snapshot = tasks;
    const byId = new Map(snapshot.map(t => [t.id, t] as const));
    const mover = byId.get(taskId);
    if (!mover) return;
    const num = (id: string | null): number | null => {
      if (!id) return null;
      const r = byId.get(id)?.rank;
      return typeof r === 'number' ? r : null;
    };
    const b = num(beforeId);
    const a = num(afterId);
    let optimistic: number;
    if (a != null && b != null) {
      optimistic = a < b ? (a + b) / 2 : a + 0.5;
    } else if (a != null) {
      optimistic = a + 1;
    } else if (b != null) {
      optimistic = b - 1;
    } else {
      let max = 0;
      let any = false;
      for (const t of snapshot) {
        if (t.id !== taskId && t.sprint === mover.sprint && t.status === mover.status && typeof t.rank === 'number') {
          any = true;
          if (t.rank > max) max = t.rank;
        }
      }
      optimistic = any ? max + 1 : 1;
    }
    // Optimistic: set the temp rank AND move the element so the card lands
    // instantly even among unranked peers (views sort by rank, stable).
    setTasks(prev => {
      const rest = prev.filter(t => t.id !== taskId);
      const moved = { ...mover, rank: optimistic };
      if (beforeId) {
        const idx = rest.findIndex(t => t.id === beforeId);
        if (idx >= 0) return [...rest.slice(0, idx), moved, ...rest.slice(idx)];
      }
      if (afterId) {
        const idx = rest.findIndex(t => t.id === afterId);
        if (idx >= 0) return [...rest.slice(0, idx + 1), moved, ...rest.slice(idx + 1)];
      }
      return [...rest, moved];
    });
    try {
      const updated = await api.rankTask(taskId, { before_id: beforeId, after_id: afterId });
      setTasks(prev => prev.map(t => (t.id === taskId ? updated : t)));
    } catch (e) {
      setTasks(snapshot);
      showToast(errorMessage(e, 'Failed to reorder task'), 'error');
    }
  };

  const saveTask = async (formValues: TaskFormValues): Promise<void> => {
    try {
      if (formValues.id) {
        const updated = await api.updateTask(formValues.id, formValues);
        setTasks(prev => prev.map(t => (t.id === formValues.id ? updated : t)));
        showToast(`Updated ${formValues.id}`, 'success');
      } else {
        const created = await api.createTask(formValues);
        setTasks(prev => [created, ...prev]);
        showToast(`Created ${created.id}`, 'success');
        // P2 epics: TaskModal attaches the picked epic as a runtime-only
        // field; persist it now that the task id exists (fail-soft).
        const epicId = (formValues as TaskFormValues & { epicId?: string | null }).epicId;
        if (epicId !== undefined && epicId !== null) {
          patchCreatedTaskEpic(created.id, epicId).catch(e => {
            showToast(e instanceof Error ? `Couldn't save epic: ${e.message}` : `Couldn't save epic`, 'error');
          });
        }
      }
      deps.setTaskModal({ open: false, task: null, defaultStatus: 'todo' });
    } catch (e) {
      showToast(errorMessage(e, 'Failed to save task to SQLite'), 'error');
    }
  };

  const deleteTask = async (taskId: string): Promise<void> => {
    try {
      await api.deleteTask(taskId);
      setTasks(prev => prev.filter(t => t.id !== taskId));
      deps.setTaskModal({ open: false, task: null, defaultStatus: 'todo' });
      showToast(`Deleted ${taskId}`, 'info');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to delete task'), 'error');
    }
  };

  const handleExportJson = () => {
    // Rebuild the {from, to, kind} link section from the embedded payloads:
    // subtasks live on the parent; related pairs are deduped canonically.
    const links: BoardLink[] = [];
    const seen = new Set<string>();
    for (const t of tasks) {
      for (const s of t.subtasks ?? []) {
        links.push({ from: t.id, to: s.id, kind: 'subtask' });
      }
      for (const r of (t.related ?? [])) {
        const a = t.id < r.id ? t.id : r.id;
        const b = t.id < r.id ? r.id : t.id;
        const key = `${a}|${b}`;
        if (!seen.has(key)) {
          seen.add(key);
          links.push({ from: a, to: b, kind: 'related' });
        }
      }
    }
    const blob = new Blob([JSON.stringify({ team, tasks, links }, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'sprintflow-board.json';
    a.click();
    URL.revokeObjectURL(url);
    showToast('Exported board to sprintflow-board.json', 'success');
  };

  const handleImportJson = (e: React.ChangeEvent<HTMLInputElement>): void => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const parsed = JSON.parse(reader.result as string) as BoardImport;
        if (!Array.isArray(parsed.tasks) || !Array.isArray(parsed.team)) throw new Error('Invalid format');
        // HG-16: surface the backend warnings[] (unknown-user links,
        // auto-created tags, skipped links) instead of dropping them.
        const result = await api.importBoard(parsed);
        await refreshAll();
        showToast(`Imported ${result.tasks} tasks into SQLite`, 'success');
        const warnings = result.warnings ?? [];
        if (warnings.length > 0) {
          const extra = warnings.length > 1 ? ` (+${warnings.length - 1} more)` : '';
          showToast(`Import warnings (${warnings.length}): ${warnings[0]}${extra}`, 'info');
        }
      } catch (e) {
        showToast(errorMessage(e, 'Invalid JSON file or server error'), 'error');
      }
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  const handleUpdateMember = async (member: TeamMember): Promise<void> => {
    const snapshot = team;
    setTeam(prev => prev.map(m => (m.id === member.id ? { ...m, ...member } : m)));
    try {
      const updated = await api.updateMember(member.id, member);
      setTeam(prev => prev.map(m => (m.id === member.id ? updated : m)));
    } catch (e) {
      setTeam(snapshot);
      showToast(errorMessage(e, 'Failed to update member'), 'error');
      throw e instanceof Error ? e : new Error('Failed to update member');
    }
  };

  const handleAddMember = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault();
    const name = deps.newMemberName.trim();
    if (!name) return;
    try {
      const created = await api.addMember({ name, role: deps.newMemberRole.trim() || 'Engineer' });
      setTeam(prev => [...prev, created]);
      deps.setNewMemberName('');
      deps.setNewMemberRole('');
      showToast(`Added ${created.name} to team`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to add member'), 'error');
    }
  };

  const handleAddMemberFromUser = async (user: { id: number; name: string }): Promise<void> => {
    try {
      const created = await api.addMember({ name: user.name, role: 'Engineer', userId: user.id });
      setTeam(prev => [...prev, created]);
      showToast(`Added ${created.name} to team`, 'success');
    } catch (e) {
      const msg = errorMessage(e, 'Failed to add member');
      showToast(msg, 'error');
      throw e instanceof Error ? e : new Error(msg);
    }
  };

  const handleRemoveMember = async (id: string): Promise<void> => {
    if (team.length <= 1) return;
    // L4: pass ?reassignTo (first remaining member) so the server actually
    // reassigns, and report the server's real counts in the toast.
    const target = team.find(m => m.id !== id);
    try {
      const res = await api.deleteMember(id, target?.id);
      await refreshAll();
      const n = res.reassignedTasks ?? 0;
      showToast(
        target ? `Removed member — ${n} ${n === 1 ? 'task' : 'tasks'} reassigned to ${target.name}` : 'Removed member',
        'info'
      );
    } catch (e) {
      const msg = errorMessage(e, 'Failed to remove member');
      showToast(msg, 'error');
      throw e instanceof Error ? e : new Error(msg);
    }
  };

  const handleBulkAddMembers = async (entries: BulkMemberEntry[]): Promise<BulkAddMembersResult> => {
    const added: TeamMember[] = [];
    const errors: BulkMemberLineError[] = [];
    for (const entry of entries) {
      const name = entry.name.trim();
      if (!name) {
        errors.push({ line: entry.line, name: entry.name, error: 'Missing name' });
        continue;
      }
      try {
        const created = await api.addMember({ name, role: entry.role?.trim() || 'Engineer' });
        added.push(created);
      } catch (e) {
        errors.push({ line: entry.line, name, error: errorMessage(e, 'Failed to add member') });
      }
    }
    if (added.length > 0) setTeam(prev => [...prev, ...added]);
    if (added.length > 0) showToast(`Added ${added.length} ${added.length === 1 ? 'member' : 'members'}`, 'success');
    if (errors.length > 0) showToast(`${errors.length} ${errors.length === 1 ? 'line' : 'lines'} failed`, 'error');
    return { added, errors };
  };

  const updateSprint = async (id: string, patch: SprintPatch): Promise<void> => {
    try {
      const updated = await api.updateSprint(id, patch);
      setSprints(prev => prev.map(s => (s.id === id ? updated : s)));
      showToast(`Updated ${updated.name} sprint settings`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to update sprint'), 'error');
    }
  };

  const createSprint = async (payload: CreateSprintPayload): Promise<void> => {
    try {
      const created = await api.createSprint(payload);
      await refreshSprints();
      showToast(`Created ${created.name}`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to create sprint'), 'error');
    }
  };

  const activateSprint = async (id: string): Promise<void> => {
    try {
      const activated = await api.activateSprint(id);
      await refreshAll();
      showToast(`Activated ${activated.name}`, 'success');
    } catch (e) {
      showToast(errorMessage(e, 'Failed to activate sprint'), 'error');
    }
  };

  const closeSprint = async (id: string, rolloverTo?: string): Promise<CloseSprintResult | null> => {
    try {
      const result = await api.closeSprint(id, rolloverTo);
      await refreshAll();
      // HG-10: backend sends to:null on backlog-drop closes — render Backlog.
      const dest = result.to == null || result.to === 'Backlog' || result.to === 'backlog' ? 'Backlog' : result.to;
      showToast(
        result.moved > 0
          ? `Closed ${result.closed} · moved ${result.moved} to ${dest}`
          : `Closed ${result.closed}`,
        'success'
      );
      return result;
    } catch (e) {
      showToast(errorMessage(e, 'Failed to close sprint'), 'error');
      return null;
    }
  };

  const rolloverSprint = async (id: string, targetId: string): Promise<RolloverSprintResult | null> => {
    try {
      const result = await api.rolloverSprint(id, targetId);
      await refreshAll();
      if (result.moved === 0) {
        showToast('Nothing to move', 'info');
      } else {
        const targetName = resolveSprintName(sprints, result.to);
        showToast(
          `Moved ${result.moved} unfinished ${result.moved === 1 ? 'task' : 'tasks'} to ${targetName}`,
          'success'
        );
      }
      return result;
    } catch (e) {
      showToast(errorMessage(e, 'Failed to move unfinished tasks'), 'error');
      return null;
    }
  };

  const updatePointsScale = async (scale: number[]): Promise<void> => {
    try {
      const updated = await api.updatePointsScale(scale);
      setPointsScale(updated.scale);
      showToast(`Points scale updated (${updated.scale.join(', ')})`, 'success');
    } catch (e) {
      const msg = errorMessage(e, 'Failed to update points scale');
      showToast(msg, 'error');
      throw e instanceof Error ? e : new Error(msg);
    }
  };

  return {
    team,
    tasks,
    sprints,
    pointsScale,
    loading,
    apiError,
    toasts,
    setTeam,
    fileInputRef,
    showToast,
    refreshAll,
    refreshTasks,
    refreshSprints,
    updateSprint,
    createSprint,
    activateSprint,
    closeSprint,
    rolloverSprint,
    updatePointsScale,
    moveTaskStatus,
    promoteTask,
    moveTaskSprint,
    moveTasksSprint,
    reorderTask,
    saveTask,
    deleteTask,
    handleUpdateMember,
    handleAddMember,
    handleAddMemberFromUser,
    handleBulkAddMembers,
    handleRemoveMember,
    handleExportJson,
    handleImportJson
  };
}
