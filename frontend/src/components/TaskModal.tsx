import React, { useEffect, useState } from 'react';
import Dropdown, { type DropdownOption } from './Dropdown';
import Calendar from './Calendar';
import { Modal } from './Modal';
import { EyebrowBadge } from './EyebrowBadge';
import { ErrorBanner } from './ErrorBanner';
import { api, type Tag, type TaskTemplate, type UserDirectoryEntry } from '../api';
import { usePermissions } from '../auth/usePermissions';
import { TemplatesModal } from './TemplatesModal';
import { GLASS_PILL, DEFAULT_POINTS_SCALE, STATUS_COLUMNS } from '../constants';
import { resolveSprintName } from '../utils/sprint';
import type { AssigneeRef, AssigneeType, SprintConfig, Task, TaskFormValues, TaskPriority, TaskStatus, TeamMember } from '../types';

/** Minimal epic shape (self-contained: the shared types/api modules are merge-frozen). */
interface EpicOption {
  id: string;
  name: string;
  color: string | null;
}

const EPICS_API_BASE: string = (import.meta.env.VITE_API_URL as string | undefined) || '/api';

function epicsToken(): string | null {
  try {
    return localStorage.getItem('sf_token');
  } catch {
    return null;
  }
}

async function fetchEpicsList(): Promise<EpicOption[]> {
  const token = epicsToken();
  const res = await fetch(`${EPICS_API_BASE}/epics`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined
  });
  if (!res.ok) throw new Error(`Epics load failed (${res.status})`);
  return res.json() as Promise<EpicOption[]>;
}

async function fetchTaskEpicId(taskId: string): Promise<string | null> {
  const token = epicsToken();
  const res = await fetch(`${EPICS_API_BASE}/tasks/${encodeURIComponent(taskId)}/epic`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined
  });
  if (!res.ok) throw new Error(`Task epic load failed (${res.status})`);
  const data = (await res.json()) as { epic_id: string | null };
  return data.epic_id;
}

