import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Hash, MapPin, PieChart as PieIcon, Sparkles, User } from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, buildExplorerUrl, formatBytes, type AnalyticsFilterParams, type MentionItem } from '../api/client';
import { AnalyticsFilterBar } from '../components/AnalyticsFilterBar';

const PALETTE = [
  '#0f766e',
  '#0284c7',
  '#7c3aed',
  '#d97706',
  '#e11d48',
  '#16a34a',
  '#ea580c',
  '#6366f1',
  '#78716c',
];

type MentionTab = 'people' | 'places' | 'keywords' | 'recurring_terms';

export function DomainsPage() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<AnalyticsFilterParams>({});
  const [mentionTab, setMentionTab] = useState<MentionTab>('people');

  const { data: domainData, isLoading: domainsLoading } = useQuery({
    queryKey: ['analytics-domains', filters],
    queryFn: () => api.getAnalyticsDomains(filters),
  });

  const { data: mentionsData, isLoading: mentionsLoading } = useQuery({
    queryKey: ['analytics-mentions', filters],
    queryFn: () => api.getAnalyticsMentions({ ...filters, limit: 24 }),
  });

  const domains = domainData?.domains || [];
  const contentTypes = domainData?.content_types || [];
  const extensions = domainData?.extensions || [];
  const overTime = domainData?.domains_over_time || [];
  const seriesKeys = domainData?.domain_series_keys || [];

  const activeMentions: MentionItem[] = mentionsData ? mentionsData[mentionTab] : [];

  const handleMentionClick = (m: MentionItem) => {
    if (mentionTab === 'places') {
      navigate(
        buildExplorerUrl({
          ...filters,
          country: m.country || undefined,
          city: m.city || undefined,
          tag: !m.country && !m.city ? m.value : undefined,
        }),
      );
    } else if (mentionTab === 'recurring_terms') {
      navigate(buildExplorerUrl({ ...filters, q: m.value }));
    } else {
      navigate(buildExplorerUrl({ ...filters, tag: m.value }));
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-stone-900">Life Domains & Top Mentions</h1>
        <p className="mt-1 text-sm text-stone-600">
          Automatic breakdown across Life Domains, content types, word counts, disk footprint, and recurring people, places, and topics over time.
        </p>
      </div>

      <AnalyticsFilterBar filters={filters} onChange={setFilters} />

      {/* VIZ 3: LIFE DOMAINS & CONTENT BREAKDOWN */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Donut Chart */}
        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs lg:col-span-5">
          <div className="mb-3 flex items-center gap-1.5 text-sm font-semibold text-stone-900">
            <PieIcon className="h-4 w-4 text-teal-700" />
            Life Domains Distribution
          </div>
          {domainsLoading ? (
            <div className="flex h-64 items-center justify-center text-xs text-stone-400">Loading...</div>
          ) : domains.length === 0 ? (
            <div className="flex h-64 items-center justify-center text-xs text-stone-400">No items match filters.</div>
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={domains}
                    dataKey="item_count"
                    nameKey="domain"
                    cx="50%"
                    cy="50%"
                    innerRadius={56}
                    outerRadius={92}
                    paddingAngle={2}
                    onClick={(entry) => {
                      const dom = (entry as unknown as { domain?: string })?.domain;
                      if (dom) navigate(buildExplorerUrl({ ...filters, domain: dom }));
                    }}
                    style={{ cursor: 'pointer' }}
                  >
                    {domains.map((d, idx) => (
                      <Cell key={d.domain} fill={PALETTE[idx % PALETTE.length]} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={{ borderRadius: '12px', borderColor: '#e7e5e4', fontSize: '12px' }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        {/* Domains Table */}
        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs lg:col-span-7">
          <h2 className="mb-3 text-sm font-semibold text-stone-900">Domains by Volume, Words & Disk Size</h2>
          <div className="max-h-64 overflow-y-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-stone-50 text-[11px] uppercase text-stone-500">
                <tr>
                  <th className="px-2.5 py-2">Domain</th>
                  <th className="px-2.5 py-2">Items</th>
                  <th className="px-2.5 py-2">Words</th>
                  <th className="px-2.5 py-2">Disk Size</th>
                  <th className="px-2.5 py-2 text-right">Explorer</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {domains.map((d, idx) => (
                  <tr key={d.domain} className="hover:bg-stone-50/70">
                    <td className="px-2.5 py-2 font-medium text-stone-900">
                      <span
                        className="mr-2 inline-block h-2.5 w-2.5 rounded-full"
                        style={{ backgroundColor: PALETTE[idx % PALETTE.length] }}
                      />
                      {d.domain}
                    </td>
                    <td className="px-2.5 py-2 font-mono text-stone-700">{d.item_count.toLocaleString()}</td>
                    <td className="px-2.5 py-2 font-mono text-stone-600">{d.word_count.toLocaleString()}</td>
                    <td className="px-2.5 py-2 font-mono text-stone-600">{formatBytes(d.total_bytes)}</td>
                    <td className="px-2.5 py-2 text-right">
                      <button
                        type="button"
                        onClick={() => navigate(buildExplorerUrl({ ...filters, domain: d.domain }))}
                        className="font-medium text-teal-700 hover:underline"
                      >
                        Inspect →
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {/* Stacked Domains Over Time */}
      {overTime.length > 0 && (
        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <h2 className="mb-3 text-sm font-semibold text-stone-900">Life Domains Over Time</h2>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                data={overTime}
                onClick={(s) => {
                  const yr = s?.activeLabel;
                  if (yr) navigate(buildExplorerUrl({ ...filters, year_from: yr, year_to: yr }));
                }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#eceae4" />
                <XAxis dataKey="year" tick={{ fontSize: 11, fill: '#57534e' }} />
                <YAxis tick={{ fontSize: 11, fill: '#57534e' }} width={36} />
                <Tooltip contentStyle={{ borderRadius: '12px', borderColor: '#e7e5e4', fontSize: '12px' }} />
                <Legend wrapperStyle={{ fontSize: '12px' }} />
                {seriesKeys.map((key, idx) => (
                  <Area
                    key={key}
                    type="monotone"
                    dataKey={key}
                    stackId="domains"
                    stroke={PALETTE[idx % PALETTE.length]}
                    fill={PALETTE[idx % PALETTE.length]}
                    fillOpacity={0.65}
                  />
                ))}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </section>
      )}

      {/* Content Types & File Extensions */}
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <h2 className="mb-3 text-sm font-semibold text-stone-900">Content Types</h2>
          {contentTypes.length === 0 ? (
            <div className="py-8 text-center text-xs text-stone-400">No data.</div>
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={contentTypes.slice(0, 10)}
                  layout="vertical"
                  margin={{ left: 20 }}
                  onClick={(s) => {
                    const ct = s?.activeLabel ? String(s.activeLabel) : '';
                    if (ct) navigate(buildExplorerUrl({ ...filters, content_type: ct }));
                  }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#eceae4" />
                  <XAxis type="number" tick={{ fontSize: 11, fill: '#57534e' }} />
                  <YAxis dataKey="content_type" type="category" width={105} tick={{ fontSize: 11, fill: '#57534e' }} />
                  <Tooltip contentStyle={{ borderRadius: '12px', borderColor: '#e7e5e4', fontSize: '12px' }} />
                  <Bar dataKey="item_count" name="Items" fill="#0f766e" radius={[0, 6, 6, 0]} cursor="pointer" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <h2 className="mb-3 text-sm font-semibold text-stone-900">Top File Extensions (Disk Footprint)</h2>
          <div className="max-h-64 overflow-y-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-stone-50 text-[11px] uppercase text-stone-500">
                <tr>
                  <th className="px-2.5 py-2">Extension</th>
                  <th className="px-2.5 py-2">Files</th>
                  <th className="px-2.5 py-2 text-right">Disk Size</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {extensions.map((ext) => (
                  <tr key={ext.extension} className="hover:bg-stone-50/70">
                    <td className="px-2.5 py-1.5 font-mono font-medium text-stone-900">{ext.extension}</td>
                    <td className="px-2.5 py-1.5 font-mono text-stone-600">{ext.item_count.toLocaleString()}</td>
                    <td className="px-2.5 py-1.5 text-right font-mono text-stone-600">{formatBytes(ext.total_bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {/* VIZ 5: TOP MENTIONS & TRENDS OVER TIME */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-1.5 text-base font-semibold text-stone-900">
              <Sparkles className="h-4 w-4 text-teal-700" />
              Top Mentions & Trends Over Time
            </h2>
            <p className="text-xs text-stone-500">
              Automatic LLM-free frequency rankings and yearly sparklines. Click any card to inspect matching evidence.
            </p>
          </div>

          <div className="inline-flex flex-wrap rounded-xl border border-stone-200 bg-stone-50 p-0.5 text-xs font-medium">
            {(
              [
                ['people', 'People', User],
                ['places', 'Places', MapPin],
                ['keywords', 'Keywords & Topics', Hash],
                ['recurring_terms', 'Recurring Terms', Sparkles],
              ] as const
            ).map(([key, label, Icon]) => (
              <button
                key={key}
                type="button"
                onClick={() => setMentionTab(key)}
                className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 ${
                  mentionTab === key ? 'bg-white text-teal-900 shadow-2xs' : 'text-stone-600 hover:text-stone-900'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>
        </div>

        {mentionsLoading ? (
          <div className="py-10 text-center text-xs text-stone-400">Computing mentions...</div>
        ) : activeMentions.length === 0 ? (
          <div className="rounded-xl border border-dashed border-stone-200 py-8 text-center text-xs text-stone-500">
            No {mentionTab.replace('_', ' ')} found for the current filter selection.
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {activeMentions.map((m) => (
              <button
                key={`${mentionTab}-${m.value}`}
                type="button"
                onClick={() => handleMentionClick(m)}
                className="flex items-center justify-between gap-3 rounded-xl border border-stone-200 bg-stone-50/40 p-3 text-left transition-all hover:border-teal-300 hover:bg-teal-50/30"
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold text-stone-900">{m.value}</div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-stone-500">
                    <span>
                      <strong>{m.item_count}</strong> item(s)
                    </span>
                    {mentionTab === 'people' && (
                      <span
                        className={`rounded px-1.5 py-0.2 text-[10px] ${
                          m.verified ? 'bg-indigo-50 text-indigo-800' : 'bg-amber-50 text-amber-800'
                        }`}
                      >
                        {m.verified ? 'verified' : 'unverified XMP/export'}
                      </span>
                    )}
                    {m.yearly_trend.length > 0 && (
                      <span className="font-mono text-[10px] text-stone-400">
                        {m.yearly_trend[0].year}
                        {m.yearly_trend.length > 1
                          ? `–${m.yearly_trend[m.yearly_trend.length - 1].year}`
                          : ''}
                      </span>
                    )}
                  </div>
                </div>
                <MiniSparkline trend={m.yearly_trend} />
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function MiniSparkline({ trend }: { trend: { year: number; count: number }[] }) {
  if (!trend || trend.length === 0) {
    return <div className="w-16 text-right text-[10px] text-stone-300">undated</div>;
  }
  const max = Math.max(...trend.map((t) => t.count), 1);
  const w = 72;
  const h = 24;
  if (trend.length === 1) {
    return (
      <svg width={w} height={h} className="shrink-0">
        <rect x={w / 2 - 4} y={4} width={8} height={h - 6} rx={2} fill="#0f766e" opacity={0.8} />
      </svg>
    );
  }
  const points = trend
    .map((pt, i) => {
      const x = (i / (trend.length - 1)) * (w - 4) + 2;
      const y = h - 3 - (pt.count / max) * (h - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg width={w} height={h} className="shrink-0" aria-label="Yearly trend sparkline">
      <polyline fill="none" stroke="#0f766e" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" points={points} />
    </svg>
  );
}
