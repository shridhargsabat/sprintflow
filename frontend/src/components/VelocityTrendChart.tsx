import { useEffect, useState } from 'react';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis
} from 'recharts';
import { getToken } from '../api';
import { GlassChartTooltip } from './GlassChartTooltip';
import { EmptyState } from './EmptyState';
import { LoadingState } from './LoadingState';
import { ErrorBanner } from './ErrorBanner';
import { GLASS_PANEL, GLASS_PILL } from '../constants';
import { useReducedMotion } from '../hooks/useReducedMotion';

/** One row of GET /api/sprints/velocity (mirrors the backend contract). */
export interface SprintVelocityEntry {
  id: string;
  name: string;
  startDate: string;
  endDate: string;
  status: 'planned' | 'active' | 'closed';
  committed_points: number;
  completed_points: number;
  carryover_points: number;
}

const API_BASE: string = import.meta.env.VITE_API_URL || '/api';

/** Sprints shown in the trend (most recent first-class entries). */
const MAX_SPRINTS = 8;

/**
 * Self-contained fetch of the velocity trend. Lives here (rather than the
 * shared api client) so this feature touches no shared frontend module —
 * parallel features extend the client without merge conflicts.
 */
async function fetchVelocity(): Promise<SprintVelocityEntry[]> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/sprints/velocity`, {
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}) }
  });
  if (res.status === 401) throw new Error('Session expired — refresh to sign in again.');
  if (!res.ok) throw new Error(`Failed to load velocity trend (${res.status})`);
  return (await res.json()) as SprintVelocityEntry[];
}

/**
 * Multi-sprint velocity trend: grouped committed-vs-completed bars plus a
 * completed-points trend line over the last 8 sprints. Reuses the dashboard
 * chart setup (Recharts + GlassChartTooltip + glass panel language).
 * Honest empty state until at least 2 sprints exist.
 */
export function VelocityTrendChart() {
  const [entries, setEntries] = useState<SprintVelocityEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState<number>(0);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    fetchVelocity().then(
      rows => { if (!cancelled) setEntries(rows); },
      (e: unknown) => { if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load velocity trend'); }
    );
    return () => { cancelled = true; };
  }, [reloadKey]);

  const recent = (entries ?? []).slice(-MAX_SPRINTS);
  const data = recent.map(e => ({
    name: e.name,
    Committed: Number(e.committed_points) || 0,
    Completed: Number(e.completed_points) || 0
  }));

  const reducedMotion = useReducedMotion();

  // D-H4: dynamic text alternative summarising the latest sprint + average.
  const latest = recent[recent.length - 1];
  const avgCompleted = recent.length > 0
    ? Math.round(recent.reduce((s, e) => s + (Number(e.completed_points) || 0), 0) / recent.length)
    : 0;
  const velocitySummary = latest
    ? `Velocity trend across ${recent.length} sprints. Latest: ${latest.name}, ` +
      `committed ${Number(latest.committed_points) || 0}, ` +
      `completed ${Number(latest.completed_points) || 0}. ` +
      `Average completed ${avgCompleted} points per sprint.`
    : 'Velocity trend chart';

  return (
    <section
      data-testid="velocity-trend-chart"
      aria-label="Velocity trend"
      className={`lg-enter lg-delay-2 rounded-[32px] overflow-hidden p-6 ${GLASS_PANEL}`}
    >
      <div className="flex items-center justify-between gap-2 flex-wrap mb-1">
        <div>
          <h3 className="text-sm font-semibold tracking-tight">Velocity Trend</h3>
          <p className="text-[11px] text-slate-600 dark:text-slate-400">
            Committed vs completed story points · last {MAX_SPRINTS} sprints
          </p>
        </div>
        <div className="flex items-center gap-3 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
          <span className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-[#0a84ff]" /> Committed
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500" /> Completed
          </span>
        </div>
      </div>

      {entries === null && error === null ? (
        <div role="status" aria-live="polite">
          <LoadingState>Loading velocity trend…</LoadingState>
        </div>
      ) : entries === null ? (
        <div className="space-y-3 py-4">
          <ErrorBanner as="p">{error ?? 'Failed to load velocity trend'}</ErrorBanner>
          <button
            type="button"
            onClick={() => { setEntries(null); setReloadKey(k => k + 1); }}
            className={`px-4 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] ${GLASS_PILL}`}
          >
            Retry
          </button>
        </div>
      ) : recent.length < 2 ? (
        <EmptyState>Not enough history yet — velocity trend needs at least 2 sprints.</EmptyState>
      ) : (
        <div data-testid="velocity-chart" className="h-60 w-full mt-2 text-slate-500 dark:text-slate-400" role="img" aria-label={velocitySummary}>
          <div aria-hidden="true" className="h-full w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={data} margin={{ top: 8, right: 8, left: -12, bottom: 0 }} barCategoryGap="28%">
                <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.18} vertical={false} />
                <XAxis
                  dataKey="name"
                  tick={{ fontSize: 10, fill: 'currentColor' }}
                  axisLine={false}
                  tickLine={false}
                  interval={0}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: 'currentColor' }}
                  axisLine={false}
                  tickLine={false}
                  allowDecimals={false}
                  width={30}
                />
                <RechartsTooltip
                  content={<GlassChartTooltip />}
                  cursor={{ fill: 'currentColor', fillOpacity: 0.08 }}
                />
                <Bar dataKey="Committed" fill="#0a84ff" radius={[6, 6, 0, 0]} maxBarSize={26} name="Committed" isAnimationActive={!reducedMotion} />
                <Bar dataKey="Completed" fill="#10b981" radius={[6, 6, 0, 0]} maxBarSize={26} name="Completed" isAnimationActive={!reducedMotion} />
                <Line
                  type="monotone"
                  dataKey="Completed"
                  stroke="#047857"
                  strokeWidth={2}
                  dot={{ r: 3, fill: '#047857', strokeWidth: 0 }}
                  name="Completed trend"
                  tooltipType="none"
                  isAnimationActive={!reducedMotion}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <table className="sr-only">
            <caption>{velocitySummary}</caption>
            <thead>
              <tr>
                <th scope="col">Sprint</th>
                <th scope="col">Committed</th>
                <th scope="col">Completed</th>
              </tr>
            </thead>
            <tbody>
              {data.map(row => (
                <tr key={row.name}>
                  <th scope="row">{row.name}</th>
                  <td>{row.Committed}</td>
                  <td>{row.Completed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default VelocityTrendChart;
