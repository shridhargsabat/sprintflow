import { useEffect, useRef, useState } from 'react';
import { Selector } from '@astryxdesign/core/Selector';
import { MultiSelector } from '@astryxdesign/core/MultiSelector';
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl';
import { TextInput } from '@astryxdesign/core/TextInput';
import { Button } from '@astryxdesign/core/Button';
import { GlassTooltip } from './GlassTooltip';
import { api, type Tag, type UserDirectoryEntry } from '../api';
import { GLASS_PANEL } from '../constants';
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

// Selector only emits null with hasClear (unused here), so null is dropped
// to satisfy the parent's string-only callbacks.
function ignoreNull(fn: (value: string) => void): (value: string | null) => void {
  return (value: string | null): void => {
    if (value !== null) fn(value);
  };
}

// Astryx screen #2: filter controls migrated to Selector/MultiSelector/
// SegmentedControl/TextInput/Button. Props, option-building, fail-soft
// fetching, and epic wiring are unchanged from the pre-migration FilterBar;
// only the rendered primitives changed.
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
  // Tooltip-hide observer for the Who menu (kept from the custom-Dropdown
  // era): no-ops gracefully when the trigger exposes no button[aria-expanded].
  const whoWrapRef = useRef<HTMLDivElement>(null);
  const [whoOpen, setWhoOpen] = useState(false);
  const priorities: PriorityFilter[] = ['all', 'critical', 'high', 'medium', 'low'];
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
            <Selector
              label="Filter by sprint"
              isLabelHidden
              value={sprintFilter}
              onChange={ignoreNull(onSprintFilterChange)}
              options={sprintOptions}
              size="sm"
              variant="secondary"
            />
          </div>

          <div className="relative flex-1 max-w-xs min-w-[160px]">
            <GlassTooltip label="Search tasks, IDs, tags" position="bottom" className="block w-full">
              <TextInput
                label="Search tasks, IDs, tags"
                isLabelHidden
                type="search"
                startIcon="search"
                hasClear
                value={searchQuery}
                onChange={onSearchQueryChange}
                placeholder="Search tasks, IDs, tags..."
                size="sm"
                autoCapitalize="none"
                hasAutoCorrect={false}
                hasSpellCheck={false}
              />
            </GlassTooltip>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <SegmentedControl
            value={priorityFilter}
            onChange={(v: string) => onPriorityFilterChange(v as PriorityFilter)}
            label="Filter by priority"
            size="sm"
          >
            {priorities.map(p => (
              <SegmentedControlItem
                key={p}
                value={p}
                label={p === 'all' ? 'All' : p[0].toUpperCase() + p.slice(1)}
              />
            ))}
          </SegmentedControl>

          <div className="shrink-0 min-w-36" ref={whoWrapRef}>
            <GlassTooltip label="Filter by assignee" position="bottom" className="block w-full" hide={whoOpen}>
              <Selector
                label="Filter by assignee"
                isLabelHidden
                value={assigneeFilter}
                onChange={ignoreNull(onAssigneeFilterChange)}
                hasSearch
                searchPlaceholder="Search people…"
                placeholder="Who: Everyone"
                size="sm"
                variant="secondary"
                options={[
                  { value: 'all', label: 'Who: Everyone' },
                  { type: 'section', title: 'Team members', options: team.map(m => ({ value: m.id, label: m.linkedUser ? `${m.name} · ${m.linkedUser.email}` : m.name })) },
                  { type: 'section', title: 'Login users', options: directory.map(u => ({ value: `user:${u.id}`, label: `${u.name} · ${u.email}` })) }
                ]}
              />
            </GlassTooltip>
          </div>

          {masterTags.length > 0 && (
            <div className="shrink-0 min-w-36">
              <GlassTooltip label="Filter by tags (match any)" position="bottom" className="block w-full">
                <MultiSelector
                  label="Filter by tags"
                  isLabelHidden
                  value={tagFilter}
                  onChange={onTagFilterChange}
                  hasSearch
                  searchPlaceholder="Search tags…"
                  placeholder="Tags: All"
                  size="sm"
                  variant="secondary"
                  options={masterTags.map(t => ({ value: t.name, label: `${t.name} (${t.taskCount ?? 0})` }))}
                />
              </GlassTooltip>
            </div>
          )}

          {hasActiveFilters && (
            <Button label="Clear" variant="ghost" size="sm" onClick={handleClearFilters} />
          )}
          {epicFilter !== 'all' && !hasActiveFilters && (
            <Button label="Clear" variant="ghost" size="sm" onClick={handleClearFilters} />
          )}
        </div>
        {epics.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 w-full">
            <div className="shrink-0 min-w-44">
              <GlassTooltip label="Filter by epic" position="bottom" className="block w-full">
                <Selector
                  label="Filter by epic"
                  isLabelHidden
                  value={epicFilter}
                  onChange={ignoreNull(handleEpicFilterChange)}
                  hasSearch
                  searchPlaceholder="Search epics…"
                  size="sm"
                  variant="secondary"
                  options={[
                    { value: 'all', label: 'Epic: All' },
                    ...epics.map(e => ({
                      value: e.id,
                      label: `Epic: ${e.name} (${e.taskCount ?? 0})`
                    }))
                  ]}
                />
              </GlassTooltip>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
