import { Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { PRIORITY_META } from './constants';
import { api } from './api';
import { patchCreatedTaskEpic, useBoard } from './hooks/useBoard';
import { useHashRoute } from './hooks/useHashRoute';
// MWG-M22: the 7 interaction-gated modals load on first open, not with the
// initial BoardApp chunk. All seven are named exports, so each lazy boundary
// adapts named->default; the single Suspense below covers every modal branch.
const TaskModal = lazy(() => import('./components/TaskModal').then(m => ({ default: m.TaskModal })));
const TaskDetailsModal = lazy(() => import('./components/TaskDetailsModal').then(m => ({ default: m.TaskDetailsModal })));
const TeamModal = lazy(() => import('./components/TeamModal').then(m => ({ default: m.TeamModal })));
const UsersModal = lazy(() => import('./components/UsersModal').then(m => ({ default: m.UsersModal })));
const TagsModal = lazy(() => import('./components/TagsModal').then(m => ({ default: m.TagsModal })));
const SprintSettingsModal = lazy(() => import('./components/SprintSettingsModal').then(m => ({ default: m.SprintSettingsModal })));
const PointsScaleModal = lazy(() => import('./components/PointsScaleModal').then(m => ({ default: m.PointsScaleModal })));
import { Toasts } from './components/Toasts';
import Header from './components/Header';
import FilterBar, { fetchEpicTaskMap } from './components/FilterBar';
import DashboardView from './views/DashboardView';
const KanbanView = lazy(() => import('./views/KanbanView'));
const BacklogView = lazy(() => import('./views/BacklogView'));
const ReportsView = lazy(() => import('./views/ReportsView'));
const MyWorkView = lazy(() => import('./views/MyWorkView'));
import type { PriorityFilter, SprintConfig, Task, TaskFormValues, TaskModalState, TaskStatus } from './types';

interface ViewFilters {
  sprintFilter: string;
  priorityFilter: PriorityFilter;
  assigneeFilter: string;
  tagFilter: string[];
  searchQuery: string;
  epicFilter: string;
  epicTaskMap: Map<string, string>;
  epicMapReady: boolean;
}

/**
 * Shared view-filter predicate (issue #91): filteredTasks and
 * filteredBacklogTasks must stay identical except the sprint block —
 * backlog is definitionally outside sprints, so backlog widgets ignore it.
 */
function matchesViewFilters(t: Task, sprints: SprintConfig[], f: ViewFilters, ignoreSprint = false): boolean {
  if (!ignoreSprint && f.sprintFilter !== 'all') {
    if (f.sprintFilter === 'Backlog') {
      if (t.sprint !== 'Backlog' && t.status !== 'backlog') return false;
    } else {
      // Match by id OR name: tasks store stable ids, but legacy values
      // may hold a pre-rename name — both must keep matching the filter.
      const cfg = sprints.find(s => s.id === f.sprintFilter || s.name === f.sprintFilter);
      const accepted = cfg ? [cfg.id, cfg.name] : [f.sprintFilter];
      if (!accepted.includes(t.sprint)) return false;
    }
  }
  if (f.priorityFilter !== 'all' && t.priority !== f.priorityFilter) return false;
  if (f.assigneeFilter !== 'all') {
    const assignees = t.assignees ?? [];
    if (f.assigneeFilter.startsWith('user:')) {
      const uid = f.assigneeFilter.slice(5);
      if (!assignees.some(a => a.type === 'user' && String(a.id) === uid)) return false;
    } else if (!assignees.some(a => a.type === 'member' && String(a.id) === f.assigneeFilter)) {
      return false;
    }
  }
  if (f.tagFilter.length > 0) {
    const names = t.tags ?? [];
    if (!f.tagFilter.some(x => names.includes(x))) return false;
  }
  if (f.searchQuery.trim()) {
    const q = f.searchQuery.trim().toLowerCase();
    const who = (t.assignees ?? []).map(a => `${a.name} ${a.email ?? ''}`).join(' ');
    const hay = [t.id, t.title, t.description, (t.tags ?? []).join(' '), who, t.sprint].join(' ').toLowerCase();
    if (!hay.includes(q)) return false;
  }
  if (f.epicFilter !== 'all' && f.epicMapReady && f.epicTaskMap.get(t.id) !== f.epicFilter) return false;
  return true;
}

export default function BoardApp({
  darkMode,
  toggleDarkMode,
}: {
  darkMode: boolean;
  toggleDarkMode: () => void;
}) {

  // Hash-routed: refresh/deep-link preserves the view; nav clicks push
  // history entries so back/forward walks views. Unknown hash -> dashboard.
  const [activeView, setActiveView] = useHashRoute();
  const [sprintFilter, setSprintFilter] = useState<string>('Sprint 14');
  // Tracks explicit user picks so the one-time default adoption below never
  // yanks the filter away from a sprint the user deliberately chose.
  const sprintTouched = useRef(false);
  const handleSprintFilterChange = (value: string): void => {
    sprintTouched.current = true;
    setSprintFilter(value);
  };
  const [priorityFilter, setPriorityFilter] = useState<PriorityFilter>('all');
  const [assigneeFilter, setAssigneeFilter] = useState<string>('all');
  const [tagFilter, setTagFilter] = useState<string[]>([]);
  const [searchQuery, setSearchQuery] = useState<string>('');
  // Epic filter (P2): 'all' = no filtering; the task->epic map loads on
  // demand and the filter applies only once the map is ready (no flash).
  const [epicFilter, setEpicFilter] = useState<string>('all');
  const [epicTaskMap, setEpicTaskMap] = useState<Map<string, string>>(new Map());
  const [epicMapReady, setEpicMapReady] = useState<boolean>(true);

  const [menuOpen, setMenuOpen] = useState<boolean>(false);
  const [taskModal, setTaskModal] = useState<TaskModalState>({ open: false, task: null, defaultStatus: 'todo' });
  const [detailsModal, setDetailsModal] = useState<{ open: boolean; task: Task | null }>({ open: false, task: null });
  // When set, the open TaskModal is creating a subtask of this parent: the
  // form defaults to the parent's sprint and the save links the result.
  const [subtaskParent, setSubtaskParent] = useState<Task | null>(null);
  const [teamModalOpen, setTeamModalOpen] = useState<boolean>(false);
  const [usersModalOpen, setUsersModalOpen] = useState<boolean>(false);
  const [tagsModalOpen, setTagsModalOpen] = useState<boolean>(false);
  const [sprintSettingsOpen, setSprintSettingsOpen] = useState<boolean>(false);
  const [pointsScaleOpen, setPointsScaleOpen] = useState<boolean>(false);
  const [newMemberName, setNewMemberName] = useState<string>('');
  const [newMemberRole, setNewMemberRole] = useState<string>('');

  const board = useBoard({
    setTaskModal,
    clearFilters: () => clearFilters(),
    newMemberName,
    newMemberRole,
    setNewMemberName,
    setNewMemberRole
  });

  // Epic filter map loads on demand (below the board declaration: the dep
  // array reads board.tasks.length, which must be initialized first).
  useEffect(() => {
    if (epicFilter === 'all') {
      setEpicTaskMap(new Map());
      setEpicMapReady(true);
      return;
    }
    let cancelled = false;
    setEpicMapReady(false);
    fetchEpicTaskMap()
      .then(map => {
        if (cancelled) return;
        setEpicTaskMap(map);
        setEpicMapReady(true);
      })
      .catch(() => {
        if (!cancelled) {
          setEpicTaskMap(new Map());
          setEpicMapReady(true);
        }
      });
    return () => { cancelled = true; };
  }, [epicFilter, board.tasks.length]);

  // Default sprint filter follows the lifecycle-active sprint (falling back
  // to the first open sprint, then the first sprint); the 'Sprint 14'
  // literal below is only the pre-load/initial id.
  const activeSprint = useMemo(
    () =>
      board.sprints.find(s => s.status === 'active') ??
      board.sprints.find(s => s.status !== 'closed') ??
      board.sprints[0] ??
      null,
    [board.sprints]
  );
  const defaultSprintFilter = activeSprint ? activeSprint.id : 'Sprint 14';

  // Adopt the lifecycle-aware default once the sprints list loads: a fresh
  // visit lands on the active sprint instead of the stale 'Sprint 14'
  // initial id. Skipped after any explicit user pick (see sprintTouched).
  useEffect(() => {
    if (!sprintTouched.current && board.sprints.length > 0 && sprintFilter !== defaultSprintFilter) {
      setSprintFilter(defaultSprintFilter);
    }
  }, [board.sprints, defaultSprintFilter, sprintFilter]);

  const clearFilters = (): void => {
    sprintTouched.current = true;
    setSprintFilter(defaultSprintFilter);
    setPriorityFilter('all');
    setAssigneeFilter('all');
    setTagFilter([]);
    setSearchQuery('');
    setEpicFilter('all');
  };

  const viewFilters: ViewFilters = { sprintFilter, priorityFilter, assigneeFilter, tagFilter, searchQuery, epicFilter, epicTaskMap, epicMapReady };

  const filteredTasks = useMemo(() => {
    return board.tasks.filter(t => matchesViewFilters(t, board.sprints, viewFilters));
  }, [board.tasks, board.sprints, sprintFilter, priorityFilter, assigneeFilter, tagFilter, searchQuery, epicFilter, epicTaskMap, epicMapReady]);

  const allBacklogTasks = useMemo(
    () => board.tasks.filter(t => t.status === 'backlog').sort((a, b) => PRIORITY_META[b.priority].weight - PRIORITY_META[a.priority].weight),
    [board.tasks]
  );

  // D-H5: backlog widgets follow the SAME view filters as filteredTasks
  // (priority/assignee/tag/search/epic) but IGNORE the sprint filter —
  // backlog is definitionally outside sprints, so a sprint pick must never
  // narrow the Backlog KPI or Priority Backlog widget.
  const filteredBacklogTasks = useMemo(() => {
    return allBacklogTasks.filter(t => matchesViewFilters(t, board.sprints, viewFilters, true));
  }, [allBacklogTasks, board.sprints, priorityFilter, assigneeFilter, tagFilter, searchQuery, epicFilter, epicTaskMap, epicMapReady]);

  const hasActiveFilters = priorityFilter !== 'all' || assigneeFilter !== 'all' || tagFilter.length > 0 || searchQuery.trim() !== '' || sprintFilter !== defaultSprintFilter || epicFilter !== 'all';

  const openTaskModal = (task: Task | null, defaultStatus: TaskStatus): void => {
    setTaskModal({ open: true, task, defaultStatus });
  };

  const openDetails = (task: Task): void => {
    setDetailsModal({ open: true, task });
  };

  const openDetailsById = (taskId: string): void => {
    const found = board.tasks.find(t => t.id === taskId);
    if (found) {
      setDetailsModal({ open: true, task: found });
    } else {
      board.showToast(`Task ${taskId} not found`, 'error');
    }
  };

  const closeDetails = (): void => {
    setDetailsModal({ open: false, task: null });
  };

  // "+ Add subtask" from the details modal: close details, open the creator
  // defaulted to the parent's sprint; the save below links the result.
  const openSubtaskCreator = (parent: Task): void => {
    setSubtaskParent(parent);
    closeDetails();
    setTaskModal({ open: true, task: null, defaultStatus: 'todo' });
  };

  const closeTaskModal = (): void => {
    setSubtaskParent(null);
    setTaskModal({ open: false, task: null, defaultStatus: 'todo' });
  };

  // Create-then-link (two calls, one toast) while a subtask parent is set.
  const saveTaskModal = (values: TaskFormValues): void => {
    if (values.id || !subtaskParent) {
      void board.saveTask(values);
      return;
    }
    const parentId = subtaskParent.id;
    void (async () => {
      let createdId: string | null = null;
      try {
        const created = await api.createTask(values);
        createdId = created.id;
        await api.addTaskLink(parentId, created.id, 'subtask');
        board.showToast(`Created subtask ${created.id}`, 'success');
        // P2 epics: persist a picked epic on subtask-create too (fail-soft).
        const epicId = (values as TaskFormValues & { epicId?: string | null }).epicId;
        if (epicId !== undefined && epicId !== null) {
          patchCreatedTaskEpic(created.id, epicId).catch(e => {
            board.showToast(e instanceof Error ? `Couldn't save epic: ${e.message}` : `Couldn't save epic`, 'error');
          });
        }
      } catch (e) {
        const msg = e instanceof Error ? e.message : 'Failed to create subtask';
        // HG-11: created-but-unlinked is a different failure than not-created.
        board.showToast(createdId ? `Created ${createdId} but failed to link it: ${msg}` : msg, 'error');
      } finally {
        // HG-11: the task exists even when linking failed — refresh so it
        // stays visible instead of lingering off-board until reload.
        // HG-19: tasks slice only (refreshTasks is fail-soft, never throws).
        await board.refreshTasks();
      }
      closeTaskModal();
    })();
  };

  const moveTask = (taskId: string, status: TaskStatus): void => {
    void board.moveTaskStatus(taskId, status);
  };

  const promoteTask = (taskId: string): void => {
    void board.promoteTask(taskId);
  };

  const moveTaskSprint = (taskId: string, targetSprintId: string): void => {
    void board.moveTaskSprint(taskId, targetSprintId);
  };

  const moveTasksSprint = (taskIds: string[], targetSprintId: string): void => {
    void board.moveTasksSprint(taskIds, targetSprintId);
  };

  const reorderTask = (taskId: string, beforeId: string | null, afterId: string | null): void => {
    void board.reorderTask(taskId, beforeId, afterId);
  };

  return (
    // .dark lives on <html> now (useDarkMode + pre-paint); this is just layout.
    <div>
      <div
        className="min-h-dvh relative overflow-x-hidden text-slate-900 dark:text-slate-100 transition-colors duration-300"
        style={{ fontFamily: '-apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Inter Variable", "Inter", sans-serif', fontSizeAdjust: 'from-font' }}
      >
        <Header
          activeView={activeView}
          onSelectView={setActiveView}
          darkMode={darkMode}
          onToggleDark={toggleDarkMode}
          menuOpen={menuOpen}
          onOpenMenu={() => setMenuOpen(o => !o)}
          onCloseMenu={() => setMenuOpen(false)}
          onOpenTeam={() => setTeamModalOpen(true)}
          onOpenUsers={() => setUsersModalOpen(true)}
          onOpenTags={() => setTagsModalOpen(true)}
          onOpenPointsScale={() => setPointsScaleOpen(true)}
          onNewTask={() => openTaskModal(null, 'todo')}
          onExportJson={() => { board.handleExportJson(); setMenuOpen(false); }}
          onImportJson={(e) => { board.handleImportJson(e); setMenuOpen(false); }}
          fileInputRef={board.fileInputRef}
          onOpenTask={openDetailsById}
        />

        {board.apiError && (
          <div className="max-w-[1440px] mx-auto px-4 sm:px-6 pt-4">
            <div className="rounded-3xl bg-rose-500/15 backdrop-blur-xl border border-rose-400/35 px-4 py-3 flex items-center justify-between gap-3 text-xs text-rose-700 dark:text-rose-200">
              <span className="flex items-center gap-2 font-medium"><AlertCircle className="w-4 h-4 shrink-0" /> {board.apiError}</span>
              <button type="button" onClick={board.refreshAll} className="px-3 py-1 rounded-full bg-rose-600 text-white font-semibold">Retry</button>
            </div>
          </div>
        )}

        {activeView !== 'reports' && (
        <FilterBar
          sprintFilter={sprintFilter}
          onSprintFilterChange={handleSprintFilterChange}
          sprints={board.sprints}
          searchQuery={searchQuery}
          onSearchQueryChange={setSearchQuery}
          priorityFilter={priorityFilter}
          onPriorityFilterChange={setPriorityFilter}
          assigneeFilter={assigneeFilter}
          onAssigneeFilterChange={setAssigneeFilter}
          tagFilter={tagFilter}
          onTagFilterChange={setTagFilter}
          team={board.team}
          hasActiveFilters={hasActiveFilters}
          onClearFilters={clearFilters}
          epicFilter={epicFilter}
          onEpicFilterChange={setEpicFilter}
        />
        )}

        <main className="max-w-[1440px] mx-auto px-4 sm:px-6 py-5 pb-10">
          {board.loading ? (
            <div className="py-24 text-center text-sm text-slate-500">Loading sprint data from SQLite...</div>
          ) : (
            <>
              {activeView === 'dashboard' && (
                <DashboardView
                  tasks={filteredTasks}
                  backlogTasks={filteredBacklogTasks}
                  totalBacklogCount={allBacklogTasks.length}
                  team={board.team}
                  sprintFilter={sprintFilter}
                  sprints={board.sprints}
                  activeSprintId={activeSprint ? activeSprint.id : null}
                  darkMode={darkMode}
                  onOpenDetails={(task) => openDetails(task)}
                  onOpenSprintSettings={() => setSprintSettingsOpen(true)}
                  onPromoteTask={promoteTask}
                  onMoveTaskStatus={moveTask}
                  onOpenKanban={(priority) => { if (priority) setPriorityFilter(priority); setActiveView('kanban'); }}
                  onOpenBacklog={() => setActiveView('backlog')}
                  onSelectAssignee={(memberId) => { setAssigneeFilter(memberId); setActiveView('kanban'); }}
                  onOpenTeam={() => setTeamModalOpen(true)}
                  filtersActive={hasActiveFilters}
                />
              )}
              <Suspense fallback={<div className="py-24 text-center text-sm text-slate-500">Loading view…</div>}>
              {activeView === 'kanban' && (
                <KanbanView
                  tasks={filteredTasks}
                  team={board.team}
                  onOpenTask={openTaskModal}
                  onOpenDetails={(task) => openDetails(task)}
                  onMoveTaskStatus={moveTask}
                  onReorderTask={reorderTask}
                  onBulkApplied={() => void board.refreshTasks()}
                />
              )}
              {activeView === 'backlog' && (
                <BacklogView
                  tasks={filteredTasks}
                  team={board.team}
                  sprints={board.sprints}
                  onOpenTask={openTaskModal}
                  onOpenDetails={(task) => openDetails(task)}
                  onMoveTaskStatus={moveTask}
                  onPromoteTask={promoteTask}
                  onMoveTaskSprint={moveTaskSprint}
                  onMoveTasksSprint={moveTasksSprint}
                  onReorderTask={reorderTask}
                  onBulkApplied={() => void board.refreshTasks()}
                />
              )}
              {activeView === 'reports' && (
                <ReportsView
                  sprints={board.sprints}
                  defaultSprintId={activeSprint ? activeSprint.id : null}
                  onOpenDetails={openDetailsById}
                />
              )}
              {activeView === 'mywork' && (
                <MyWorkView
                  tasks={board.tasks}
                  searchQuery={searchQuery}
                  onOpenDetails={(task) => openDetails(task)}
                />
              )}
              </Suspense>
            </>
          )}
        </main>

        {/* MWG-M22: one Suspense for all lazy modals — fallback null because
            the open is user-gated and the modal shell animates in on resolve. */}
        <Suspense fallback={null}>
        {taskModal.open && (
          <TaskModal
            task={taskModal.task}
            defaultStatus={taskModal.defaultStatus}
            defaultSprint={subtaskParent ? subtaskParent.sprint : (sprintFilter === 'all' ? defaultSprintFilter : sprintFilter)}
            sprints={board.sprints}
            team={board.team}
            pointsScale={board.pointsScale}
            onClose={closeTaskModal}
            onSave={saveTaskModal}
            onDelete={board.deleteTask}
          />
        )}

        {detailsModal.open && detailsModal.task && (
          <TaskDetailsModal
            task={board.tasks.find(t => t.id === detailsModal.task!.id) ?? detailsModal.task}
            tasks={board.tasks}
            sprints={board.sprints}
            onClose={closeDetails}
            onEdit={() => { const t = detailsModal.task; closeDetails(); if (t) openTaskModal(t, t.status); }}
            onDelete={(id) => { void board.deleteTask(id); closeDetails(); }}
            onPromote={(id) => { promoteTask(id); closeDetails(); }}
            onOpenTask={openDetailsById}
            onAddSubtask={openSubtaskCreator}
            onChanged={() => { void board.refreshTasks(); }}
            showToast={board.showToast}
          />
        )}

        {teamModalOpen && (
          <TeamModal
            team={board.team}
            tasks={board.tasks}
            newMemberName={newMemberName}
            newMemberRole={newMemberRole}
            onNameChange={setNewMemberName}
            onRoleChange={setNewMemberRole}
            onUpdateMember={board.handleUpdateMember}
            onAddMember={board.handleAddMember}
            onAddMemberFromUser={board.handleAddMemberFromUser}
            onRemoveMember={board.handleRemoveMember}
            onBulkAdd={board.handleBulkAddMembers}
            onRenameMember={(id, patch) => board.setTeam(prev => prev.map(x => (x.id === id ? { ...x, ...patch } : x)))}
            onClose={() => setTeamModalOpen(false)}
          />
        )}

        {sprintSettingsOpen && (
          <SprintSettingsModal
            sprints={board.sprints}
            tasks={board.tasks}
            onClose={() => setSprintSettingsOpen(false)}
            onSave={(id, patch) => { void board.updateSprint(id, patch); }}
            onCreate={(payload) => { void board.createSprint(payload); }}
            onActivate={(id) => { void board.activateSprint(id); }}
            onCloseSprint={(id, rolloverTo) => { void board.closeSprint(id, rolloverTo); }}
            onRolloverSprint={(id, targetId) => { void board.rolloverSprint(id, targetId); }}
            onNothingToMove={() => board.showToast('Nothing to move', 'info')}
          />
        )}

        {usersModalOpen && (
          <UsersModal onClose={() => setUsersModalOpen(false)} />
        )}

        {/* HG-19: tag renames cascade to task links server-side — the tasks
            slice is what's stale (team/sprints/scale unaffected). */}
        {tagsModalOpen && (
          <TagsModal onClose={() => setTagsModalOpen(false)} onChanged={board.refreshTasks} />
        )}

        {pointsScaleOpen && (
          <PointsScaleModal
            scale={board.pointsScale}
            onClose={() => setPointsScaleOpen(false)}
            onSave={(scale) => { void board.updatePointsScale(scale).then(() => setPointsScaleOpen(false)).catch(() => {}); }}
          />
        )}
        </Suspense>

        <Toasts toasts={board.toasts} />
      </div>
    </div>
  );
}
