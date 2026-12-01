import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { Search } from 'lucide-react';
import Dropdown from './Dropdown';
import { GlassTooltip } from './GlassTooltip';
import { api, type Tag, type UserDirectoryEntry } from '../api';
import { GLASS_PANEL, GLASS_PILL } from '../constants';
import { formatShortDate } from '../utils/format';
import { resolveSprintName } from '../utils/sprint';
import type { PriorityFilter, SprintConfig, TeamMember } from '../types';

/** Minimal epic shape (self-contained: shared types/api modules are merge-frozen). */
export interface EpicFilterOption {
  id: string;
  name: string;
  color: string | null;
  taskCount?: number;
}

const EPIC_FILTER_API_BASE: string =
  (import.meta.env.VITE_API_URL as string | undefined) || '/api';

/** CustomEvent name fired on every epic-filter change (parent merge wiring). */
export const EPIC_FILTER_EVENT = 'sprintflow:epic-filter';

function epicFilterToken(): string | null {
  try {
    return localStorage.getItem('sf_token');
  } catch {
    return null;
  }
}

/** Self-contained epic master fetch (fail-soft: callers hide on throw). */
export async function fetchEpicFilterOptions(): Promise<EpicFilterOption[]> {
  const token = epicFilterToken();
  const res = await fetch(`${EPIC_FILTER_API_BASE}/epics`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined
  });
  if (!res.ok) throw new Error(`Epics load failed (${res.status})`);
  return res.json() as Promise<EpicFilterOption[]>;
}

/**
 * Task-id -> epic-id map for client-side board filtering (parent wiring).
 * Built from each epic's progress payload (task_ids), so no task-schema
 * change is needed. Tasks absent from the map have no epic.
 */
export async function fetchEpicTaskMap(): Promise<Map<string, string>> {
  const token = epicFilterToken();
  const headers = token ? { Authorization: `Bearer ${token}` } : undefined;
  const epics = await fetchEpicFilterOptions();
  const map = new Map<string, string>();
  await Promise.all(
    epics.map(async e => {
      const res = await fetch(
        `${EPIC_FILTER_API_BASE}/epics/${encodeURIComponent(e.id)}/progress`,
        { headers }
      );
      if (!res.ok) return;
      const data = (await res.json()) as { task_ids?: string[] };
      for (const tid of data.task_ids ?? []) map.set(tid, e.id);
    })
  );
  return map;
}

export interface FilterBarProps {
  sprintFilter: string;
  onSprintFilterChange: (value: string) => void;
  sprints: SprintConfig[];
  searchQuery: string;
  onSearchQueryChange: (value: string) => void;
  priorityFilter: PriorityFilter;
  onPriorityFilterChange: (value: PriorityFilter) => void;
  assigneeFilter: string;
  onAssigneeFilterChange: (value: string) => void;
  tagFilter: string[];
  onTagFilterChange: (value: string[]) => void;
  team: TeamMember[];
  hasActiveFilters: boolean;
  onClearFilters: () => void;
  /** Optional controlled epic filter ('all' = no filtering). Uncontrolled by default. */
  epicFilter?: string;
  onEpicFilterChange?: (value: string) => void;
}

