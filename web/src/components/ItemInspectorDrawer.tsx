import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  AudioLines,
  Calendar,
  Check,
  Clock,
  Download,
  FileScan,
  FileText,
  FolderOpen,
  Lock,
  MapPin,
  Plus,
  RefreshCw,
  Save,
  Tag,
  Trash2,
  User,
  X,
} from 'lucide-react';
import { api, formatBytes, formatDuration } from '../api/client';
import { AvailabilityBadge, DomainBadge, ExtractionStatusBadge } from './Badges';

interface Props {
  itemId: string | null;
  canonicalDomains: string[];
  onClose: () => void;
  onSelectItem: (id: string) => void;
}

const PRIVACY_LABELS = ['private', 'shareable', 'publishable', 'restricted'];
const PHOTO_EXTS = new Set(['.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.heic', '.gif', '.bmp']);

export function ItemInspectorDrawer({ itemId, canonicalDomains, onClose, onSelectItem }: Props) {
  const qc = useQueryClient();
  const { data: item, isLoading, isError } = useQuery({
    queryKey: ['item-detail', itemId],
    queryFn: () => api.getItem(itemId!),
    enabled: Boolean(itemId),
  });
  const { data: tagsOverview } = useQuery({
    queryKey: ['settings-tags'],
    queryFn: () => api.getTags({ limit: 100 }),
    enabled: Boolean(itemId),
  });
  const suggestedTags = Array.from(
    new Set([
      ...(tagsOverview?.managed_tags || []).map((t) => t.value),
      ...(tagsOverview?.used_tags || []).map((t) => t.value),
    ]),
  ).sort((a, b) => a.localeCompare(b));

  const [domain, setDomain] = useState('');
  const [privacy, setPrivacy] = useState('private');
  const [notes, setNotes] = useState('');
  const [manualTags, setManualTags] = useState<{ tag_type: string; value: string }[]>([]);
  const [newTagType, setNewTagType] = useState('keyword');
  const [newTagValue, setNewTagValue] = useState('');
  const [manualDate, setManualDate] = useState('');
  const [savedNotice, setSavedNotice] = useState(false);
  const [enrichNotice, setEnrichNotice] = useState<string | null>(null);

  const transcribeOneMutation = useMutation({
    mutationFn: (id: string) => api.runTranscription({ item_ids: [id], limit: 1 }),
    onSuccess: () => {
      setEnrichNotice('Queued media transcription job. Refresh shortly for timestamped transcript.');
      qc.invalidateQueries({ queryKey: ['enrichment-status'] });
    },
  });

  const ocrOneMutation = useMutation({
    mutationFn: ({ id, target }: { id: string; target: 'pdfs' | 'images' }) =>
      api.runOcr({ item_ids: [id], limit: 1, target }),
    onSuccess: (_job, vars) => {
      setEnrichNotice(
        `Queued local ${vars.target === 'images' ? 'image' : 'PDF'} OCR job. Refresh shortly for extracted text.`,
      );
      qc.invalidateQueries({ queryKey: ['enrichment-status'] });
    },
  });

  const rescanOneMutation = useMutation({
    mutationFn: (id: string) => api.rescanItem(id),
    onSuccess: (res) => {
      if (res.status === 'deleted') {
        qc.invalidateQueries({ queryKey: ['items-search'] });
        qc.invalidateQueries({ queryKey: ['items-facets'] });
        qc.invalidateQueries({ queryKey: ['sources'] });
        qc.invalidateQueries({ queryKey: ['analytics-health'] });
        onClose();
        return;
      }
      setEnrichNotice(
        res.status === 'updated'
          ? 'Re-scanned file metadata & XMP in place (manual annotations and OCR preserved).'
          : `File status updated: ${res.status}.`,
      );
      qc.invalidateQueries({ queryKey: ['item-detail', itemId] });
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      qc.invalidateQueries({ queryKey: ['sources'] });
    },
  });

  const deleteOneMutation = useMutation({
    mutationFn: (id: string) => api.deleteItem(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      qc.invalidateQueries({ queryKey: ['sources'] });
      qc.invalidateQueries({ queryKey: ['analytics-health'] });
      qc.invalidateQueries({ queryKey: ['system-status'] });
      onClose();
    },
  });

  useEffect(() => {
    setSavedNotice(false);
    setEnrichNotice(null);
  }, [itemId]);

  useEffect(() => {
    if (!item) return;
    setDomain(item.domain);
    setPrivacy(item.privacy_label);
    setNotes(item.user_notes || '');
    setManualTags(
      item.tags
        .filter((t) => t.source === 'manual')
        .map((t) => ({ tag_type: t.tag_type, value: t.value })),
    );
    const firstManualDate = item.dates.find((d) => d.source === 'manual');
    setManualDate(firstManualDate?.date_value || '');
  }, [item]);

  const saveMutation = useMutation({
    mutationFn: () =>
      api.patchItem(itemId!, {
        domain: domain !== item?.domain || item?.domain_source === 'manual' ? domain : undefined,
        privacy_label: privacy,
        user_notes: notes,
        manual_tags: manualTags,
        manual_dates: manualDate.trim() ? [{ date_value: manualDate.trim(), date_type: 'document_date' }] : [],
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['item-detail', itemId] });
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      setSavedNotice(true);
      setTimeout(() => setSavedNotice(false), 2500);
    },
  });

  if (!itemId) return null;

  const isPhoto = item ? PHOTO_EXTS.has(item.extension.toLowerCase()) : false;
  const autoTags = item?.tags.filter((t) => t.source !== 'manual') || [];

  const handleAddManualTag = () => {
    const val = newTagValue.trim();
    if (!val) return;
    if (!manualTags.some((t) => t.tag_type === newTagType && t.value.toLowerCase() === val.toLowerCase())) {
      setManualTags([...manualTags, { tag_type: newTagType, value: val }]);
    }
    setNewTagValue('');
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-stone-900/30 backdrop-blur-[1px]" onClick={onClose}>
      <div
        className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-stone-200 px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-base font-semibold text-stone-900">
              {item ? item.title : 'Loading item...'}
            </h2>
            {item && (
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                <DomainBadge domain={item.domain} source={item.domain_source} />
                <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-700">
                  {item.content_type}
                </span>
                <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-stone-600">
                  {item.source_platform}
                </span>
                <ExtractionStatusBadge status={item.extraction_status} />
                <AvailabilityBadge status={item.availability} />
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-800"
            aria-label="Close inspector"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {isLoading && <div className="py-12 text-center text-sm text-stone-500">Loading metadata...</div>}
          {isError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              Could not load item details.
            </div>
          )}

          {item && (
            <>
              {/* Photo thumbnail preview */}
              {isPhoto && item.availability === 'available' && (
                <div className="overflow-hidden rounded-xl border border-stone-200 bg-stone-950/5">
                  <img
                    src={`/api/items/${item.id}/thumbnail`}
                    alt={item.title}
                    className="max-h-72 w-full object-contain"
                  />
                </div>
              )}

              {/* Warnings */}
              {item.warning && (
                <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <span>{item.warning}</span>
                </div>
              )}

              {/* File & Provenance */}
              <section className="rounded-xl border border-stone-200 bg-stone-50/70 p-3.5 text-xs">
                <div className="mb-2 flex items-center justify-between">
                  <span className="flex items-center gap-1.5 font-semibold text-stone-800">
                    <FolderOpen className="h-3.5 w-3.5 text-teal-700" />
                    File & Provenance
                  </span>
                  <div className="flex items-center gap-1.5">
                    {!item.parent_item_id &&
                      item.availability === 'available' &&
                      (item.content_type === 'audio' || item.content_type === 'video') &&
                      item.chunks.length === 0 && (
                        <button
                          type="button"
                          onClick={() => {
                            setEnrichNotice(null);
                            transcribeOneMutation.mutate(item.id);
                          }}
                          disabled={transcribeOneMutation.isPending}
                          className="inline-flex items-center gap-1 rounded-md border border-teal-300 bg-teal-50 px-2 py-1 text-[11px] font-medium text-teal-900 hover:bg-teal-100 disabled:opacity-50"
                        >
                          <AudioLines className="h-3 w-3" />
                          Transcribe
                        </button>
                      )}
                    {!item.parent_item_id &&
                      item.availability === 'available' &&
                      ((item.extension.toLowerCase() === '.pdf' &&
                        (item.word_count === 0 || (item.warning || '').toLowerCase().includes('ocr'))) ||
                        (item.content_type === 'photo' &&
                          !item.chunks.some((c) => c.locator.toLowerCase().includes('ocr')))) && (
                        <button
                          type="button"
                          onClick={() => {
                            setEnrichNotice(null);
                            ocrOneMutation.mutate({
                              id: item.id,
                              target: item.extension.toLowerCase() === '.pdf' ? 'pdfs' : 'images',
                            });
                          }}
                          disabled={ocrOneMutation.isPending}
                          className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50"
                        >
                          <FileScan className="h-3 w-3" />
                          Run OCR
                        </button>
                      )}
                    {!item.parent_item_id && (
                      <button
                        type="button"
                        onClick={() => {
                          setEnrichNotice(null);
                          rescanOneMutation.mutate(item.id);
                        }}
                        disabled={rescanOneMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-md border border-teal-300 bg-white px-2 py-1 text-[11px] font-medium text-teal-800 hover:bg-teal-50 disabled:opacity-50"
                        title="Force immediate metadata & XMP re-extraction for this file"
                      >
                        <RefreshCw className={`h-3 w-3 ${rescanOneMutation.isPending ? 'animate-spin' : ''}`} />
                        {rescanOneMutation.isPending ? 'Scanning...' : 'Re-scan File'}
                      </button>
                    )}
                    {!item.parent_item_id && item.availability === 'available' && (
                      <a
                        href={`/api/items/${item.id}/original`}
                        className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-white px-2 py-1 text-[11px] font-medium text-stone-700 hover:bg-stone-100"
                      >
                        <Download className="h-3 w-3" />
                        Download Original
                      </a>
                    )}
                    {!item.parent_item_id && (
                      <button
                        type="button"
                        onClick={() => {
                          if (
                            window.confirm(
                              `Remove "${item.title}" and all its imported data from the LifeScribe index? Original file on disk is NOT deleted.`,
                            )
                          ) {
                            deleteOneMutation.mutate(item.id);
                          }
                        }}
                        disabled={deleteOneMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-1 text-[11px] font-medium text-stone-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                        title="Remove item from index (never deletes original file)"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                </div>
                {enrichNotice && (
                  <div className="mb-2 rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1.5 text-[11px] text-teal-900">
                    {enrichNotice}
                  </div>
                )}
                {(transcribeOneMutation.error || ocrOneMutation.error || rescanOneMutation.error || deleteOneMutation.error) && (
                  <div className="mb-2 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-800">
                    {((transcribeOneMutation.error || ocrOneMutation.error || rescanOneMutation.error || deleteOneMutation.error) as Error).message}
                  </div>
                )}
                <div className="break-all font-mono text-[11px] text-stone-700">{item.canonical_path}</div>
                <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-stone-600 sm:grid-cols-3">
                  <div>Source: <strong className="text-stone-800">{item.source_name}</strong></div>
                  <div>Size: <strong className="text-stone-800">{formatBytes(item.file_size)}</strong></div>
                  <div>Extractor: <strong className="text-stone-800">{item.extractor_name}</strong></div>
                  <div>Words: <strong className="text-stone-800">{item.word_count.toLocaleString()}</strong></div>
                  <div>Domain Rule: <strong className="text-stone-800">{item.domain_source}</strong></div>
                  {item.duration_seconds != null && (
                    <div>Duration: <strong className="text-stone-800">{formatDuration(item.duration_seconds)}</strong></div>
                  )}
                </div>
                {item.paths.length > 1 && (
                  <div className="mt-2 border-t border-stone-200 pt-2">
                    <div className="text-[11px] font-medium text-stone-600">Path History (Moved / Relinked):</div>
                    <ul className="mt-1 space-y-0.5 font-mono text-[10px] text-stone-500">
                      {item.paths.map((p) => (
                        <li key={p.path} className="truncate">
                          {p.is_current ? '● ' : '○ '}
                          {p.path}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </section>

              {/* Dates & Locations */}
              <div className="grid gap-3 sm:grid-cols-2">
                <section className="rounded-xl border border-stone-200 p-3.5 text-xs">
                  <div className="mb-2 flex items-center gap-1.5 font-semibold text-stone-800">
                    <Calendar className="h-3.5 w-3.5 text-teal-700" />
                    Event / Document Dates ({item.dates.length})
                  </div>
                  {item.dates.length === 0 ? (
                    <div className="text-stone-400">No embedded event date (filesystem mtime is never fabricated as capture date).</div>
                  ) : (
                    <ul className="max-h-36 space-y-1 overflow-y-auto">
                      {item.dates.slice(0, 15).map((d) => (
                        <li key={d.id} className="flex items-center justify-between gap-2">
                          <span className="font-mono text-stone-800">{d.date_value}</span>
                          <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] text-stone-600">
                            {d.date_type} · {d.source}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="rounded-xl border border-stone-200 p-3.5 text-xs">
                  <div className="mb-2 flex items-center gap-1.5 font-semibold text-stone-800">
                    <MapPin className="h-3.5 w-3.5 text-teal-700" />
                    Locations & GPS ({item.locations.length})
                  </div>
                  {item.locations.length === 0 ? (
                    <div className="text-stone-400">No GPS or place metadata recorded.</div>
                  ) : (
                    <ul className="max-h-36 space-y-1.5 overflow-y-auto">
                      {item.locations.slice(0, 15).map((loc) => (
                        <li key={loc.id} className="rounded-lg bg-stone-50 px-2 py-1">
                          <div className="font-medium text-stone-800">
                            {loc.place_label || [loc.city, loc.region, loc.country].filter(Boolean).join(', ') || 'Coordinates'}
                          </div>
                          <div className="flex items-center justify-between text-[10px] text-stone-500">
                            <span>
                              {loc.latitude != null && loc.longitude != null
                                ? `${loc.latitude.toFixed(4)}, ${loc.longitude.toFixed(4)}`
                                : 'Manual place'}
                            </span>
                            <span>
                              {loc.source} {loc.verified ? '· verified' : '· unverified'}
                            </span>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>

              {/* Automated Tags (XMP / MWG-RS / Export / Rules) */}
              {autoTags.length > 0 && (
                <section className="rounded-xl border border-stone-200 p-3.5 text-xs">
                  <div className="mb-2 flex items-center gap-1.5 font-semibold text-stone-800">
                    <Tag className="h-3.5 w-3.5 text-teal-700" />
                    Extracted & Rule Tags ({autoTags.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {autoTags.map((t, idx) => (
                      <span
                        key={`${t.tag_type}-${t.value}-${t.source}-${idx}`}
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] ${
                          t.source === 'xmp_mwg_face'
                            ? 'border-amber-200 bg-amber-50 text-amber-900'
                            : 'border-stone-200 bg-stone-50 text-stone-700'
                        }`}
                        title={`Type: ${t.tag_type} | Source: ${t.source} | ${t.verified ? 'Verified' : 'Unverified'}`}
                      >
                        {t.tag_type === 'person' && <User className="h-3 w-3" />}
                        <span>{t.value}</span>
                        <span className="text-[9px] opacity-70">
                          {t.source === 'xmp_mwg_face' ? 'MWG-RS unverified' : t.source}
                        </span>
                      </span>
                    ))}
                  </div>
                </section>
              )}

              {/* Manual Annotations Editor */}
              <section className="rounded-xl border border-teal-200 bg-teal-50/35 p-4 text-xs">
                <div className="mb-3 flex items-center justify-between">
                  <span className="flex items-center gap-1.5 font-semibold text-teal-950">
                    <Lock className="h-3.5 w-3.5 text-teal-700" />
                    Manual Annotations (Protected on Re-scan)
                  </span>
                  {savedNotice && (
                    <span className="inline-flex items-center gap-1 text-emerald-700">
                      <Check className="h-3.5 w-3.5" /> Saved
                    </span>
                  )}
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-stone-700">Life Domain (Locked)</label>
                    <select
                      value={domain}
                      onChange={(e) => setDomain(e.target.value)}
                      className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs focus:border-teal-600 focus:outline-none"
                    >
                      {canonicalDomains.map((d) => (
                        <option key={d} value={d}>{d}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-stone-700">Privacy Label</label>
                    <select
                      value={privacy}
                      onChange={(e) => setPrivacy(e.target.value)}
                      className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs focus:border-teal-600 focus:outline-none"
                    >
                      {PRIVACY_LABELS.map((p) => (
                        <option key={p} value={p}>{p}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-stone-700">Manual Event Date</label>
                    <input
                      type="text"
                      value={manualDate}
                      onChange={(e) => setManualDate(e.target.value)}
                      placeholder="YYYY-MM-DD"
                      className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs focus:border-teal-600 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="mt-3">
                  <label className="mb-1 block text-[11px] font-medium text-stone-700">Notes</label>
                  <textarea
                    rows={3}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Add context, provenance notes, or memory details (searchable via FTS5)..."
                    className="w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-xs focus:border-teal-600 focus:outline-none"
                  />
                </div>

                <div className="mt-3">
                  <label className="mb-1 block text-[11px] font-medium text-stone-700">Manual Tags (Verified)</label>
                  <div className="mb-2 flex flex-wrap gap-1.5">
                    {manualTags.map((t, i) => (
                      <span
                        key={`${t.tag_type}-${t.value}-${i}`}
                        className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] text-indigo-900"
                      >
                        <span className="text-[10px] opacity-70">{t.tag_type}:</span>
                        {t.value}
                        <button
                          type="button"
                          onClick={() => setManualTags(manualTags.filter((_, idx) => idx !== i))}
                          className="ml-0.5 text-indigo-500 hover:text-indigo-900"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <select
                      value={newTagType}
                      onChange={(e) => setNewTagType(e.target.value)}
                      className="rounded-lg border border-stone-300 bg-white px-2 py-1.5 text-xs"
                    >
                      <option value="keyword">keyword</option>
                      <option value="person">person</option>
                      <option value="place">place</option>
                      <option value="topic">topic</option>
                    </select>
                    <input
                      type="text"
                      list="lifescribe-tag-suggestions"
                      value={newTagValue}
                      onChange={(e) => setNewTagValue(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleAddManualTag();
                        }
                      }}
                      placeholder="Add manual person, place, or keyword..."
                      className="flex-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs focus:border-teal-600 focus:outline-none"
                    />
                    <datalist id="lifescribe-tag-suggestions">
                      {suggestedTags.map((v) => (
                        <option key={v} value={v} />
                      ))}
                    </datalist>
                    <button
                      type="button"
                      onClick={handleAddManualTag}
                      className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-100"
                    >
                      <Plus className="h-3.5 w-3.5" /> Add
                    </button>
                  </div>
                </div>

                <div className="mt-4 flex items-center justify-between">
                  {saveMutation.isError ? (
                    <span className="text-rose-700">{(saveMutation.error as Error).message}</span>
                  ) : (
                    <span className="text-[11px] text-stone-500">
                      Saving locks your domain choice against automatic rule overwrites.
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => saveMutation.mutate()}
                    disabled={saveMutation.isPending}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saveMutation.isPending ? 'Saving...' : 'Save Annotations'}
                  </button>
                </div>
              </section>

              {/* Extracted Child Records (e.g. WordPress posts) */}
              {item.children.length > 0 && (
                <section className="rounded-xl border border-stone-200 p-3.5 text-xs">
                  <div className="mb-2 font-semibold text-stone-800">
                    Extracted Child Records ({item.children.length})
                  </div>
                  <div className="max-h-48 divide-y divide-stone-100 overflow-y-auto">
                    {item.children.map((ch) => (
                      <button
                        key={ch.id}
                        type="button"
                        onClick={() => onSelectItem(ch.id)}
                        className="flex w-full items-center justify-between py-2 text-left hover:bg-stone-50"
                      >
                        <span className="truncate font-medium text-teal-800">{ch.title}</span>
                        <span className="ml-2 shrink-0 font-mono text-[11px] text-stone-500">
                          {ch.primary_date?.slice(0, 10) || 'undated'}
                        </span>
                      </button>
                    ))}
                  </div>
                </section>
              )}

              {/* Searchable Chunks & Transcripts */}
              <section className="rounded-xl border border-stone-200 p-3.5 text-xs">
                <div className="mb-2 flex items-center gap-1.5 font-semibold text-stone-800">
                  <FileText className="h-3.5 w-3.5 text-teal-700" />
                  Indexed Chunks & Transcripts ({item.chunks.length})
                </div>
                {item.chunks.length === 0 ? (
                  <div className="text-stone-400">No searchable text chunks extracted for this item.</div>
                ) : (
                  <div className="space-y-2.5">
                    {item.chunks.map((ch) => (
                      <div key={ch.id} className="rounded-lg border border-stone-100 bg-stone-50/70 p-2.5">
                        <div className="mb-1 flex items-center gap-2 text-[11px] font-medium text-teal-800">
                          {ch.start_time_sec != null && <Clock className="h-3 w-3" />}
                          <span>{ch.locator}</span>
                        </div>
                        <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-stone-700">
                          {ch.text}
                        </pre>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
