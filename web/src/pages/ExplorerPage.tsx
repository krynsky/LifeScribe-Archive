import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Calendar,
  CheckSquare,
  FileText,
  Film,
  Image as ImageIcon,
  Layers,
  MapPin,
  Search,
  Square,
  Tag,
  X,
} from 'lucide-react';
import { api, formatBytes, formatDuration } from '../api/client';
import { AvailabilityBadge, DomainBadge, ExtractionStatusBadge } from '../components/Badges';
import { ItemInspectorDrawer } from '../components/ItemInspectorDrawer';

const PHOTO_EXTS = new Set(['.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.heic', '.gif', '.bmp']);

export function ExplorerPage() {
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const [searchInput, setSearchInput] = useState(searchParams.get('q') || '');
  const [q, setQ] = useState(searchParams.get('q') || '');
  const [domain, setDomain] = useState(searchParams.get('domain') || '');
  const [contentType, setContentType] = useState(searchParams.get('content_type') || '');
  const [platform, setPlatform] = useState(searchParams.get('source_platform') || '');
  const [country, setCountry] = useState(searchParams.get('country') || '');
  const [city, setCity] = useState(searchParams.get('city') || '');
  const [yearFrom, setYearFrom] = useState(searchParams.get('year_from') || searchParams.get('year') || '');
  const [yearTo, setYearTo] = useState(searchParams.get('year_to') || searchParams.get('year') || '');
  const [availability, setAvailability] = useState(searchParams.get('availability') || '');
  const [extractionStatus, setExtractionStatus] = useState(searchParams.get('extraction_status') || '');
  const [tag, setTag] = useState(searchParams.get('tag') || '');
  const [unclassifiedOnly, setUnclassifiedOnly] = useState(searchParams.get('unclassified_only') === 'true');
  const [sort, setSort] = useState('relevance');
  const [offset, setOffset] = useState(0);
  const limit = 40;

  // Sync incoming URL query parameters when drilling down from Phase 2 dashboards
  useEffect(() => {
    const pQ = searchParams.get('q') || '';
    setSearchInput(pQ);
    setQ(pQ);
    setDomain(searchParams.get('domain') || '');
    setContentType(searchParams.get('content_type') || '');
    setPlatform(searchParams.get('source_platform') || '');
    setCountry(searchParams.get('country') || '');
    setCity(searchParams.get('city') || '');
    setYearFrom(searchParams.get('year_from') || searchParams.get('year') || '');
    setYearTo(searchParams.get('year_to') || searchParams.get('year') || '');
    setAvailability(searchParams.get('availability') || '');
    setExtractionStatus(searchParams.get('extraction_status') || '');
    setTag(searchParams.get('tag') || '');
    setUnclassifiedOnly(searchParams.get('unclassified_only') === 'true');
    const inspectParam = searchParams.get('inspect');
    if (inspectParam) setInspectId(inspectParam);
    setOffset(0);
  }, [searchParams]);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [inspectId, setInspectId] = useState<string | null>(null);
  const [bulkDomain, setBulkDomain] = useState('');
  const [bulkTags, setBulkTags] = useState('');
  const [bulkPrivacy, setBulkPrivacy] = useState('');

  const { data: facets } = useQuery({
    queryKey: ['items-facets'],
    queryFn: api.getFacets,
  });

  const { data: results, isLoading } = useQuery({
    queryKey: [
      'items-search',
      { q, domain, contentType, platform, country, city, yearFrom, yearTo, availability, extractionStatus, tag, unclassifiedOnly, sort, offset },
    ],
    queryFn: () =>
      api.searchItems({
        q,
        domain: domain || undefined,
        content_type: contentType || undefined,
        source_platform: platform || undefined,
        country: country || undefined,
        city: city || undefined,
        year_from: yearFrom ? Number(yearFrom) : undefined,
        year_to: yearTo ? Number(yearTo) : undefined,
        availability: availability || undefined,
        extraction_status: extractionStatus || undefined,
        tag: tag || undefined,
        unclassified_only: unclassifiedOnly || undefined,
        sort,
        offset,
        limit,
      }),
  });

  const bulkMutation = useMutation({
    mutationFn: () =>
      api.bulkTriage({
        item_ids: selectedIds,
        domain: bulkDomain || null,
        privacy_label: bulkPrivacy || null,
        add_tags: bulkTags
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean)
          .map((value) => ({ tag_type: 'keyword', value })),
      }),
    onSuccess: () => {
      setSelectedIds([]);
      setBulkDomain('');
      setBulkTags('');
      setBulkPrivacy('');
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
    },
  });

  const items = results?.items || [];
  const total = results?.total || 0;
  const canonicalDomains = facets?.canonical_domains || [];

  const activeFilters: { label: string; clear: () => void }[] = [];
  if (q) activeFilters.push({ label: `Search: "${q}"`, clear: () => { setQ(''); setSearchInput(''); setOffset(0); } });
  if (domain) activeFilters.push({ label: `Domain: ${domain}`, clear: () => { setDomain(''); setOffset(0); } });
  if (unclassifiedOnly) activeFilters.push({ label: 'Unclassified / Misc', clear: () => { setUnclassifiedOnly(false); setOffset(0); } });
  if (contentType) activeFilters.push({ label: `Type: ${contentType}`, clear: () => { setContentType(''); setOffset(0); } });
  if (platform) activeFilters.push({ label: `Platform: ${platform}`, clear: () => { setPlatform(''); setOffset(0); } });
  if (country) activeFilters.push({ label: `Country: ${country}`, clear: () => { setCountry(''); setOffset(0); } });
  if (city) activeFilters.push({ label: `City: ${city}`, clear: () => { setCity(''); setOffset(0); } });
  if (yearFrom || yearTo) {
    const label = yearFrom === yearTo ? `Year: ${yearFrom}` : `Years: ${yearFrom || '…'}–${yearTo || '…'}`;
    activeFilters.push({ label, clear: () => { setYearFrom(''); setYearTo(''); setOffset(0); } });
  }
  if (availability) activeFilters.push({ label: `Status: ${availability}`, clear: () => { setAvailability(''); setOffset(0); } });
  if (extractionStatus) activeFilters.push({ label: `Extract: ${extractionStatus}`, clear: () => { setExtractionStatus(''); setOffset(0); } });
  if (tag) activeFilters.push({ label: `Tag: ${tag}`, clear: () => { setTag(''); setOffset(0); } });

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectAllVisible = () => {
    if (items.length > 0 && items.every((it) => selectedIds.includes(it.id))) {
      setSelectedIds([]);
    } else {
      setSelectedIds(items.map((it) => it.id));
    }
  };

  return (
    <div className="space-y-4">
      {/* Top Search Bar */}
      <div className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-xs sm:flex-row sm:items-center">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setQ(searchInput.trim());
            setOffset(0);
          }}
          className="relative flex flex-1 items-center gap-2"
        >
          <Search className="pointer-events-none absolute left-3 h-4 w-4 text-stone-400" />
          <input
            type="text"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search documents, transcripts, XMP people, locations, bookmarks, or notes (FTS5)..."
            className="w-full rounded-xl border border-stone-300 bg-stone-50/50 py-2 pl-9 pr-9 text-sm text-stone-900 focus:border-teal-600 focus:bg-white focus:outline-none"
          />
          {searchInput && (
            <button
              type="button"
              onClick={() => {
                setSearchInput('');
                setQ('');
                setOffset(0);
              }}
              className="absolute right-24 text-stone-400 hover:text-stone-700"
            >
              <X className="h-4 w-4" />
            </button>
          )}
          <button
            type="submit"
            className="shrink-0 rounded-xl bg-teal-700 px-4 py-2 text-xs font-medium text-white hover:bg-teal-800"
          >
            Search
          </button>
        </form>

        <div className="flex items-center gap-2">
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value);
              setOffset(0);
            }}
            className="rounded-xl border border-stone-300 bg-white px-3 py-2 text-xs font-medium text-stone-700"
            aria-label="Sort results"
          >
            <option value="relevance">Sort: Relevance</option>
            <option value="date_desc">Event Date (Newest)</option>
            <option value="date_asc">Event Date (Oldest)</option>
            <option value="updated_desc">Recently Indexed</option>
            <option value="title_asc">Title (A–Z)</option>
            <option value="size_desc">Largest Files</option>
          </select>
        </div>
      </div>

      {/* Active filter pills */}
      {activeFilters.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {activeFilters.map((f) => (
            <button
              key={f.label}
              type="button"
              onClick={f.clear}
              className="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-1 text-teal-900 hover:bg-teal-100"
            >
              <span>{f.label}</span>
              <X className="h-3 w-3" />
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              setSearchInput('');
              setQ('');
              setDomain('');
              setContentType('');
              setPlatform('');
              setCountry('');
              setCity('');
              setYearFrom('');
              setYearTo('');
              setAvailability('');
              setExtractionStatus('');
              setTag('');
              setUnclassifiedOnly(false);
              setSearchParams({});
              setOffset(0);
            }}
            className="px-2 text-stone-500 underline hover:text-stone-800"
          >
            Clear all
          </button>
        </div>
      )}

      {/* Bulk Triage Sticky Bar */}
      {selectedIds.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-teal-300 bg-teal-50 px-4 py-2.5 text-xs shadow-xs">
          <span className="font-semibold text-teal-950">{selectedIds.length} selected</span>
          <select
            value={bulkDomain}
            onChange={(e) => setBulkDomain(e.target.value)}
            className="rounded-lg border border-teal-300 bg-white px-2.5 py-1 text-xs"
          >
            <option value="">Set domain (manual lock)...</option>
            {canonicalDomains.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
          <input
            type="text"
            value={bulkTags}
            onChange={(e) => setBulkTags(e.target.value)}
            placeholder="Add tags (comma-separated)"
            className="rounded-lg border border-teal-300 bg-white px-2.5 py-1 text-xs"
          />
          <select
            value={bulkPrivacy}
            onChange={(e) => setBulkPrivacy(e.target.value)}
            className="rounded-lg border border-teal-300 bg-white px-2.5 py-1 text-xs"
          >
            <option value="">Privacy...</option>
            <option value="private">private</option>
            <option value="shareable">shareable</option>
            <option value="publishable">publishable</option>
            <option value="restricted">restricted</option>
          </select>
          <button
            type="button"
            disabled={bulkMutation.isPending || (!bulkDomain && !bulkTags.trim() && !bulkPrivacy)}
            onClick={() => bulkMutation.mutate()}
            className="rounded-lg bg-teal-700 px-3 py-1 font-medium text-white hover:bg-teal-800 disabled:opacity-50"
          >
            {bulkMutation.isPending ? 'Applying...' : 'Apply Triage'}
          </button>
          <button
            type="button"
            onClick={() => setSelectedIds([])}
            className="ml-auto text-stone-600 hover:text-stone-900"
          >
            Clear selection
          </button>
        </div>
      )}

      {/* Main Split: Facets Sidebar + Results List */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Facets Sidebar */}
        <aside className="space-y-4 lg:col-span-3">
          <FacetGroup
            title="Life Domains"
            items={facets?.domains || []}
            active={domain}
            onSelect={(v) => { setDomain(v === domain ? '' : v); setOffset(0); }}
          />
          <FacetGroup
            title="Content Types"
            items={facets?.content_types || []}
            active={contentType}
            onSelect={(v) => { setContentType(v === contentType ? '' : v); setOffset(0); }}
          />
          <FacetGroup
            title="Countries"
            items={facets?.countries || []}
            active={country}
            onSelect={(v) => { setCountry(v === country ? '' : v); setOffset(0); }}
          />
          <FacetGroup
            title="Event Years"
            items={facets?.years || []}
            active={yearFrom && yearFrom === yearTo ? yearFrom : ''}
            onSelect={(v) => {
              const same = yearFrom === v && yearTo === v;
              setYearFrom(same ? '' : v);
              setYearTo(same ? '' : v);
              setOffset(0);
            }}
          />
          <FacetGroup
            title="Source Platforms"
            items={facets?.source_platforms || []}
            active={platform}
            onSelect={(v) => { setPlatform(v === platform ? '' : v); setOffset(0); }}
          />
          <FacetGroup
            title="Extraction & Availability"
            items={[
              ...(facets?.availability || []),
              ...(facets?.extraction_statuses || []).map((s) => ({ value: `ex:${s.value}`, label: String(s.value).replace('_', ' '), count: s.count })),
            ]}
            active={availability || (extractionStatus ? `ex:${extractionStatus}` : '')}
            onSelect={(v) => {
              if (v.startsWith('ex:')) {
                const raw = v.slice(3);
                setExtractionStatus(raw === extractionStatus ? '' : raw);
                setAvailability('');
              } else {
                setAvailability(v === availability ? '' : v);
                setExtractionStatus('');
              }
              setOffset(0);
            }}
          />
          {(facets?.top_tags?.length || 0) > 0 && (
            <div className="rounded-2xl border border-stone-200 bg-white p-3.5">
              <div className="mb-2 text-xs font-semibold text-stone-800">Top Tags & People</div>
              <div className="flex flex-wrap gap-1">
                {facets!.top_tags.slice(0, 20).map((t) => (
                  <button
                    key={`${t.tag_type}-${t.value}`}
                    type="button"
                    onClick={() => { setTag(t.value === tag ? '' : t.value); setOffset(0); }}
                    className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                      tag === t.value
                        ? 'border-teal-600 bg-teal-700 text-white'
                        : 'border-stone-200 bg-stone-50 text-stone-700 hover:bg-stone-100'
                    }`}
                  >
                    {t.value} <span className="opacity-60">({t.count})</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </aside>

        {/* Results Panel */}
        <div className="space-y-3 lg:col-span-9">
          <div className="flex items-center justify-between text-xs text-stone-600">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={toggleSelectAllVisible}
                className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-1 text-stone-700 hover:bg-stone-50"
              >
                {items.length > 0 && items.every((it) => selectedIds.includes(it.id)) ? (
                  <CheckSquare className="h-3.5 w-3.5 text-teal-700" />
                ) : (
                  <Square className="h-3.5 w-3.5 text-stone-400" />
                )}
                Select page
              </button>
              <span>
                Showing <strong>{items.length}</strong> of <strong>{total.toLocaleString()}</strong> items
              </span>
            </div>
            {total > limit && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - limit))}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 disabled:opacity-40"
                >
                  Prev
                </button>
                <button
                  type="button"
                  disabled={offset + limit >= total}
                  onClick={() => setOffset(offset + limit)}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            )}
          </div>

          {isLoading ? (
            <div className="rounded-2xl border border-stone-200 bg-white p-12 text-center text-sm text-stone-500">
              Searching archive...
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-12 text-center text-sm text-stone-500">
              No matching items found. Try adjusting filters or register a folder in <strong>Sources & Scans</strong>.
            </div>
          ) : (
            <div className="space-y-2">
              {items.map((item) => {
                const isPhoto = PHOTO_EXTS.has(item.extension.toLowerCase()) && item.availability === 'available';
                const checked = selectedIds.includes(item.id);
                return (
                  <div
                    key={item.id}
                    className={`group flex items-start gap-3 rounded-2xl border bg-white p-3.5 transition-all hover:border-teal-300 hover:shadow-xs ${
                      checked ? 'border-teal-500 ring-1 ring-teal-200' : 'border-stone-200'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleSelect(item.id)}
                      className="mt-1 h-4 w-4 rounded border-stone-300 text-teal-700 focus:ring-teal-600"
                      aria-label={`Select ${item.title}`}
                    />

                    {/* Media thumbnail or type icon */}
                    <button
                      type="button"
                      onClick={() => setInspectId(item.id)}
                      className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-stone-200 bg-stone-50 text-stone-400"
                    >
                      {isPhoto ? (
                        <img
                          src={`/api/items/${item.id}/thumbnail`}
                          alt=""
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                      ) : item.content_type === 'video' ? (
                        <Film className="h-5 w-5 text-sky-600" />
                      ) : item.content_type === 'photo' ? (
                        <ImageIcon className="h-5 w-5 text-amber-600" />
                      ) : item.parent_item_id ? (
                        <Layers className="h-5 w-5 text-violet-600" />
                      ) : (
                        <FileText className="h-5 w-5 text-stone-500" />
                      )}
                    </button>

                    <div className="min-w-0 flex-1 cursor-pointer" onClick={() => setInspectId(item.id)}>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="truncate text-sm font-semibold text-stone-900 group-hover:text-teal-800">
                          {item.title}
                        </span>
                        <DomainBadge domain={item.domain} source={item.domain_source} />
                        <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-stone-600">
                          {item.content_type}
                        </span>
                        <ExtractionStatusBadge status={item.extraction_status} />
                        {item.availability !== 'available' && <AvailabilityBadge status={item.availability} />}
                      </div>

                      <div className="mt-1 truncate font-mono text-[11px] text-stone-400">
                        {item.canonical_path}
                      </div>

                      {item.match_snippet && (
                        <p className="mt-1.5 line-clamp-2 rounded-lg bg-amber-50/70 px-2.5 py-1 text-xs text-stone-700">
                          {item.match_snippet}
                        </p>
                      )}

                      <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-stone-500">
                        {item.primary_date ? (
                          <span className="inline-flex items-center gap-1 text-stone-700">
                            <Calendar className="h-3 w-3 text-teal-700" />
                            {item.primary_date_type || 'date'}: <strong>{item.primary_date.slice(0, 10)}</strong>
                          </span>
                        ) : (
                          <span className="text-stone-400">No event date</span>
                        )}
                        {item.places && item.places.length > 0 && (
                          <span className="inline-flex items-center gap-1 text-stone-700">
                            <MapPin className="h-3 w-3 text-sky-600" />
                            {item.places.join(' · ')}
                          </span>
                        )}
                        {item.word_count > 0 && <span>{item.word_count.toLocaleString()} words</span>}
                        {item.duration_seconds != null && <span>{formatDuration(item.duration_seconds)}</span>}
                        {item.file_size > 0 && <span>{formatBytes(item.file_size)}</span>}
                      </div>

                      {item.tags && item.tags.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {item.tags.slice(0, 8).map((t, idx) => (
                            <span
                              key={`${t.tag_type}-${t.value}-${idx}`}
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] ${
                                t.source === 'manual'
                                  ? 'bg-indigo-50 text-indigo-800'
                                  : t.source === 'xmp_mwg_face'
                                    ? 'bg-amber-50 text-amber-800'
                                    : 'bg-stone-100 text-stone-600'
                              }`}
                            >
                              <Tag className="h-2.5 w-2.5 opacity-60" />
                              {t.value}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Metadata Inspector & Manual Annotations Drawer */}
      <ItemInspectorDrawer
        itemId={inspectId}
        canonicalDomains={canonicalDomains}
        onClose={() => setInspectId(null)}
        onSelectItem={(id) => setInspectId(id)}
      />
    </div>
  );
}

function FacetGroup({
  title,
  items,
  active,
  onSelect,
}: {
  title: string;
  items: { value: string | number; label?: string; count: number }[];
  active: string;
  onSelect: (val: string) => void;
}) {
  if (!items.length) return null;
  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-3.5">
      <div className="mb-2 text-xs font-semibold text-stone-800">{title}</div>
      <div className="max-h-48 space-y-0.5 overflow-y-auto">
        {items.map((it) => {
          const valStr = String(it.value);
          const isSelected = active === valStr;
          return (
            <button
              key={valStr}
              type="button"
              onClick={() => onSelect(valStr)}
              className={`flex w-full items-center justify-between rounded-lg px-2 py-1 text-left text-xs transition-colors ${
                isSelected ? 'bg-teal-700 font-medium text-white' : 'text-stone-700 hover:bg-stone-100'
              }`}
            >
              <span className="truncate">{it.label || valStr}</span>
              <span className={`ml-2 text-[11px] ${isSelected ? 'text-teal-100' : 'text-stone-400'}`}>
                {it.count}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
