export type TaskStatus = 'backlog' | 'todo' | 'in_progress' | 'in_review' | 'done';
export type TaskPriority = 'critical' | 'high' | 'medium' | 'low';
export type ViewId = 'dashboard' | 'kanban' | 'backlog' | 'reports' | 'mywork';
export type PriorityFilter = 'all' | TaskPriority;
export type ToastType = 'info' | 'success' | 'error';

export interface TeamMember {
  id: string;
  name: string;
  role: string;
  color: string;
  userId?: number | null;
  linkedUser?: { name: string; email: string } | null;
  /** Per-member sprint capacity in story points (D-M9); null/undefined = unset. */
  capacity_points?: number | null;
}

export type AssigneeType = 'member' | 'user';

export interface TaskAssignee {
  type: AssigneeType;
  id: string | number;
  name: string;
  email?: string;
  role?: string;
  color?: string;
}

export interface AssigneeRef {
  type: AssigneeType;
  id: string | number;
}

export interface Task {
  id: string;
  title: string;
  description: string;
  assignees: TaskAssignee[];
  dueDate: string;
  status: TaskStatus;
  priority: TaskPriority;
  sprint: string;
  points: number;
  tags: string[];
  /** Manual rank within the sprint-plus-status bucket (null = never ranked). */
  rank: number | null;
  parent: TaskLinkSummary | null;
  subtasks: TaskLinkSummary[];
  related: TaskLinkSummary[];
}

export interface TaskLinkSummary {
  id: string;
  title: string;
  status: TaskStatus;
  points: number;
}

export type TaskLinkKind = 'subtask' | 'related';

export interface TaskLink {
  task_id: string;
  linked_task_id: string;
  kind: TaskLinkKind;
}

export interface TaskPRLink {
  task_id: string;
  repo: string;
  number: number;
  url: string;
}

export interface BoardLink {
  from: string;
  to: string;
  kind: TaskLinkKind;
}

export interface TaskPayload {
  title: string;
  description: string;
  assignees: AssigneeRef[];
  dueDate: string;
  status: TaskStatus;
  priority: TaskPriority;
  sprint: string;
  points: number;
  tags: string[];
}

export type TaskFormValues = TaskPayload & { id: string | null };

export interface Toast {
  id: number;
  message: string;
  type: ToastType;
}

export interface TaskModalState {
  open: boolean;
  task: Task | null;
  defaultStatus: TaskStatus;
}

export interface DashboardSummary {
  sprint: string;
  totalTasks: number;
  doneTasks: number;
  totalPoints: number;
  donePoints: number;
  completionPct: number;
  ongoingCount: number;
  reviewCount: number;
  backlogCount: number;
  criticalOpenCount: number;
}

export interface BoardImport {
  team: TeamMember[];
  tasks: Task[];
  links?: BoardLink[];
}

export type SprintStatus = 'planned' | 'active' | 'closed';

export interface SprintConfig {
  id: string;
  name: string;
  startDate: string;
  lengthDays: number;
  endDate: string;
  status: SprintStatus;
  goal: string | null;
}

export interface SprintPatch {
  name?: string;
  startDate?: string;
  lengthDays?: number;
  goal?: string | null;
}

export type TaskActivityAction = 'created' | 'updated' | 'rollover' | 'deleted' | 'link' | 'commented';

export interface TaskActivityEntry {
  id: number;
  taskId: string;
  actorId: number | null;
  actor: string;
  actorEmail: string;
  action: TaskActivityAction;
  field: string | null;
  oldValue: string | null;
  newValue: string | null;
  createdAt: string;
}

export interface TaskComment {
  id: number;
  taskId: string;
  authorId: number;
  author: string;
  authorEmail: string;
  body: string;
  createdAt: string;
}

export interface TimeEntry {
  id: number;
  taskId: string;
  userId: number;
  user: string;
  userEmail: string;
  minutes: number;
  note: string;
  loggedAt: string;
}

export interface SprintTimeTaskTotal {
  taskId: string;
  minutes: number;
  entries: number;
}

export interface SprintTimeTotals {
  sprint: string;
  totalMinutes: number;
  tasks: SprintTimeTaskTotal[];
}

/** One task row inside a sprint report section (current tasks). */
export interface SprintReportTask {
  id: string;
  title: string;
  status: TaskStatus;
  points: number;
  sprint: string;
}

/**
 * One task row inside the movedOut/movedIn sections. status/sprint are null
 * when the task was deleted after moving (the trail outlives the row);
 * from/to are the sprint refs of the latest matching move.
 */
export interface SprintReportMovedTask {
  id: string;
  title: string;
  status: string | null;
  points: number;
  sprint: string | null;
  from: string | null;
  to: string | null;
  movedAt: string | null;
}

export interface SprintReportSection<T> {
  count: number;
  points: number;
  tasks: T[];
}

/** Per-assignee sprint load: assigned story points + team capacity (members only; null when unset). */
export interface SprintLoadEntry {
  type: AssigneeType;
  id: string | number;
  name: string;
  assigned_points: number;
  capacity: number | null;
}

export interface SprintReport {
  sprint: SprintConfig;
  totals: { tasks: number; points: number };
  committed_points: number;
  completed_points: number;
  load: SprintLoadEntry[];
  completed: SprintReportSection<SprintReportTask>;
  movedOut: SprintReportSection<SprintReportMovedTask>;
  movedIn: SprintReportSection<SprintReportMovedTask>;
  remainingUnfinished: SprintReportSection<SprintReportTask>;
}

/** One working day of cumulative-flow stacks (GET /api/stats/flow). Queued
 *  todo includes backlog-status tasks; see db.get_cumulative_flow. */
export interface FlowDay {
  date: string;
  todo: number;
  inprogress: number;
  review: number;
  done: number;
}

export interface FlowStats {
  sprint: SprintConfig;
  days: FlowDay[];
}

/** One working day of sprint burndown (GET /api/sprints/{id}/burndown).
 *  remaining is null for future (unobserved) days; ideal is the linear
 *  committed->0 line. See backend/burndown.py. */
export interface BurndownDay {
  date: string;
  remaining: number | null;
  ideal: number;
}

export interface SprintBurndown {
  sprint: SprintConfig;
  days: BurndownDay[];
  committedPoints: number;
  completedPoints: number;
  todayIndex: number;
  onTrack: boolean | null;
  verdictReason: string;
}
