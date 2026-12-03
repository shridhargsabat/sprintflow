import React, { useEffect, useRef, useState } from 'react';
import { Selector } from '@astryxdesign/core/Selector';
import { MultiSelector } from '@astryxdesign/core/MultiSelector';
import type { MultiSelectorChange } from '@astryxdesign/core/MultiSelector';
import { TextInput } from '@astryxdesign/core/TextInput';
import { TextArea } from '@astryxdesign/core/TextArea';
import { Button } from '@astryxdesign/core/Button';
import Calendar from './Calendar';
import { Modal } from './Modal';
import { EyebrowBadge } from './EyebrowBadge';
import { ErrorBanner } from './ErrorBanner';
import { ProofreadButton } from './ProofreadButton';
import { api, type Tag, type TaskTemplate, type UserDirectoryEntry } from '../api';
import { usePermissions } from '../auth/usePermissions';
import { TemplatesModal } from './TemplatesModal';
import { DEFAULT_POINTS_SCALE, STATUS_COLUMNS } from '../constants';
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

// Selector only emits null with hasClear (unused here), so null is dropped
// to satisfy the string-only form setters.
function onString(fn: (value: string) => void): (value: string | null) => void {
  return (value: string | null): void => {
    if (value !== null) fn(value);
  };
}


// Astryx screen #4: form fields migrated to Selector/MultiSelector/
// TextInput/TextArea/Button with visible built-in labels. State, effects,
// option-building, fail-soft fetching, epic wiring, and submit logic are
// unchanged; only the rendered primitives changed. Kept native: the due-date
// Calendar (custom component), the rose Delete Task text button, and the
// Manage link (no Astryx text-link equivalent).
export function TaskModal({ task, defaultStatus, defaultSprint, sprints, team, pointsScale, onClose, onSave, onDelete }: TaskModalProps) {
  const { can } = usePermissions();
  const canManage = can('team.manage');
  const [pickerError, setPickerError] = useState<string | null>(null);
  const [extraMembers, setExtraMembers] = useState<TeamMember[]>([]);
  const [title, setTitle] = useState<string>(task ? task.title : '');
  const [description, setDescription] = useState<string>(task ? task.description || '' : '');
  // Proofread state (TaskComments pattern): title and description are independent.
  const [titleFixing, setTitleFixing] = useState<'fix' | 'improve' | null>(null);
  const titleGen = useRef<number>(0);
  const [titlePreFix, setTitlePreFix] = useState<string | null>(null);
  const [titleFixError, setTitleFixError] = useState<string | null>(null);
  const [descFixing, setDescFixing] = useState<'fix' | 'improve' | null>(null);
  const descGen = useRef<number>(0);
  const [descPreFix, setDescPreFix] = useState<string | null>(null);
  const [descFixError, setDescFixError] = useState<string | null>(null);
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
    // Programmatic fill bypasses the onChange handlers, so clear stale
    // proofread Undo state + error banners explicitly.
    setTitlePreFix(null);
    setTitleFixError(null);
    setDescPreFix(null);
    setDescFixError(null);
    titleGen.current++;
    descGen.current++;
    setTitle(tpl.title_prefix);
    setDescription(tpl.description);
    setPoints(Number(tpl.points) || defaultPointsFor(scale));
    setPriority(tpl.priority);
    setTags([...tpl.tags]);
  };

  const createMemberFromQuery = async (name: string): Promise<void> => {
    setPickerError(null);
    try {
      const created = await api.addMember({ name, role: 'Engineer' });
      setExtraMembers(prev => [...prev, created]);
      setAssigneeKeys(prev => [...prev, `member:${created.id}`]);
    } catch (e) {
      setPickerError(e instanceof Error ? `Couldn't add member: ${e.message}` : `Couldn't add member`);
    }
  };

  const createTagFromQuery = async (name: string): Promise<void> => {
    setPickerError(null);
    try {
      const created = await api.createTag({ name });
      setMasterTags(prev => (prev === null ? [created] : [...prev, created]));
      setTags(prev => [...prev, created.name]);
    } catch (e) {
      setPickerError(e instanceof Error ? `Couldn't add tag: ${e.message}` : `Couldn't add tag`);
    }
  };

  const handleAssigneeChange = (value: string[], change?: MultiSelectorChange): void => {
    if (change !== undefined && change.type === 'create') {
      void createMemberFromQuery(change.query);
      return;
    }
    setAssigneeKeys(value);
  };

  const handleTagsChange = (value: string[], change?: MultiSelectorChange): void => {
    if (change !== undefined && change.type === 'create') {
      void createTagFromQuery(change.query);
      return;
    }
    setTags(value);
  };

  const assigneeOptions = [
    {
      type: 'section' as const,
      title: 'Team members',
      options: [...team, ...extraMembers].map(m => ({
        value: `member:${m.id}`,
        label: `${m.name} (${m.role || 'Team'})${m.linkedUser ? ` · ${m.linkedUser.email}` : ''}`
      }))
    },
    ...(dirFailed ? [] : [{
      type: 'section' as const,
      title: 'Login users',
      options: directory.map(u => ({
        value: `user:${u.id}`,
        label: `${u.name} (${u.email})`
      }))
    }])
  ];

  const handleFixTitle = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (title.trim().length < 3 || titleFixing) return;
    const submitGen = titleGen.current;
    setTitleFixing(mode);
    setTitleFixError(null);
    try {
      const { corrected } = await api.proofreadText(title, mode);
      if (titleGen.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== title) {
        if (titlePreFix === null) setTitlePreFix(title);
        setTitle(corrected);
      }
    } catch {
      if (titleGen.current === submitGen) setTitleFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setTitleFixing(null);
    }
  };

  const handleUndoTitleFix = (): void => {
    if (titlePreFix === null) return;
    setTitle(titlePreFix);
    setTitlePreFix(null);
    titleGen.current++;
  };

  const handleFixDescription = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (description.trim().length < 3 || descFixing) return;
    const submitGen = descGen.current;
    setDescFixing(mode);
    setDescFixError(null);
    try {
      const { corrected } = await api.proofreadText(description, mode);
      if (descGen.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== description) {
        if (descPreFix === null) setDescPreFix(description);
        setDescription(corrected);
      }
    } catch {
      if (descGen.current === submitGen) setDescFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setDescFixing(null);
    }
  };

  const handleUndoDescriptionFix = (): void => {
    if (descPreFix === null) return;
    setDescription(descPreFix);
    setDescPreFix(null);
    descGen.current++;
  };

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();
    if (!title.trim()) return;
    setTitlePreFix(null);
    setTitleFixError(null);
    setDescPreFix(null);
    setDescFixError(null);
    titleGen.current++;
    descGen.current++;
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
              {canManageTemplates && (
                <div className="flex items-center justify-end mb-1">
                  <button type="button" onClick={() => setShowTemplates(true)} className="text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline">Manage</button>
                </div>
              )}
              <Selector
                label="Start from template"
                value=""
                onChange={onString(handleSelectTemplate)}
                options={templates.map(t => ({ value: String(t.id), label: t.name }))}
                placeholder="No template — blank task"
              />
            </div>
          )}
          <div data-testid="proofread-field-title">
            <TextInput
              label="Task Title (What)"
              isRequired
              value={title}
              onChange={v => { setTitle(v); setTitlePreFix(null); titleGen.current++; }}
            />
            {titleFixError && (
              <p role="alert" data-testid="proofread-error" className="mt-1 text-sm text-rose-600 dark:text-rose-400">{titleFixError}</p>
            )}
            <div className="mt-1.5 flex items-center gap-2 flex-wrap justify-end">
              <ProofreadButton mode="fix" disabled={title.trim().length < 3 || title.length > 2000 || titleFixing !== null} loading={titleFixing === 'fix'} onFix={() => { void handleFixTitle('fix'); }} />
              <ProofreadButton mode="improve" disabled={title.trim().length < 3 || title.length > 2000 || titleFixing !== null} loading={titleFixing === 'improve'} onFix={() => { void handleFixTitle('improve'); }} />
              {titlePreFix !== null && (
                <button
                  type="button"
                  onClick={handleUndoTitleFix}
                  data-testid="proofread-undo"
                  className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline px-1 py-2 pointer-coarse:min-h-[44px]"
                >
                  Undo
                </button>
              )}
            </div>
          </div>
          <div data-testid="proofread-field-description">
            <TextArea
              label="Description"
              rows={2}
              value={description}
              onChange={v => { setDescription(v); setDescPreFix(null); descGen.current++; }}
            />
            {descFixError && (
              <p role="alert" data-testid="proofread-error" className="mt-1 text-sm text-rose-600 dark:text-rose-400">{descFixError}</p>
            )}
            <div className="mt-1.5 flex items-center gap-2 flex-wrap justify-end">
              <ProofreadButton mode="fix" disabled={description.trim().length < 3 || description.length > 2000 || descFixing !== null} loading={descFixing === 'fix'} onFix={() => { void handleFixDescription('fix'); }} />
              <ProofreadButton mode="improve" disabled={description.trim().length < 3 || description.length > 2000 || descFixing !== null} loading={descFixing === 'improve'} onFix={() => { void handleFixDescription('improve'); }} />
              {descPreFix !== null && (
                <button
                  type="button"
                  onClick={handleUndoDescriptionFix}
                  data-testid="proofread-undo"
                  className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline px-1 py-2 pointer-coarse:min-h-[44px]"
                >
                  Undo
                </button>
              )}
            </div>
          </div>
          <div>
            <MultiSelector
              label="Assignee (Who)"
              value={assigneeKeys}
              onChange={handleAssigneeChange}
              options={assigneeOptions}
              placeholder="Select assignees…"
              hasSearch
              searchPlaceholder="Search people…"
              hasCreate={canManage}
              triggerDisplay="labels"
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
              <Selector
                label="Status"
                value={status}
                onChange={(v: string | null) => { if (v !== null) setStatus(v as TaskStatus); }}
                options={STATUS_COLUMNS.map(s => ({ value: s.id, label: s.label }))}
              />
            </div>
            <div>
              <Selector
                label="Priority"
                value={priority}
                onChange={(v: string | null) => { if (v !== null) setPriority(v as TaskPriority); }}
                options={[
                  { value: 'critical', label: 'Critical' },
                  { value: 'high', label: 'High' },
                  { value: 'medium', label: 'Medium' },
                  { value: 'low', label: 'Low' }
                ]}
              />
            </div>
            <div>
              <Selector
                label="Sprint"
                value={sprint}
                onChange={onString(setSprint)}
                options={(() => {
                  const open = sprints.filter(s => s.status !== 'closed');
                  const opts = open.map(s => ({ value: s.id, label: `${s.name}${s.status === 'active' ? ' • Active' : ''}` }));
                  if (sprint !== '' && !opts.some(o => o.value === sprint) && sprint !== 'Backlog') {
                    opts.unshift({ value: sprint, label: `${resolveSprintName(sprints, sprint)} (closed)` });
                  }
                  opts.push({ value: 'Backlog', label: 'Backlog' });
                  return opts;
                })()}
              />
            </div>
            {!epicsFailed && epics !== null && (
              <div>
                <label id="task-epic-label" className="flex items-center gap-1.5 text-xs font-semibold mb-1">
                  Epic
                  <span
                    aria-hidden="true"
                    title={epicId === '' ? 'No epic' : 'Selected epic color'}
                    className={`inline-block w-2.5 h-2.5 rounded-full ${selectedEpicColor && selectedEpicColor.startsWith('bg-') ? selectedEpicColor : 'bg-slate-400/70'}`}
                    style={selectedEpicColor && !selectedEpicColor.startsWith('bg-') ? { backgroundColor: selectedEpicColor } : undefined}
                  />
                </label>
                <Selector
                  label="Epic"
                  isLabelHidden
                  value={epicId}
                  onChange={onString(setEpicId)}
                  options={[
                    { value: '', label: 'None' },
                    ...epics.map(e => ({ value: e.id, label: `${e.id} · ${e.name}` }))
                  ]}
                />
              </div>
            )}
            <div>
              <Selector
                label="Story Pts"
                value={String(points)}
                onChange={onString((v) => setPoints(Number(v)))}
                options={(() => {
                  const opts = scale.map(pt => ({ value: String(pt), label: `${pt} ${pt === 1 ? 'pt' : 'pts'}` }));
                  // A task saved under an older scale keeps its value: keep it
                  // selectable so editing never silently drops it (tags pattern).
                  if (!scale.includes(points)) {
                    opts.unshift({ value: String(points), label: `${points} ${points === 1 ? 'pt' : 'pts'} (custom)` });
                  }
                  return opts;
                })()}
              />
            </div>
          </div>
          <div>
            {tagsFailed || (masterTags !== null && masterTags.length === 0) ? (
              <TextInput
                label="Workstream / Tags"
                value={tags.join(', ')}
                onChange={v => setTags(v.split(',').map(s => s.trim()).filter(s => s !== ''))}
                placeholder="Comma-separated tags (must match master list)"
              />
            ) : (
              <MultiSelector
                label="Workstream / Tags"
                value={tags}
                onChange={handleTagsChange}
                hasSearch
                searchPlaceholder="Search tags…"
                hasCreate={canManage}
                triggerDisplay="labels"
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
              <Button label="Cancel" variant="secondary" size="sm" onClick={onClose} className="pointer-coarse:min-h-[44px]" />
              <Button label="Save Task" variant="primary" size="sm" type="submit" className="pointer-coarse:min-h-[44px]" />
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
