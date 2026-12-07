import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Calendar, Info } from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, buildExplorerUrl, type AnalyticsFilterParams } from '../api/client';
import { AnalyticsFilterBar } from '../components/AnalyticsFilterBar';

const SERIES_META = [
  { key: 'documents', label: 'Documents & Office', color: '#0f766e' },
  { key: 'blog_posts', label: 'Blog Posts, Bookmarks & Social', color: '#7c3aed' },
  { key: 'communications', label: 'Emails, Chats & SMS', color: '#0284c7' },
  { key: 'transcripts', label: 'Transcripts', color: '#ea580c' },
  { key: 'photos_videos', label: 'Photos, Videos & Timeline', color: '#d97706' },
  { key: 'other', label: 'Other', color: '#78716c' },
] as const;

export function TimelinePage() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<AnalyticsFilterParams>({});
  const [granularity, setGranularity] = useState<'decade' | 'year' | 'month'>('year');
  const [chartMode, setChartMode] = useState<'bar' | 'area'>('bar');

  const { data, isLoading } = useQuery({
    queryKey: ['analytics-timeline', granularity, filters],
    queryFn: () => api.getAnalyticsTimeline({ ...filters, granularity }),
  });

  const series = data?.series || [];

  const handleDrillPeriod = (yearFrom: number, yearTo: number) => {
    navigate(
      buildExplorerUrl({
        ...filters,
        year_from: yearFrom,
        year_to: yearTo,
      }),
    );
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-stone-900">Life Timeline & Activity</h1>
          <p className="mt-1 text-sm text-stone-600">
            Documents, blog posts, emails, transcripts, and dated media over time. Click any bar or row to filter the Explorer to that period.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
          <div className="inline-flex rounded-xl border border-stone-200 bg-white p-0.5">
            {(['decade', 'year', 'month'] as const).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setGranularity(g)}
                className={`rounded-lg px-3 py-1.5 capitalize ${
                  granularity === g ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
                }`}
              >
                {g}
              </button>
            ))}
          </div>

          <div className="inline-flex rounded-xl border border-stone-200 bg-white p-0.5">
            <button
              type="button"
              onClick={() => setChartMode('bar')}
              className={`rounded-lg px-3 py-1.5 ${chartMode === 'bar' ? 'bg-stone-900 text-white' : 'text-stone-600'}`}
            >
              Stacked Bar
            </button>
            <button
              type="button"
              onClick={() => setChartMode('area')}
              className={`rounded-lg px-3 py-1.5 ${chartMode === 'area' ? 'bg-stone-900 text-white' : 'text-stone-600'}`}
            >
              Area
            </button>
          </div>
        </div>
      </div>

      <AnalyticsFilterBar filters={filters} onChange={setFilters} />

      {/* Summary strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-stone-200 bg-white px-4 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-4">
          <span className="inline-flex items-center gap-1.5 font-medium text-stone-800">
            <Calendar className="h-4 w-4 text-teal-700" />
            <strong>{(data?.dated_items ?? 0).toLocaleString()}</strong> dated items across{' '}
            <strong>{series.length}</strong> {granularity}(s)
          </span>
          {(data?.undated_items ?? 0) > 0 && (
            <span className="inline-flex items-center gap-1 text-stone-500">
              <Info className="h-3.5 w-3.5 text-amber-600" />
              <strong>{data!.undated_items.toLocaleString()}</strong> item(s) have no verified event date (filesystem mtime is never fabricated)
            </span>
          )}
        </div>
      </div>

      {/* Main Chart */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
        {isLoading ? (
          <div className="flex h-80 items-center justify-center text-sm text-stone-500">Loading timeline...</div>
        ) : series.length === 0 ? (
          <div className="flex h-64 items-center justify-center text-sm text-stone-500">
            No dated items match the current filters.
          </div>
        ) : (
          <div className="h-80 w-full">
            <ResponsiveContainer width="100%" height="100%">
              {chartMode === 'bar' ? (
                <BarChart
                  data={series}
                  onClick={(state) => {
                    const lbl = state?.activeLabel ? String(state.activeLabel) : '';
                    const row = series.find((r) => r.period === lbl);
                    if (row) handleDrillPeriod(row.year_from, row.year_to);
                  }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#eceae4" />
                  <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#57534e' }} />
                  <YAxis tick={{ fontSize: 11, fill: '#57534e' }} width={40} />
                  <Tooltip contentStyle={{ borderRadius: '12px', borderColor: '#e7e5e4', fontSize: '12px' }} />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  {SERIES_META.map((s) => (
                    <Bar key={s.key} dataKey={s.key} name={s.label} stackId="a" fill={s.color} cursor="pointer" />
                  ))}
                </BarChart>
              ) : (
                <AreaChart
                  data={series}
                  onClick={(state) => {
                    const lbl = state?.activeLabel ? String(state.activeLabel) : '';
                    const row = series.find((r) => r.period === lbl);
                    if (row) handleDrillPeriod(row.year_from, row.year_to);
                  }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#eceae4" />
                  <XAxis dataKey="period" tick={{ fontSize: 11, fill: '#57534e' }} />
                  <YAxis tick={{ fontSize: 11, fill: '#57534e' }} width={40} />
                  <Tooltip contentStyle={{ borderRadius: '12px', borderColor: '#e7e5e4', fontSize: '12px' }} />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  {SERIES_META.map((s) => (
                    <Area
                      key={s.key}
                      type="monotone"
                      dataKey={s.key}
                      name={s.label}
                      stackId="a"
                      stroke={s.color}
                      fill={s.color}
                      fillOpacity={0.65}
                    />
                  ))}
                </AreaChart>
              )}
            </ResponsiveContainer>
          </div>
        )}
      </section>

      {/* Clickable Period Breakdown Table */}
      {series.length > 0 && (
        <section className="overflow-x-auto rounded-2xl border border-stone-200 bg-white shadow-xs">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-stone-200 bg-stone-50 text-[11px] uppercase tracking-wider text-stone-500">
              <tr>
                <th className="px-4 py-2.5">Period</th>
                <th className="px-3 py-2.5">Total</th>
                <th className="px-3 py-2.5">Documents</th>
                <th className="px-3 py-2.5">Blog / Web</th>
                <th className="px-3 py-2.5">Comms</th>
                <th className="px-3 py-2.5">Transcripts</th>
                <th className="px-3 py-2.5">Photos / Videos</th>
                <th className="px-4 py-2.5 text-right">Explorer</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {[...series].reverse().map((row) => (
                <tr key={row.period} className="hover:bg-stone-50/70">
                  <td className="px-4 py-2 font-mono font-semibold text-stone-900">{row.period}</td>
                  <td className="px-3 py-2 font-mono font-semibold text-teal-800">{row.total}</td>
                  <td className="px-3 py-2 font-mono text-stone-600">{row.documents}</td>
                  <td className="px-3 py-2 font-mono text-stone-600">{row.blog_posts}</td>
                  <td className="px-3 py-2 font-mono text-stone-600">{row.communications}</td>
                  <td className="px-3 py-2 font-mono text-stone-600">{row.transcripts}</td>
                  <td className="px-3 py-2 font-mono text-stone-600">{row.photos_videos}</td>
                  <td className="px-4 py-2 text-right">
                    <button
                      type="button"
                      onClick={() => handleDrillPeriod(row.year_from, row.year_to)}
                      className="font-medium text-teal-700 hover:text-teal-900 hover:underline"
                    >
                      Inspect →
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
