import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  ArrowRight,
  BarChart3,
  CalendarRange,
  FileText,
  Globe2,
  HardDrive,
  HeartPulse,
  MapPin,
  PieChart,
  User,
} from 'lucide-react';
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api, buildExplorerUrl, formatBytes } from '../api/client';

export function OverviewPage() {
  const navigate = useNavigate();
  const { data, isLoading } = useQuery({
    queryKey: ['analytics-overview'],
    queryFn: () => api.getAnalyticsOverview(),
  });

  const kpis = data?.kpis;
  const spanLabel =
    kpis?.min_year && kpis?.max_year
      ? kpis.min_year === kpis.max_year
        ? String(kpis.min_year)
        : `${kpis.min_year}–${kpis.max_year}`
      : '—';

  const healthAlerts =
    (kpis?.duplicate_files || 0) + (kpis?.missing_offline_count || 0) + (kpis?.unclassified_count || 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-stone-900">Archive Overview</h1>
          <p className="mt-1 text-sm text-stone-600">
            Automatic, 100% local insights across your indexed documents, exports, media metadata, and transcripts.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/sources"
            className="rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-medium text-stone-700 hover:bg-stone-50"
          >
            Add Folder or File
          </Link>
          <Link
            to="/explorer"
            className="inline-flex items-center gap-1.5 rounded-xl bg-teal-700 px-3.5 py-2 text-xs font-medium text-white hover:bg-teal-800"
          >
            Open Explorer <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <KpiCard
          label="Indexed Items"
          value={(kpis?.total_items ?? 0).toLocaleString()}
          sub={`${kpis?.sources_count ?? 0} source(s)`}
          icon={FileText}
          onClick={() => navigate('/explorer')}
        />
        <KpiCard
          label="Indexed Words"
          value={(kpis?.total_words ?? 0).toLocaleString()}
          sub="Full-text FTS5"
          icon={Activity}
          onClick={() => navigate('/domains')}
        />
        <KpiCard
          label="Time Span"
          value={spanLabel}
          sub={`${(kpis?.dated_items ?? 0).toLocaleString()} dated items`}
          icon={CalendarRange}
          onClick={() => navigate('/timeline')}
        />
        <KpiCard
          label="Places"
          value={`${kpis?.countries_count ?? 0} countries`}
          sub={`${kpis?.cities_count ?? 0} cities · ${kpis?.geotagged_items ?? 0} items`}
          icon={Globe2}
          onClick={() => navigate('/map')}
        />
        <KpiCard
          label="Footprint"
          value={formatBytes(kpis?.total_bytes ?? 0)}
          sub="Referenced in place"
          icon={HardDrive}
          onClick={() => navigate('/domains')}
        />
        <KpiCard
          label="Health Attention"
          value={healthAlerts.toLocaleString()}
          sub={`${kpis?.duplicate_files ?? 0} dup · ${kpis?.unclassified_count ?? 0} misc`}
          icon={HeartPulse}
          accent={healthAlerts > 0 ? 'amber' : 'emerald'}
          onClick={() => navigate('/health')}
        />
      </div>

      {isLoading ? (
        <div className="rounded-2xl border border-stone-200 bg-white p-12 text-center text-sm text-stone-500">
          Loading archive analytics...
        </div>
      ) : (kpis?.total_items ?? 0) === 0 ? (
        <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center">
          <div className="text-base font-semibold text-stone-900">Your archive is ready for its first scan</div>
          <p className="mx-auto mt-1 max-w-md text-xs text-stone-500">
            Register a local folder or file in <strong>Sources & Scans</strong> and all five visualizations will populate automatically with zero AI setup.
          </p>
          <Link
            to="/sources"
            className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-teal-700 px-4 py-2 text-xs font-medium text-white hover:bg-teal-800"
          >
            Go to Sources & Scans <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      ) : (
        <>
          {/* Timeline Sparkline + Top Domains */}
          <div className="grid gap-5 lg:grid-cols-12">
            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs lg:col-span-7">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold text-stone-900">Activity Across Years</h2>
                  <p className="text-xs text-stone-500">Dated archive items by event/capture/publish year</p>
                </div>
                <Link to="/timeline" className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-900">
                  Full Timeline <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              {(data?.timeline_sparkline?.length || 0) === 0 ? (
                <div className="flex h-48 items-center justify-center text-xs text-stone-400">
                  No dated items yet.
                </div>
              ) : (
                <div className="h-56 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart
                      data={data?.timeline_sparkline || []}
                      onClick={(e) => {
                        const yr = e?.activeLabel;
                        if (yr) navigate(buildExplorerUrl({ year_from: yr, year_to: yr }));
                      }}
                    >
                      <defs>
                        <linearGradient id="overviewArea" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#0f766e" stopOpacity={0.35} />
                          <stop offset="95%" stopColor="#0f766e" stopOpacity={0.03} />
                        </linearGradient>
                      </defs>
                      <XAxis dataKey="year" tick={{ fontSize: 11, fill: '#78716c' }} />
                      <YAxis tick={{ fontSize: 11, fill: '#78716c' }} width={36} />
                      <Tooltip
                        contentStyle={{
                          borderRadius: '12px',
                          borderColor: '#e7e5e4',
                          fontSize: '12px',
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="count"
                        name="Items"
                        stroke="#0f766e"
                        strokeWidth={2}
                        fill="url(#overviewArea)"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs lg:col-span-5">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold text-stone-900">Top Life Domains</h2>
                  <p className="text-xs text-stone-500">Click any domain to inspect items</p>
                </div>
                <Link to="/domains" className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-900">
                  Breakdown <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
              <div className="space-y-2.5">
                {(data?.top_domains || []).map((d) => {
                  const maxCnt = Math.max(1, data?.top_domains[0]?.count || 1);
                  const pct = Math.max(4, Math.round((d.count / maxCnt) * 100));
                  return (
                    <button
                      key={d.domain}
                      type="button"
                      onClick={() => navigate(buildExplorerUrl({ domain: d.domain }))}
                      className="block w-full text-left group"
                    >
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-stone-800 group-hover:text-teal-800">{d.domain}</span>
                        <span className="font-mono text-stone-500">{d.count.toLocaleString()}</span>
                      </div>
                      <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-stone-100">
                        <div className="h-full rounded-full bg-teal-600 transition-all group-hover:bg-teal-700" style={{ width: `${pct}%` }} />
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          </div>

          {/* Quick Snapshots: Places + People + 5 Viz Jump Cards */}
          <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="flex items-center gap-1.5 text-sm font-semibold text-stone-900">
                  <MapPin className="h-4 w-4 text-sky-600" />
                  Top Countries
                </h2>
                <Link to="/map" className="text-xs font-medium text-teal-700 hover:text-teal-900">
                  Travel Map →
                </Link>
              </div>
              {(data?.top_countries?.length || 0) === 0 ? (
                <div className="text-xs text-stone-400">No GPS or Google Timeline locations indexed yet.</div>
              ) : (
                <div className="space-y-1.5 text-xs">
                  {data!.top_countries.map((c) => (
                    <button
                      key={c.country}
                      type="button"
                      onClick={() => navigate(buildExplorerUrl({ country: c.country }))}
                      className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left hover:bg-stone-50"
                    >
                      <span className="font-medium text-stone-800">{c.country}</span>
                      <span className="rounded-full bg-sky-50 px-2 py-0.5 font-mono text-[11px] text-sky-800">
                        {c.count}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="flex items-center gap-1.5 text-sm font-semibold text-stone-900">
                  <User className="h-4 w-4 text-amber-600" />
                  Top People Mentioned
                </h2>
                <Link to="/domains" className="text-xs font-medium text-teal-700 hover:text-teal-900">
                  Mentions →
                </Link>
              </div>
              {(data?.top_people?.length || 0) === 0 ? (
                <div className="text-xs text-stone-400">No XMP/MWG face tags or manual people annotations yet.</div>
              ) : (
                <div className="space-y-1.5 text-xs">
                  {data!.top_people.map((p) => (
                    <button
                      key={p.value}
                      type="button"
                      onClick={() => navigate(buildExplorerUrl({ tag: p.value }))}
                      className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left hover:bg-stone-50"
                    >
                      <span className="font-medium text-stone-800">{p.value}</span>
                      <span className="rounded-full bg-amber-50 px-2 py-0.5 font-mono text-[11px] text-amber-900">
                        {p.count}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs md:col-span-2 lg:col-span-1">
              <h2 className="mb-3 text-sm font-semibold text-stone-900">Five Zero-AI Dashboards</h2>
              <div className="space-y-2 text-xs">
                <QuickLink to="/timeline" icon={BarChart3} title="Life Timeline & Activity" desc="Decade/year/month stacked history" />
                <QuickLink to="/map" icon={Globe2} title="Travel & Geographic Map" desc="Offline vector map & year slider" />
                <QuickLink to="/domains" icon={PieChart} title="Domains & Top Mentions" desc="Life breakdown & yearly sparklines" />
                <QuickLink to="/health" icon={HeartPulse} title="Archive Health & Triage" desc="Duplicates, missing, OCR & legacy" />
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}

function KpiCard({
  label,
  value,
  sub,
  icon: Icon,
  accent,
  onClick,
}: {
  label: string;
  value: string;
  sub: string;
  icon: React.ComponentType<{ className?: string }>;
  accent?: 'amber' | 'emerald';
  onClick?: () => void;
}) {
  const accentCls =
    accent === 'amber'
      ? 'text-amber-700 bg-amber-50'
      : accent === 'emerald'
        ? 'text-emerald-700 bg-emerald-50'
        : 'text-teal-700 bg-teal-50';
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex flex-col justify-between rounded-2xl border border-stone-200 bg-white p-4 text-left shadow-xs transition-all hover:border-teal-300 hover:shadow-sm"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-medium text-stone-500">{label}</span>
        <span className={`rounded-lg p-1.5 ${accentCls}`}>
          <Icon className="h-3.5 w-3.5" />
        </span>
      </div>
      <div className="mt-2 truncate text-lg font-semibold tracking-tight text-stone-900">{value}</div>
      <div className="mt-0.5 truncate text-[11px] text-stone-500">{sub}</div>
    </button>
  );
}

function QuickLink({
  to,
  icon: Icon,
  title,
  desc,
}: {
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  desc: string;
}) {
  return (
    <Link
      to={to}
      className="flex items-center gap-3 rounded-xl border border-stone-100 bg-stone-50/70 px-3 py-2 transition-colors hover:border-teal-200 hover:bg-teal-50/40"
    >
      <Icon className="h-4 w-4 shrink-0 text-teal-700" />
      <div className="min-w-0 flex-1">
        <div className="font-medium text-stone-900">{title}</div>
        <div className="truncate text-[11px] text-stone-500">{desc}</div>
      </div>
      <ArrowRight className="h-3.5 w-3.5 text-stone-400" />
    </Link>
  );
}
