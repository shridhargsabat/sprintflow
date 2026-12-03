import { useEffect, useMemo, useState } from 'react';
import { Flag } from 'lucide-react';
import {
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
  Tooltip as RechartsTooltip,
  ComposedChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Line
} from 'recharts';
import type { PriorityFilter, SprintBurndown, SprintConfig, Task, TaskPriority } from '../types';
import { api } from '../api';
import GlassTooltip from './GlassTooltip';
import { GlassChartTooltip } from './GlassChartTooltip';
import { CumulativeFlowChart } from './CumulativeFlowChart';
import { PRIORITY_META, GLASS_PANEL, GLASS_SUBCARD } from '../constants';
import { formatShortDate } from '../utils/format';

export interface DashboardChartsProps {
  tasks: Task[];
  totalPts: number;
  donePts: number;
  sprints: SprintConfig[];
  sprintFilter: string;
  activeSprintId: string | null;
  /** Sprint id for the cumulative-flow chart (active, else matched, else server default). */
  cfdSprintId: string | null | undefined;
  darkMode: boolean;
  onOpenKanban: (priority?: PriorityFilter) => void;
}

/**
 * MWG-M23: all recharts usage on the dashboard (Priority Mix pie, Sprint
 * Burndown area, Cumulative Flow) behind one lazy boundary. DashboardView
 * imports this via lazy() with a fixed-height skeleton fallback, so the
 * ~recharts payload leaves the initial chunk while KPIs/lists stay eager.
 * Moved verbatim from DashboardView — data memos included, props only carry
 * cheap primitives so the parent never touches recharts.
 *
 * Burndown (Batch 2, D-H1/D-H2): the old synthetic 3-point memo (arbitrary
 * 0.65 factor, self-fulfilling verdict, hardcoded Nov/Dec labels) is gone.
 * Remaining/ideal now come from GET /api/sprints/{id}/burndown, derived
 * from the task_activity status trail; failures fall back to an honest
 * 'Burndown unavailable' — never a fabricated curve.
 */
