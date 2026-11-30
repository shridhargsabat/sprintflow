import { useEffect, useMemo, useState } from 'react';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip
} from 'recharts';
import type { FlowStats } from '../types';
import { api } from '../api';
import { GlassChartTooltip } from './GlassChartTooltip';
import { EmptyState } from './EmptyState';
import { GLASS_PANEL } from '../constants';
import { formatShortDate } from '../utils/format';

export interface CumulativeFlowChartProps {
  /** Sprint id to chart; null/undefined charts the server-default (active) sprint. */
  sprintId: string | null | undefined;
  darkMode: boolean;
}

const SERIES: { key: 'todo' | 'inprogress' | 'review' | 'done'; name: string; color: string }[] = [
  { key: 'todo', name: 'To Do', color: '#94a3b8' },
  { key: 'inprogress', name: 'In Progress', color: '#0a84ff' },
  { key: 'review', name: 'In Review', color: '#f59e0b' },
  { key: 'done', name: 'Done', color: '#10b981' }
];

/**
 * Stacked-area cumulative flow diagram for one sprint, derived from the
 * task_activity status trail (GET /api/stats/flow). Same Recharts + glass
 * setup as the burndown card; empty-state when the sprint has no flow data.
 */
export function CumulativeFlowChart({ sprintId, darkMode }: CumulativeFlowChartProps) {
  const [flow, setFlow] = useState<FlowStats | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setFailed(false);
    api.getFlowStats(sprintId ?? undefined).then(
      r => { if (!cancelled) setFlow(r); },
      () => { if (!cancelled) { setFlow(null); setFailed(true); } }
    );
    return () => { cancelled = true; };
  }, [sprintId]);

  const chartData = useMemo(
    () =>
      (flow?.days ?? []).map(d => ({
        day: formatShortDate(d.date),
        'To Do': d.todo,
        'In Progress': d.inprogress,
        'In Review': d.review,
        Done: d.done
      })),
    [flow]
  );

  const hasData = chartData.length > 0 && chartData.some(
    d => d['To Do'] + d['In Progress'] + d['In Review'] + d.Done > 0
  );

  return (
    <div className={`lg-enter lg-delay-3 lg-card-hover md:col-span-6 lg:col-span-12 rounded-[32px] p-5 flex flex-col ${GLASS_PANEL}`}>
      <div className="flex items-center justify-between gap-2 mb-2">
        <div>
          <h3 className="text-sm font-semibold tracking-tight">Cumulative Flow</h3>
          <p className="text-[11px] text-slate-600 dark:text-slate-400">
            {flow ? `${flow.sprint.name} · task counts per working day` : 'Task counts per working day'}
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          {SERIES.map(s => (
            <span key={s.key} className="flex items-center gap-1 text-[10px] font-medium text-slate-600 dark:text-slate-400">
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: s.color }} />
              {s.name}
            </span>
          ))}
        </div>
      </div>
      <div className="h-56 w-full mt-2">
        {!flow && !failed ? (
          <div className="h-full w-full flex items-center justify-center">
            <p className="text-xs text-slate-500 dark:text-slate-400">Loading flow data…</p>
          </div>
        ) : !hasData ? (
          <div className="h-full w-full flex items-center justify-center">
            <EmptyState as="div">
              {failed
                ? 'Couldn’t load cumulative flow for this sprint.'
                : 'No flow activity yet — move tasks through the board to see the cumulative flow.'}
            </EmptyState>
          </div>
        ) : (
          <div data-testid="cfd-chart" className="h-full w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={darkMode ? 'rgba(255,255,255,0.08)' : 'rgba(15,23,42,0.08)'} vertical={false} />
                <XAxis
                  dataKey="day"
                  tick={{ fontSize: 10, fill: darkMode ? '#94a3b8' : '#475569' }}
                  axisLine={false}
                  tickLine={false}
                  minTickGap={20}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: darkMode ? '#94a3b8' : '#475569' }}
                  axisLine={false}
                  tickLine={false}
                  allowDecimals={false}
                />
                <RechartsTooltip
                  content={<GlassChartTooltip />}
                  cursor={{ stroke: darkMode ? 'rgba(255,255,255,0.25)' : 'rgba(15,23,42,0.20)', strokeWidth: 1 }}
                />
                {SERIES.map(s => (
                  <Area
                    key={s.key}
                    type="monotone"
                    dataKey={s.name}
                    stackId="flow"
                    stroke={s.color}
                    fill={s.color}
                    fillOpacity={0.55}
                    strokeWidth={1.5}
                    dot={false}
                  />
                ))}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
}

export default CumulativeFlowChart;