async function patchTaskEpic(taskId: string, epicId: string | null): Promise<void> {
  const token = epicsToken();
  const res = await fetch(`${EPICS_API_BASE}/tasks/${encodeURIComponent(taskId)}/epic`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify({ epic_id: epicId })
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Epic update failed (${res.status})`);
  }
}

interface TaskModalProps {
  task: Task | null;
  defaultStatus: TaskStatus;
  defaultSprint: string;
  sprints: SprintConfig[];
  team: TeamMember[];
  pointsScale?: number[];
  onClose: () => void;
  onSave: (values: TaskFormValues) => void;
  onDelete: (taskId: string) => void;
}

function defaultPointsFor(scale: number[]): number {
  return scale.includes(3) ? 3 : scale[0] ?? 3;
}

/**
 * Normalize a stored sprint ref (stable id, or a legacy pre-rename name) to
 * the option value the picker uses — always a sprint id, or 'Backlog'.
 */
function toSprintOptionValue(sprints: SprintConfig[], ref: string): string {
  if (ref === 'Backlog') return 'Backlog';
  const byId = sprints.find(s => s.id === ref);
  if (byId) return byId.id;
  const byName = sprints.find(s => s.name === ref);
  if (byName) return byName.id;
  return ref;
}

export function TaskModal({ task, defaultStatus, defaultSprint, sprints, team, pointsScale, onClose, onSave, onDelete }: TaskModalProps) {
  const { can } = usePermissions();
  const canManage = can('team.manage');
  const [pickerError, setPickerError] = useState<string | null>(null);
  const [extraMembers, setExtraMembers] = useState<TeamMember[]>([]);
  const [title, setTitle] = useState<string>(task ? task.title : '');
  const [description, setDescription] = useState<string>(task ? task.description || '' : '');
  const [assigneeKeys, setAssigneeKeys] = useState<string[]>(() =>
    (task?.assignees ?? []).map(a => `${a.type}:${String(a.id)}`)
  );
  const [directory, setDirectory] = useState<UserDirectoryEntry[]>([]);
  const [dirFailed, setDirFailed] = useState<boolean>(false);
  const [dueDate, setDueDate] = useState<string>(task ? task.dueDate : '2026-12-02');
  const [status, setStatus] = useState<TaskStatus>(task ? task.status : defaultStatus);
  const [priority, setPriority] = useState<TaskPriority>(task ? task.priority : 'medium');
  const [sprint, setSprint] = useState<string>(() => {
    if (task) return toSprintOptionValue(sprints, task.sprint);
    if (defaultStatus === 'backlog') return 'Backlog';
    const normalized = toSprintOptionValue(sprints, defaultSprint);
    // Live-list-derived default: a stale/unknown default falls back to the
    // first live sprint id instead of a hardcoded name.
    if (normalized !== 'Backlog' && !sprints.some(s => s.id === normalized)) {
      return sprints.length > 0 ? sprints[0].id : normalized;
    }
    return normalized;
  });
  const scale = (pointsScale && pointsScale.length > 0 ? pointsScale : DEFAULT_POINTS_SCALE);
  const [points, setPoints] = useState<number>(task ? Number(task.points || 3) : defaultPointsFor(scale));
  const [tags, setTags] = useState<string[]>(task ? [...(task.tags ?? [])] : ['Frontend']);
  const [masterTags, setMasterTags] = useState<Tag[] | null>(null);
  const [tagsFailed, setTagsFailed] = useState<boolean>(false);
  // Epic picker (self-contained): '' = None. Hidden until the epic master loads.
  const [epics, setEpics] = useState<EpicOption[] | null>(null);
  const [epicId, setEpicId] = useState<string>('');
  const [epicInitial, setEpicInitial] = useState<string | null>(null);
  const [epicsFailed, setEpicsFailed] = useState<boolean>(false);
  const [templates, setTemplates] = useState<TaskTemplate[]>([]);
  const [templatesFailed, setTemplatesFailed] = useState<boolean>(false);
  const [templateRefresh, setTemplateRefresh] = useState<number>(0);
  const [showTemplates, setShowTemplates] = useState<boolean>(false);
  // tasks.delete is held by admin+lead only — the lead+ gate (mirrors the API).
  const canManageTemplates = can('tasks.delete');

  // Fail-soft: if the tag master cannot load, fall back to a free-text input.
  useEffect(() => {
    let cancelled = false;
    api.listTags()
      .then(ts => { if (!cancelled) setMasterTags(ts); })
      .catch(() => { if (!cancelled) setTagsFailed(true); });
    return () => { cancelled = true; };
  }, []);

  // Fail-soft: if the directory cannot load, the picker offers team members only.
  useEffect(() => {
    let cancelled = false;
    api.listUserDirectory()
      .then(users => { if (!cancelled) setDirectory(users); })
      .catch(() => { if (!cancelled) setDirFailed(true); });
    return () => { cancelled = true; };
  }, []);

  // Fail-soft: epics master + the edited task's current epic; the picker
  // hides when unreachable so the form still works without epics.
  useEffect(() => {
    let cancelled = false;
    fetchEpicsList()
      .then(list => { if (!cancelled) setEpics(list); })
      .catch(() => { if (!cancelled) setEpicsFailed(true); });
    if (task) {
      fetchTaskEpicId(task.id)
        .then(current => {
          if (cancelled) return;
          setEpicId(current ?? '');
          setEpicInitial(current ?? '');
        })
        .catch(() => { if (!cancelled) setEpicInitial(''); });
    } else {
      setEpicInitial('');
    }
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Fail-soft: template picker hidden when the list cannot load (create mode only).
  useEffect(() => {
    if (task) return;
    let cancelled = false;
    api.listTemplates()
      .then(ts => { if (!cancelled) { setTemplates(ts); setTemplatesFailed(false); } })
      .catch(() => { if (!cancelled) setTemplatesFailed(true); });
    return () => { cancelled = true; };
  }, [task, templateRefresh]);

  const handleSelectTemplate = (idStr: string): void => {
    const tpl = templates.find(t => String(t.id) === idStr);
    if (!tpl) return;
    // Fill the form only — the user still reviews and submits explicitly.
    setTitle(tpl.title_prefix);
    setDescription(tpl.description);
    setPoints(Number(tpl.points) || defaultPointsFor(scale));
    setPriority(tpl.priority);
    setTags([...tpl.tags]);
  };

  const handleCreateMember = async (name: string): Promise<DropdownOption | null> => {
    setPickerError(null);
    try {
      const created = await api.addMember({ name, role: 'Engineer' });
      setExtraMembers(prev => [...prev, created]);
      return {
        value: `member:${created.id}`,
        label: `${created.name} (${created.role || 'Team'})`,
        group: 'Team members'
      };
    } catch (e) {
      setPickerError(e instanceof Error ? `Couldn't add member: ${e.message}` : `Couldn't add member`);
      return null;
    }
  };

  const handleCreateTag = async (name: string): Promise<DropdownOption | null> => {
    setPickerError(null);
    try {
      const created = await api.createTag({ name });
      setMasterTags(prev => (prev === null ? [created] : [...prev, created]));
      return { value: created.name, label: created.name };
    } catch (e) {
      setPickerError(e instanceof Error ? `Couldn't add tag: ${e.message}` : `Couldn't add tag`);
      return null;
    }
  };

  const assigneeOptions: DropdownOption[] = [
    ...[...team, ...extraMembers].map(m => ({
      value: `member:${m.id}`,
      label: `${m.name} (${m.role || 'Team'})${m.linkedUser ? ` · ${m.linkedUser.email}` : ''}`,
      group: 'Team members'
    })),
    ...(dirFailed ? [] : directory.map(u => ({
      value: `user:${u.id}`,
      label: `${u.name} (${u.email})`,
      group: 'Login users'
    })))
  ];

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();
    if (!title.trim()) return;
    const assignees: AssigneeRef[] = assigneeKeys.map(k => {
      const sep = k.indexOf(':');
      const type = k.slice(0, sep) as AssigneeType;
      const raw = k.slice(sep + 1);
      return { type, id: type === 'user' ? Number(raw) : raw };
    });
    onSave({
      id: task ? task.id : null,
      title: title.trim(),
      description: description.trim(),
      assignees,
      dueDate,
      status,
      priority,
      sprint,
      points: Number(points) || 3,
      tags,
      // Runtime-only: the shared form type is merge-frozen, so the selected
      // epic rides along for the parent's post-create PATCH wiring.
      ...(epicsFailed ? {} : { epicId: epicId === '' ? null : epicId })
    } as Parameters<typeof onSave>[0]);
    // Persist the epic link after the main save when it changed (edits only —
    // new tasks have no id yet, so the parent PATCHes post-create).
    if (task && !epicsFailed && epicInitial !== null && epicId !== epicInitial) {
      const next = epicId === '' ? null : epicId;
      patchTaskEpic(task.id, next).catch(e => {
        setPickerError(e instanceof Error ? `Couldn't save epic: ${e.message}` : `Couldn't save epic`);
      });
    }
  };

  const selectedEpicColor: string | null =
    epics?.find(e => e.id === epicId)?.color ?? null;

  return (
    <>
    <Modal
      onClose={onClose}
      labelledBy="task-modal-title"
      bodyClassName="p-6"
      title={
        <div className="flex items-center gap-2">
          <EyebrowBadge shrink={false}>{task ? task.id : 'NEW'}</EyebrowBadge>
          <h3 id="task-modal-title" className="text-base font-semibold">{task ? 'Edit Sprint Task' : 'Create Sprint Task'}</h3>
        </div>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4">
          {!task && !templatesFailed && templates.length > 0 && (
            <div>
              <div className="flex items-center justify-between mb-1">
                <label id="task-template-label" htmlFor="task-template" className="block text-xs font-semibold">Start from template</label>
                {canManageTemplates && (
                  <button type="button" onClick={() => setShowTemplates(true)} className="text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline">Manage</button>
                )}
              </div>
              <Dropdown
                id="task-template"
                labelledBy="task-template-label"
                value=""
                onChange={handleSelectTemplate}
                options={templates.map(t => ({ value: String(t.id), label: t.name }))}
                placeholder="No template — blank task"
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            </div>
          )}
          <div>
            <label htmlFor="task-title" className="block text-xs font-semibold mb-1">Task Title (What) *</label>
            <input id="task-title" type="text" required value={title} onChange={e => setTitle(e.target.value)} className="w-full px-3.5 py-2.5 rounded-2xl text-base md:text-sm bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text" />
          </div>
          <div>
            <label htmlFor="task-desc" className="block text-xs font-semibold mb-1">Description</label>
            <textarea id="task-desc" rows={2} value={description} onChange={e => setDescription(e.target.value)} className="w-full px-3.5 py-2.5 rounded-2xl text-base md:text-xs bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text" />
          </div>
          <div>
            <label id="task-assignee-label" htmlFor="task-assignee" className="block text-xs font-semibold mb-1">Assignee (Who)</label>
            <Dropdown
              multi
              searchable
              id="task-assignee"
              labelledBy="task-assignee-label"
              value={assigneeKeys}
              onChange={setAssigneeKeys}
              options={assigneeOptions}
              placeholder="Select assignees…"
              searchPlaceholder="Search people…"
              onCreateNew={canManage ? handleCreateMember : undefined}
              createLabel={(q) => `Add team member "${q}"`}
              className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
            />
          </div>
          <div>
            <label id="task-due-label" htmlFor="task-due" className="block text-xs font-semibold mb-1">Due Date (When) *</label>
            <Calendar
              id="task-due"
              labelledBy="task-due-label"
              value={dueDate}
              onChange={setDueDate}
              className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
            />
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <label id="task-status-label" htmlFor="task-status" className="block text-xs font-semibold mb-1">Status</label>
              <Dropdown
                id="task-status"
                labelledBy="task-status-label"
                value={status}
                onChange={(v) => setStatus(v as TaskStatus)}
                options={STATUS_COLUMNS.map(s => ({ value: s.id, label: s.label }))}
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-2.5 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            </div>
            <div>
              <label id="task-priority-label" htmlFor="task-priority" className="block text-xs font-semibold mb-1">Priority</label>
              <Dropdown
                id="task-priority"
                labelledBy="task-priority-label"
                value={priority}
                onChange={(v) => setPriority(v as TaskPriority)}
                options={[
                  { value: 'critical', label: 'Critical' },
                  { value: 'high', label: 'High' },
                  { value: 'medium', label: 'Medium' },
                  { value: 'low', label: 'Low' }
                ]}
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-2.5 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            </div>
            <div>
              <label id="task-sprint-label" htmlFor="task-sprint" className="block text-xs font-semibold mb-1">Sprint</label>
              <Dropdown
                id="task-sprint"
                labelledBy="task-sprint-label"
                value={sprint}
                onChange={setSprint}
                options={(() => {
                  const open = sprints.filter(s => s.status !== 'closed');
                  const opts = open.map(s => ({ value: s.id, label: `${s.name}${s.status === 'active' ? ' • Active' : ''}` }));
                  if (sprint !== '' && !opts.some(o => o.value === sprint) && sprint !== 'Backlog') {
                    opts.unshift({ value: sprint, label: `${resolveSprintName(sprints, sprint)} (closed)` });
                  }
                  opts.push({ value: 'Backlog', label: 'Backlog' });
                  return opts;
                })()}
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-2.5 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            </div>
            {!epicsFailed && epics !== null && (
              <div>
                <label id="task-epic-label" htmlFor="task-epic" className="flex items-center gap-1.5 text-xs font-semibold mb-1">
                  Epic
                  <span
                    aria-hidden="true"
                    title={epicId === '' ? 'No epic' : 'Selected epic color'}
                    className={`inline-block w-2.5 h-2.5 rounded-full ${selectedEpicColor && selectedEpicColor.startsWith('bg-') ? selectedEpicColor : 'bg-slate-400/70'}`}
                    style={selectedEpicColor && !selectedEpicColor.startsWith('bg-') ? { backgroundColor: selectedEpicColor } : undefined}
                  />
                </label>
                <Dropdown
                  id="task-epic"
                  labelledBy="task-epic-label"
                  value={epicId}
                  onChange={setEpicId}
                  options={[
                    { value: '', label: 'None' },
                    ...epics.map(e => ({ value: e.id, label: `${e.id} · ${e.name}` }))
                  ]}
                  className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-2.5 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
                />
              </div>
            )}
            <div>
              <label id="task-points-label" htmlFor="task-points" className="block text-xs font-semibold mb-1">Story Pts</label>
              <Dropdown
                id="task-points"
                labelledBy="task-points-label"
                value={String(points)}
                onChange={(v) => setPoints(Number(v))}
                options={(() => {
                  const opts = scale.map(pt => ({ value: String(pt), label: `${pt} ${pt === 1 ? 'pt' : 'pts'}` }));
                  // A task saved under an older scale keeps its value: keep it
                  // selectable so editing never silently drops it (tags pattern).
                  if (!scale.includes(points)) {
                    opts.unshift({ value: String(points), label: `${points} ${points === 1 ? 'pt' : 'pts'} (custom)` });
                  }
                  return opts;
                })()}
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-2.5 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            </div>
          </div>
          <div>
            <label id="task-tags-label" htmlFor="task-tags" className="block text-xs font-semibold mb-1">Workstream / Tags</label>
            {tagsFailed || (masterTags !== null && masterTags.length === 0) ? (
              <input
                id="task-tags"
                type="text"
                value={tags.join(', ')}
                onChange={e => setTags(e.target.value.split(',').map(s => s.trim()).filter(s => s !== ''))}
                placeholder="Comma-separated tags (must match master list)"
                className="w-full px-3.5 py-2 rounded-2xl text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            ) : (
              <Dropdown
                multi
                id="task-tags"
                labelledBy="task-tags-label"
                value={tags}
                onChange={setTags}
                searchable
                searchPlaceholder="Search tags…"
                onCreateNew={canManage ? handleCreateTag : undefined}
                createLabel={(q) => `Add tag "${q}"`}
                options={(() => {
                  const opts = (masterTags ?? []).map(t => ({ value: t.name, label: t.name }));
                  // While loading, or when the task holds legacy tags, keep the
                  // current values selectable so editing never loses them.
                  for (const current of tags) {
                    if (current !== '' && !opts.some(o => o.value === current)) {
                      opts.unshift({ value: current, label: masterTags === null ? current : `${current} (not in master)` });
                    }
                  }
                  return opts;
                })()}
                className="inline-flex w-full items-center justify-between gap-2 rounded-2xl px-3 py-2 text-base md:text-xs pointer-coarse:min-h-[44px] bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] shadow-[inset_0_2px_8px_rgba(15,23,42,0.10),inset_0_-1px_0_rgba(255,255,255,0.55)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.4)] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text"
              />
            )}
          </div>
          {pickerError && (
            <ErrorBanner>{pickerError}</ErrorBanner>
          )}
          <div className="pt-3 border-t border-slate-900/10 dark:border-white/10 flex items-center justify-between gap-2 flex-wrap">
            {task ? (
              <button type="button" onClick={() => onDelete(task.id)} className="px-4 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] text-rose-600 hover:bg-rose-500/10">Delete Task</button>
            ) : <div />}
            <div className="flex items-center gap-2">
              <button type="button" onClick={onClose} className={`px-4 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] ${GLASS_PILL}`}>Cancel</button>
              <button type="submit" className="px-5 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] bg-gradient-to-b from-[#0a84ff] to-[#0066dc] text-white">Save Task</button>
            </div>
          </div>
        </form>
    </Modal>
    {showTemplates && (
      <TemplatesModal
        onClose={() => setShowTemplates(false)}
        onChanged={() => setTemplateRefresh(n => n + 1)}
      />
    )}
    </>
  );
}