export default function FilterBar({
  sprintFilter,
  onSprintFilterChange,
  sprints,
  searchQuery,
  onSearchQueryChange,
  priorityFilter,
  onPriorityFilterChange,
  assigneeFilter,
  onAssigneeFilterChange,
  tagFilter,
  onTagFilterChange,
  team,
  hasActiveFilters,
  onClearFilters,
  epicFilter: epicFilterProp,
  onEpicFilterChange,
}: FilterBarProps) {
  // Sprint options always come from the LIVE sprints list (ids as values, so a
  // Sprint Settings rename keeps every stored task linked). When the list is
  // empty (backend unreachable), the current selection is kept as its own
  // option instead of hardcoded names.
  const sprintOptions = [
    { value: 'all', label: 'All Sprints & Backlog' },
    ...sprints.map(s => ({
      value: s.id,
      label: `${s.name} (${formatShortDate(s.startDate)} – ${formatShortDate(s.endDate)})${s.status === 'active' ? ' • Active' : ''}`
    })),
    { value: 'Backlog', label: 'Unassigned Backlog' }
  ];
  if (sprintFilter !== 'all' && sprintFilter !== 'Backlog' && !sprintOptions.some(o => o.value === sprintFilter)) {
    sprintOptions.splice(1, 0, { value: sprintFilter, label: resolveSprintName(sprints, sprintFilter) });
  }
  // Dropdown exposes no open-state callback, so observe its trigger button's
  // aria-expanded attribute: hides the "Filter by assignee" tooltip bubble
  // while the Who menu is open (covers click toggle, option select, Escape,
  // Tab, and outside-click closes without stale state).
  const whoWrapRef = useRef<HTMLDivElement>(null);
  const [whoOpen, setWhoOpen] = useState(false);
  const priorities: PriorityFilter[] = ['all', 'critical', 'high', 'medium', 'low'];
  const prioRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const onPrioKeyDown = (e: KeyboardEvent, idx: number): void => {
    let next: number | null = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') next = (idx + 1) % priorities.length;
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') next = (idx - 1 + priorities.length) % priorities.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = priorities.length - 1;
    if (next === null) return;
    e.preventDefault();
    onPriorityFilterChange(priorities[next]);
    prioRefs.current[next]?.focus();
  };
  const [directory, setDirectory] = useState<UserDirectoryEntry[]>([]);
  const [masterTags, setMasterTags] = useState<Tag[]>([]);
  const [epics, setEpics] = useState<EpicFilterOption[]>([]);
  // Self-contained epic selection: controlled when the parent passes
  // epicFilter, otherwise internal state (still fires a window event so the
  // board can filter client-side once the parent wires a listener).
  const [epicInternal, setEpicInternal] = useState<string>('all');
  const epicFilter = epicFilterProp ?? epicInternal;
  const handleEpicFilterChange = (value: string): void => {
    setEpicInternal(value);
    onEpicFilterChange?.(value);
    try {
      window.dispatchEvent(new CustomEvent<string>(EPIC_FILTER_EVENT, { detail: value }));
    } catch {
      /* non-DOM runtimes: controlled prop still works */
    }
  };
  const handleClearFilters = (): void => {
    setEpicInternal('all');
    onEpicFilterChange?.('all');
    onClearFilters();
  };
  useEffect(() => {
    let cancelled = false;
    api.listTags()
      .then(ts => { if (!cancelled) setMasterTags(ts); })
      .catch(() => { /* fail-soft: tag filter hides when the master is unreachable */ });
    return () => { cancelled = true; };
  }, []);
  useEffect(() => {
    let cancelled = false;
    api.listUserDirectory()
      .then(users => { if (!cancelled) setDirectory(users); })
      .catch(() => { /* fail-soft: Who filter keeps member-only options */ });
    return () => { cancelled = true; };
  }, []);
  useEffect(() => {
    let cancelled = false;
    fetchEpicFilterOptions()
      .then(list => { if (!cancelled) setEpics(list); })
      .catch(() => { /* fail-soft: epic filter hides when unreachable */ });
    return () => { cancelled = true; };
  }, []);
  useEffect(() => {
    const btn = whoWrapRef.current?.querySelector('button[aria-expanded]');
    if (!btn) return;
    const sync = (): void => setWhoOpen(btn.getAttribute('aria-expanded') === 'true');
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(btn, { attributes: true, attributeFilter: ['aria-expanded'] });
    return () => obs.disconnect();
  }, []);
  return (
    <section className="max-w-[1440px] mx-auto px-4 sm:px-6 pt-4">
      <div className={`lg-enter lg-delay-1 rounded-[24px] px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 ${GLASS_PANEL}`}>
        <div className="flex flex-wrap items-center gap-2.5 flex-1 min-w-[240px]">
          <div className="shrink-0 min-w-44">
            <Dropdown
              value={sprintFilter}
              onChange={onSprintFilterChange}
              options={sprintOptions}
              ariaLabel="Filter by sprint"
              className={`inline-flex w-full items-center justify-between gap-2 rounded-full px-3.5 py-1.5 text-xs font-semibold cursor-pointer ${GLASS_PILL}`}
            />
          </div>

          <div className="relative flex-1 max-w-xs min-w-[160px]">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none z-10" />
            <GlassTooltip label="Search tasks, IDs, tags" position="bottom" className="block w-full">
              <input
                type="search"
                value={searchQuery}
                onChange={e => onSearchQueryChange(e.target.value)}
                placeholder="Search tasks, IDs, tags..."
                aria-label="Search tasks, IDs, tags"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                className={`w-full pl-9 pr-3.5 py-1.5 rounded-full text-xs field-text placeholder-slate-500 dark:placeholder-slate-400 ${GLASS_PILL}`}
              />
            </GlassTooltip>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 bg-slate-900/[0.05] dark:bg-white/[0.06] p-1 rounded-full border border-white/55 dark:border-white/10" role="radiogroup" aria-label="Filter by priority">
            {priorities.map((p, i) => (
              <GlassTooltip
                key={p}
                label={p === 'all' ? 'Show all priorities' : `Show ${p} priority only`}
                position="bottom"
              >
                <button
                  type="button"
                  role="radio"
                  aria-checked={priorityFilter === p}
                  ref={(el) => { prioRefs.current[i] = el; }}
                  onClick={() => onPriorityFilterChange(p)}
                  onKeyDown={(e) => onPrioKeyDown(e, i)}
                  className={`px-3 py-1 rounded-full text-[11px] capitalize transition-all ${
                    priorityFilter === p
                      ? 'font-semibold bg-white/90 dark:bg-white/20 text-blue-600 dark:text-white shadow-sm'
                      : 'font-medium text-slate-600 dark:text-slate-300'
                  }`}
                >
                  {p}
                </button>
              </GlassTooltip>
            ))}
          </div>

          <div className="shrink-0 min-w-36" ref={whoWrapRef}>
            <GlassTooltip label="Filter by assignee" position="bottom" className="block w-full" hide={whoOpen}>
              <Dropdown
                value={assigneeFilter}
                onChange={onAssigneeFilterChange}
                searchable
                searchPlaceholder="Search people…"
                options={[{ value: 'all', label: 'Who: Everyone' }, ...team.map(m => ({ value: m.id, label: m.linkedUser ? `${m.name} · ${m.linkedUser.email}` : m.name, group: 'Team members' })), ...directory.map(u => ({ value: `user:${u.id}`, label: `${u.name} · ${u.email}`, group: 'Login users' }))]}
                className={`inline-flex w-full items-center justify-between gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium cursor-pointer ${GLASS_PILL}`}
              />
            </GlassTooltip>
          </div>

          {masterTags.length > 0 && (
            <div className="shrink-0 min-w-36">
              <GlassTooltip label="Filter by tags (match any)" position="bottom" className="block w-full">
                <Dropdown
                  multi
                  value={tagFilter}
                  onChange={onTagFilterChange}
                  searchable
                  searchPlaceholder="Search tags…"
                  placeholder="Tags: All"
                  options={masterTags.map(t => ({ value: t.name, label: `${t.name} (${t.taskCount ?? 0})` }))}
                  className={`inline-flex w-full items-center justify-between gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium cursor-pointer ${GLASS_PILL}`}
                />
              </GlassTooltip>
            </div>
          )}

          {hasActiveFilters && (
            <button type="button" onClick={handleClearFilters} className="px-3 py-1.5 rounded-full text-xs font-semibold text-blue-600 dark:text-blue-300 hover:bg-blue-500/10">
              Clear
            </button>
          )}
          {epicFilter !== 'all' && !hasActiveFilters && (
            <button type="button" onClick={handleClearFilters} className="px-3 py-1.5 rounded-full text-xs font-semibold text-blue-600 dark:text-blue-300 hover:bg-blue-500/10">
              Clear
            </button>
          )}
        </div>
        {epics.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 w-full">
            <div className="shrink-0 min-w-44">
              <GlassTooltip label="Filter by epic" position="bottom" className="block w-full">
                <Dropdown
                  value={epicFilter}
                  onChange={handleEpicFilterChange}
                  searchable
                  searchPlaceholder="Search epics…"
                  options={[
                    { value: 'all', label: 'Epic: All' },
                    ...epics.map(e => ({
                      value: e.id,
                      label: `Epic: ${e.name} (${e.taskCount ?? 0})`
                    }))
                  ]}
                  className={`inline-flex w-full items-center justify-between gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium cursor-pointer ${GLASS_PILL}`}
                />
              </GlassTooltip>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