export default function DashboardCharts({
  tasks,
  totalPts,
  sprints,
  sprintFilter,
  cfdSprintId,
  darkMode,
  onOpenKanban
}: DashboardChartsProps) {
  const priorityData = useMemo(() => {
    return (Object.keys(PRIORITY_META) as TaskPriority[]).map(key => ({
      key,
      name: PRIORITY_META[key].label,
      value: tasks.filter(t => t.priority === key).length,
      color: PRIORITY_META[key].color
    }));
  }, [tasks]);

  // D-M7: portfolio pseudo-filters have no sprint axis — burndown needs one
  // real sprint, so they get an honest empty state instead of a chart.
  const isPseudoFilter = sprintFilter === 'all' || sprintFilter === 'Backlog';
  const matchedSprint = useMemo(
    () => sprints.find(s => s.id === sprintFilter || s.name === sprintFilter),
    [sprints, sprintFilter]
  );
  // Only a matched real sprint fetches; an unmatched ref (stale id, list
  // still loading) fails soft to 'Burndown unavailable' below. No
  // active-sprint/first-sprint fallback — charting a different sprint than
  // the filter names would be wrong-scope (same rule as D-M7).
  const burndownSprintId = !isPseudoFilter ? (matchedSprint?.id ?? null) : null;

  const [burndown, setBurndown] = useState<SprintBurndown | null>(null);
  const [burndownFailed, setBurndownFailed] = useState(false);

  useEffect(() => {
    if (!burndownSprintId) {
      setBurndown(null);
      setBurndownFailed(false);
      return;
    }
    let cancelled = false;
    setBurndown(null);
    setBurndownFailed(false);
    api.getSprintBurndown(burndownSprintId).then(
      r => { if (!cancelled) setBurndown(r); },
      () => { if (!cancelled) { setBurndown(null); setBurndownFailed(true); } }
    );
    return () => { cancelled = true; };
  }, [burndownSprintId]);

  const burndownChartData = useMemo(
    () =>
      (burndown?.days ?? []).map(d => ({
        day: formatShortDate(d.date),
        remaining: d.remaining,
        ideal: d.ideal
      })),
    [burndown]
  );

  // D-L1: no vacuous verdict — the badge renders only when the server has
  // a real verdict on a real commitment.
  const showVerdict = burndown !== null && burndown.onTrack !== null && burndown.committedPoints > 0;

  return (
    <>
      <div className={`lg-enter lg-delay-2 lg-card-hover md:col-span-3 lg:col-span-3 max-lg:order-3 rounded-[32px] p-5 flex flex-col justify-between ${GLASS_PANEL}`}>
        <div className="flex items-center justify-between mb-2">
          <div>
            <h3 className="text-sm font-semibold tracking-tight">Priority Mix</h3>
            <p className="text-[11px] text-slate-600 dark:text-slate-400">Tap to filter Kanban</p>
          </div>
          <span className="w-9 h-9 rounded-full bg-amber-500/15 border border-amber-400/30 text-amber-600 dark:text-amber-300 flex items-center justify-center">
            <Flag className="w-4 h-4" />
          </span>
        </div>
        <div className="h-40 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie data={priorityData.some(d => d.value > 0) ? priorityData : [{ name: 'Empty', value: 1, color: '#cbd5e1' }]} dataKey="value" nameKey="name" innerRadius={44} outerRadius={66} paddingAngle={4} strokeWidth={0}>
                {(priorityData.some(d => d.value > 0) ? priorityData : [{ color: '#cbd5e1' }]).map((entry, idx) => (
                  <Cell key={idx} fill={entry.color} />
                ))}
              </Pie>
              <RechartsTooltip content={<GlassChartTooltip />} />
            </PieChart>
          </ResponsiveContainer>
        </div>
        <div className="grid grid-cols-2 gap-2 mt-2">
          {priorityData.map(item => (
            <GlassTooltip key={item.key} label={`Filter ${item.name} in Kanban`} className="block">
              <button type="button" onClick={() => onOpenKanban(item.key)} className={`w-full flex items-center justify-between px-3 py-1.5 rounded-full text-left ${GLASS_SUBCARD}`}>
                <span className="flex items-center gap-1.5 text-[11px] font-medium">
                  <span className={`w-2 h-2 rounded-full ${PRIORITY_META[item.key].dot}`} />
                  {item.name}
                </span>
                <span className="text-xs font-bold">{item.value}</span>
              </button>
            </GlassTooltip>
          ))}
        </div>
      </div>

      <div className={`lg-enter lg-delay-3 lg-card-hover md:col-span-3 lg:col-span-4 max-lg:order-3 rounded-[32px] p-5 flex flex-col justify-between ${GLASS_PANEL}`}>
        <div className="flex items-center justify-between mb-2">
          <div>
            <h3 className="text-sm font-semibold tracking-tight">Sprint Burndown</h3>
            <p className="text-[11px] text-slate-600 dark:text-slate-400">Ideal vs. remaining story points</p>
          </div>
          {showVerdict && burndown ? (
            <GlassTooltip label={burndown.verdictReason}>
              <span className={`inline-flex items-center px-3 py-1 rounded-full text-[11px] font-semibold border ${burndown.onTrack ? 'bg-emerald-500/15 text-emerald-700 border-emerald-400/30 dark:text-emerald-300' : 'bg-amber-500/15 text-amber-800 border-amber-400/30 dark:text-amber-300'}`}>
                {burndown.onTrack ? 'On Track' : 'Slightly Behind'}
              </span>
            </GlassTooltip>
          ) : null}
        </div>
        <div className="h-48 w-full mt-2">
          {isPseudoFilter ? (
            <div className="h-full w-full flex items-center justify-center">
              <p className="text-xs text-slate-500 dark:text-slate-400 text-center px-6">Burndown tracks a single sprint — select one.</p>
            </div>
          ) : totalPts === 0 ? (
            <div className="h-full w-full flex items-center justify-center">
              <p className="text-xs text-slate-500 dark:text-slate-400 text-center px-6">No story points in this sprint yet.<br />Add tasks with points to track burndown.</p>
            </div>
          ) : !burndownSprintId || burndownFailed ? (
            <div className="h-full w-full flex items-center justify-center">
              <p className="text-xs text-slate-500 dark:text-slate-400 text-center px-6">Burndown unavailable.</p>
            </div>
          ) : !burndown ? (
            <div className="h-full w-full flex items-center justify-center">
              <p className="text-xs text-slate-500 dark:text-slate-400 text-center px-6">Loading burndown…</p>
            </div>
          ) : (
          <div data-testid="burndown-chart" className="h-full w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={burndownChartData} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
                <defs>
                  <linearGradient id="burnGradLive" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#0a84ff" stopOpacity={0.32} />
                    <stop offset="95%" stopColor="#0a84ff" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke={darkMode ? 'rgba(255,255,255,0.08)' : 'rgba(15,23,42,0.08)'} vertical={false} />
                <XAxis dataKey="day" tick={{ fontSize: 10, fill: darkMode ? '#94a3b8' : '#475569' }} axisLine={false} tickLine={false} minTickGap={20} />
                <YAxis tick={{ fontSize: 10, fill: darkMode ? '#94a3b8' : '#475569' }} axisLine={false} tickLine={false} allowDecimals={false} />
                <RechartsTooltip
                  content={<GlassChartTooltip />}
                  cursor={{ stroke: darkMode ? 'rgba(255,255,255,0.25)' : 'rgba(15,23,42,0.20)', strokeWidth: 1 }}
                />
                <Line type="monotone" dataKey="ideal" stroke="#94a3b8" strokeDasharray="5 5" dot={false} strokeWidth={1.5} name="Ideal" />
                <Area type="monotone" dataKey="remaining" stroke="#0a84ff" fill="url(#burnGradLive)" strokeWidth={2.5} dot={{ r: 3.5, fill: '#0a84ff' }} connectNulls={false} name="Remaining Pts" />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          )}
        </div>
      </div>

      <CumulativeFlowChart sprintId={cfdSprintId} darkMode={darkMode} />
    </>
  );
}
