import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CalendarOff,
  Copy,
  FileWarning,
  FolderX,
  Inbox,
  ScanText,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import { api, buildExplorerUrl, formatBytes, type AnalyticsFilterParams } from '../api/client';
import { AnalyticsFilterBar } from '../components/AnalyticsFilterBar';
import { AvailabilityBadge, DomainBadge } from '../components/Badges';

type HealthTab = 'duplicates' | 'missing' | 'unsupported_ocr' | 'triage';

export function HealthPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [filters, setFilters] = useState<AnalyticsFilterParams>({});
  const [tab, setTab] = useState<HealthTab>('duplicates');
  const [selectedTriage, setSelectedTriage] = useState<string[]>([]);
  const [triageDomain, setTriageDomain] = useState('Knowledge');
  const [triageMsg, setTriageMsg] = useState('');
  const [purgeMsg, setPurgeMsg] = useState('');

  const { data, isLoading } = useQuery({
    queryKey: ['analytics-health', filters],
    queryFn: () => api.getAnalyticsHealth(filters),
  });

  const { data: status } = useQuery({
    queryKey: ['system-status'],
    queryFn: api.getSystemStatus,
  });

  const bulkMutation = useMutation({
    mutationFn: () =>
      api.bulkTriage({
        item_ids: selectedTriage,
        domain: triageDomain,
      }),
    onSuccess: (res) => {
      setTriageMsg(`Assigned ${res.updated} item(s) to "${triageDomain}" (manual lock).`);
      setSelectedTriage([]);
      qc.invalidateQueries({ queryKey: ['analytics-health'] });
      qc.invalidateQueries({ queryKey: ['analytics-overview'] });
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
    },
  });

  const purgeMissingMutation = useMutation({
    mutationFn: (itemIds?: string[]) => api.purgeMissingItems({ item_ids: itemIds ?? null }),
    onSuccess: (res) => {
      setPurgeMsg(
        `Purged ${res.deleted} missing item(s) and all associated imported data from the index.`,
      );
      qc.invalidateQueries({ queryKey: ['analytics-health'] });
      qc.invalidateQueries({ queryKey: ['analytics-overview'] });
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      qc.invalidateQueries({ queryKey: ['sources'] });
      qc.invalidateQueries({ queryKey: ['system-status'] });
    },
  });

  const kpis = data?.kpis;
  const canonicalDomains = status?.taxonomy.domains || [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-stone-900">Archive Health & Coverage</h1>
          <p className="mt-1 text-sm text-stone-600">
            Spot exact duplicates, missing or offline files, unsupported legacy formats, scanned PDFs needing OCR, and items awaiting triage.
          </p>
        </div>
        <Link
          to="/rules"
          className="inline-flex items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-medium text-stone-700 hover:bg-stone-50"
        >
          <SlidersHorizontal className="h-3.5 w-3.5 text-teal-700" />
          Saved Classification Rules
        </Link>
      </div>

      <AnalyticsFilterBar filters={filters} onChange={setFilters} />

      {/* 6 Actionable KPI Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <HealthKpi
          label="Duplicates"
          value={`${kpis?.duplicate_extra_files ?? 0} extra`}
          sub={`${kpis?.duplicate_groups ?? 0} groups · ${formatBytes(kpis?.reclaimable_bytes ?? 0)}`}
          icon={Copy}
          active={tab === 'duplicates'}
          tone={(kpis?.duplicate_extra_files ?? 0) > 0 ? 'amber' : 'ok'}
          onClick={() => setTab('duplicates')}
        />
        <HealthKpi
          label="Missing / Offline"
          value={String((kpis?.missing_count ?? 0) + (kpis?.offline_count ?? 0))}
          sub={`${kpis?.missing_count ?? 0} missing · ${kpis?.offline_count ?? 0} offline`}
          icon={FolderX}
          active={tab === 'missing'}
          tone={(kpis?.missing_count ?? 0) + (kpis?.offline_count ?? 0) > 0 ? 'rose' : 'ok'}
          onClick={() => setTab('missing')}
        />
        <HealthKpi
          label="Unsupported Legacy"
          value={String(kpis?.unsupported_count ?? 0)}
          sub={`${data?.unsupported_by_ext.length ?? 0} extension(s)`}
          icon={FileWarning}
          active={tab === 'unsupported_ocr'}
          tone={(kpis?.unsupported_count ?? 0) > 0 ? 'amber' : 'ok'}
          onClick={() => setTab('unsupported_ocr')}
        />
        <HealthKpi
          label="PDFs Needing OCR"
          value={String(kpis?.pdfs_needing_ocr_count ?? 0)}
          sub="No embedded text"
          icon={ScanText}
          active={tab === 'unsupported_ocr'}
          tone={(kpis?.pdfs_needing_ocr_count ?? 0) > 0 ? 'amber' : 'ok'}
          onClick={() => setTab('unsupported_ocr')}
        />
        <HealthKpi
          label="Unclassified / Misc"
          value={String(kpis?.unclassified_count ?? 0)}
          sub="Ready for triage"
          icon={Inbox}
          active={tab === 'triage'}
          tone={(kpis?.unclassified_count ?? 0) > 0 ? 'amber' : 'ok'}
          onClick={() => setTab('triage')}
        />
        <HealthKpi
          label="Dated Coverage"
          value={`${kpis?.dated_coverage_pct ?? 0}%`}
          sub={`${kpis?.missing_date_count ?? 0} undated · ${kpis?.media_missing_gps_count ?? 0} no GPS`}
          icon={CalendarOff}
          active={false}
          tone="neutral"
          onClick={() => navigate(buildExplorerUrl({ ...filters }))}
        />
      </div>

      {/* Tab Strip */}
      <div className="inline-flex flex-wrap rounded-xl border border-stone-200 bg-white p-1 text-xs font-medium shadow-2xs">
        {(
          [
            ['duplicates', `Duplicates (${data?.duplicate_groups.length ?? 0})`],
            ['missing', `Missing & Offline (${data?.missing_offline_items.length ?? 0})`],
            ['unsupported_ocr', `Unsupported & OCR (${(kpis?.unsupported_count ?? 0) + (kpis?.pdfs_needing_ocr_count ?? 0)})`],
            ['triage', `Quick Triage (${kpis?.unclassified_count ?? 0})`],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-lg px-3.5 py-1.5 ${
              tab === key ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="rounded-2xl border border-stone-200 bg-white p-12 text-center text-sm text-stone-500">
          Analyzing archive health...
        </div>
      ) : (
        <>
          {/* DUPLICATES TAB */}
          {tab === 'duplicates' && (
            <section className="space-y-3">
              {(data?.duplicate_groups.length ?? 0) === 0 ? (
                <div className="rounded-2xl border border-stone-200 bg-white p-8 text-center text-sm text-stone-500">
                  No exact duplicate content hashes detected across your indexed files.
                </div>
              ) : (
                data!.duplicate_groups.map((grp) => (
                  <div key={grp.content_hash} className="rounded-2xl border border-stone-200 bg-white p-4 text-xs shadow-xs">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-2">
                      <div className="flex items-center gap-2">
                        <span className="rounded-full bg-amber-100 px-2 py-0.5 font-semibold text-amber-900">
                          {grp.copy_count} identical copies
                        </span>
                        <span className="font-mono text-stone-500">
                          {formatBytes(grp.file_size)} each · {formatBytes(grp.reclaimable_bytes)} reclaimable
                        </span>
                      </div>
                      <span className="font-mono text-[10px] text-stone-400">
                        SHA-256: {grp.content_hash.slice(0, 16)}…
                      </span>
                    </div>
                    <ul className="divide-y divide-stone-100">
                      {grp.items.map((it) => (
                        <li key={it.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="font-medium text-stone-900">{it.title}</span>
                              <DomainBadge domain={it.domain} />
                              <span className="text-[11px] text-stone-400">{it.source_name}</span>
                            </div>
                            <div className="truncate font-mono text-[11px] text-stone-500">{it.canonical_path}</div>
                          </div>
                          <button
                            type="button"
                            onClick={() => navigate(buildExplorerUrl({ inspect: it.id }))}
                            className="font-medium text-teal-700 hover:underline"
                          >
                            Inspect →
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))
              )}
            </section>
          )}

          {/* MISSING & OFFLINE TAB */}
          {tab === 'missing' && (
            <section className="rounded-2xl border border-stone-200 bg-white p-4 shadow-xs">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs text-stone-600">
                  Offline items belong to disconnected drives/folders and are never purged automatically.
                </div>
                {(kpis?.missing_count ?? 0) > 0 && (
                  <button
                    type="button"
                    disabled={purgeMissingMutation.isPending}
                    onClick={() => {
                      if (
                        window.confirm(
                          `Permanently remove all ${kpis?.missing_count} missing item(s) and their imported data from the LifeScribe index?`,
                        )
                      ) {
                        setPurgeMsg('');
                        purgeMissingMutation.mutate(undefined);
                      }
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-rose-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-800 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    {purgeMissingMutation.isPending
                      ? 'Purging...'
                      : `Purge All Missing (${kpis?.missing_count ?? 0})`}
                  </button>
                )}
              </div>
              {purgeMsg && (
                <div className="mb-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
                  {purgeMsg}
                </div>
              )}
              {(data?.missing_offline_items.length ?? 0) === 0 ? (
                <div className="py-8 text-center text-sm text-stone-500">
                  All indexed files are currently available on disk.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-stone-200 bg-stone-50 text-[11px] uppercase text-stone-500">
                      <tr>
                        <th className="px-3 py-2">Item & Last Known Path</th>
                        <th className="px-3 py-2">Source</th>
                        <th className="px-3 py-2">Status</th>
                        <th className="px-3 py-2 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100">
                      {data!.missing_offline_items.map((it) => (
                        <tr key={it.id} className="hover:bg-stone-50/70">
                          <td className="max-w-lg px-3 py-2">
                            <div className="font-medium text-stone-900">{it.title}</div>
                            <div className="truncate font-mono text-[11px] text-stone-400">{it.canonical_path}</div>
                          </td>
                          <td className="px-3 py-2 text-stone-600">{it.source_name}</td>
                          <td className="px-3 py-2">
                            <AvailabilityBadge status={it.availability} />
                          </td>
                          <td className="px-3 py-2 text-right">
                            <div className="inline-flex items-center gap-3">
                              <button
                                type="button"
                                onClick={() => navigate(buildExplorerUrl({ inspect: it.id }))}
                                className="font-medium text-teal-700 hover:underline"
                              >
                                Inspect →
                              </button>
                              {it.availability === 'missing' && (
                                <button
                                  type="button"
                                  disabled={purgeMissingMutation.isPending}
                                  onClick={() => {
                                    setPurgeMsg('');
                                    purgeMissingMutation.mutate([it.id]);
                                  }}
                                  className="font-medium text-rose-700 hover:underline disabled:opacity-50"
                                >
                                  Purge
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}

          {/* UNSUPPORTED & OCR NEEDED TAB */}
          {tab === 'unsupported_ocr' && (
            <div className="grid gap-5 lg:grid-cols-2">
              <section className="rounded-2xl border border-stone-200 bg-white p-5 text-xs shadow-xs">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-stone-900">Unsupported Legacy Formats</h2>
                  <button
                    type="button"
                    onClick={() => navigate(buildExplorerUrl({ ...filters, extraction_status: 'unsupported' }))}
                    className="font-medium text-teal-700 hover:underline"
                  >
                    View all in Explorer →
                  </button>
                </div>
                {(data?.unsupported_by_ext.length ?? 0) === 0 ? (
                  <div className="py-6 text-center text-stone-400">No unsupported legacy files found.</div>
                ) : (
                  <div className="space-y-2.5">
                    {data!.unsupported_by_ext.map((row) => (
                      <div key={row.extension} className="rounded-xl border border-stone-200 bg-stone-50/70 p-3">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-sm font-semibold text-stone-900">{row.extension}</span>
                          <span className="font-mono text-stone-600">
                            {row.count} file(s) · {formatBytes(row.total_bytes)}
                          </span>
                        </div>
                        {row.sample_warning && (
                          <div className="mt-1 flex items-start gap-1.5 text-[11px] text-amber-800">
                            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                            <span>{row.sample_warning}</span>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="rounded-2xl border border-stone-200 bg-white p-5 text-xs shadow-xs">
                <h2 className="mb-3 text-sm font-semibold text-stone-900">
                  Scanned PDFs Needing OCR ({data?.pdfs_needing_ocr.length ?? 0})
                </h2>
                {(data?.pdfs_needing_ocr.length ?? 0) === 0 ? (
                  <div className="py-6 text-center text-stone-400">All indexed PDFs have embedded searchable text.</div>
                ) : (
                  <div className="max-h-80 divide-y divide-stone-100 overflow-y-auto">
                    {data!.pdfs_needing_ocr.map((pdf) => (
                      <div key={pdf.id} className="flex items-center justify-between gap-2 py-2">
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-medium text-stone-900">{pdf.title}</div>
                          <div className="truncate font-mono text-[11px] text-stone-400">{pdf.canonical_path}</div>
                        </div>
                        <button
                          type="button"
                          onClick={() => navigate(buildExplorerUrl({ inspect: pdf.id }))}
                          className="shrink-0 font-medium text-teal-700 hover:underline"
                        >
                          Inspect →
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}

          {/* QUICK TRIAGE TAB */}
          {tab === 'triage' && (
            <section className="space-y-3 rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3 text-xs">
                <span className="font-semibold text-stone-900">
                  Unclassified & Misc Items ({data?.unclassified_items.length ?? 0})
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={triageDomain}
                    onChange={(e) => setTriageDomain(e.target.value)}
                    className="rounded-lg border border-stone-300 bg-white px-2.5 py-1"
                  >
                    {canonicalDomains.map((d) => (
                      <option key={d} value={d}>{d}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={selectedTriage.length === 0 || bulkMutation.isPending}
                    onClick={() => bulkMutation.mutate()}
                    className="rounded-lg bg-teal-700 px-3 py-1 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
                  >
                    Assign {selectedTriage.length} selected
                  </button>
                  <Link
                    to="/rules"
                    className="rounded-lg border border-stone-300 px-2.5 py-1 text-stone-700 hover:bg-stone-50"
                  >
                    Full Triage & Rules →
                  </Link>
                </div>
              </div>

              {triageMsg && (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                  {triageMsg}
                </div>
              )}

              {(data?.unclassified_items.length ?? 0) === 0 ? (
                <div className="py-8 text-center text-sm text-stone-500">Zero unclassified or Misc items remaining!</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-stone-200 bg-stone-50 text-[11px] uppercase text-stone-500">
                      <tr>
                        <th className="w-8 px-3 py-2">
                          <input
                            type="checkbox"
                            checked={
                              data!.unclassified_items.length > 0 &&
                              data!.unclassified_items.every((i) => selectedTriage.includes(i.id))
                            }
                            onChange={() =>
                              setSelectedTriage(
                                data!.unclassified_items.every((i) => selectedTriage.includes(i.id))
                                  ? []
                                  : data!.unclassified_items.map((i) => i.id),
                              )
                            }
                          />
                        </th>
                        <th className="px-3 py-2">Title & Path</th>
                        <th className="px-3 py-2">Current</th>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2 text-right">Inspect</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-stone-100">
                      {data!.unclassified_items.map((it) => (
                        <tr key={it.id} className="hover:bg-stone-50/70">
                          <td className="px-3 py-2">
                            <input
                              type="checkbox"
                              checked={selectedTriage.includes(it.id)}
                              onChange={() =>
                                setSelectedTriage((prev) =>
                                  prev.includes(it.id) ? prev.filter((x) => x !== it.id) : [...prev, it.id],
                                )
                              }
                            />
                          </td>
                          <td className="max-w-md px-3 py-2">
                            <div className="truncate font-medium text-stone-900">{it.title}</div>
                            <div className="truncate font-mono text-[11px] text-stone-400">{it.canonical_path}</div>
                          </td>
                          <td className="px-3 py-2">
                            <DomainBadge domain={it.domain} />
                          </td>
                          <td className="px-3 py-2 text-stone-600">{it.content_type}</td>
                          <td className="px-3 py-2 text-right">
                            <button
                              type="button"
                              onClick={() => navigate(buildExplorerUrl({ inspect: it.id }))}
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
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}

function HealthKpi({
  label,
  value,
  sub,
  icon: Icon,
  active,
  tone,
  onClick,
}: {
  label: string;
  value: string;
  sub: string;
  icon: React.ComponentType<{ className?: string }>;
  active: boolean;
  tone: 'ok' | 'amber' | 'rose' | 'neutral';
  onClick: () => void;
}) {
  const iconCls =
    tone === 'rose'
      ? 'bg-rose-50 text-rose-700'
      : tone === 'amber'
        ? 'bg-amber-50 text-amber-700'
        : tone === 'ok'
          ? 'bg-emerald-50 text-emerald-700'
          : 'bg-stone-100 text-stone-700';
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex flex-col justify-between rounded-2xl border bg-white p-3.5 text-left shadow-xs transition-all ${
        active ? 'border-teal-500 ring-1 ring-teal-200' : 'border-stone-200 hover:border-teal-300'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-medium text-stone-500">{label}</span>
        <span className={`rounded-lg p-1.5 ${iconCls}`}>
          <Icon className="h-3.5 w-3.5" />
        </span>
      </div>
      <div className="mt-2 truncate text-base font-semibold text-stone-900">{value}</div>
      <div className="mt-0.5 truncate text-[11px] text-stone-500">{sub}</div>
    </button>
  );
}
