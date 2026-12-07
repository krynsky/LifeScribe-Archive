import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  AudioLines,
  CheckCircle2,
  Download,
  FileScan,
  FolderOpen,
  FolderOutput,
  Save,
  Server,
} from 'lucide-react';
import { api, type EnrichmentConfig } from '../api/client';
import { LocalBrowserModal } from './LocalBrowserModal';

export function SettingsEnrichmentExportPanel({ domains }: { domains: string[] }) {
  const qc = useQueryClient();
  const { data: enrich } = useQuery({
    queryKey: ['enrichment-status'],
    queryFn: api.getEnrichmentStatus,
    refetchInterval: (q) => (q.state.data?.active_job_id ? 2000 : 10000),
  });

  // Transcription & OCR config state
  const [whisperProvider, setWhisperProvider] = useState<EnrichmentConfig['whisper_provider']>('none');
  const [whisperModel, setWhisperModel] = useState('base');
  const [whisperDevice, setWhisperDevice] = useState<EnrichmentConfig['whisper_device']>('auto');
  const [whisperBaseUrl, setWhisperBaseUrl] = useState('http://127.0.0.1:8000/v1');
  const [whisperLang, setWhisperLang] = useState('');
  const [allowLan, setAllowLan] = useState(true);
  const [allowCloud, setAllowCloud] = useState(false);
  const [ocrLang, setOcrLang] = useState('eng');
  const [ocrMaxPages, setOcrMaxPages] = useState(50);
  const [enrichNotice, setEnrichNotice] = useState<string | null>(null);

  // Obsidian / JSON export state
  const [exportDir, setExportDir] = useState('');
  const [exportBrowseOpen, setExportBrowseOpen] = useState(false);
  const [exportDomain, setExportDomain] = useState('');
  const [exportYearFrom, setExportYearFrom] = useState('');
  const [exportYearTo, setExportYearTo] = useState('');
  const [includeChunks, setIncludeChunks] = useState(true);
  const [includeRestricted, setIncludeRestricted] = useState(false);
  const [exportNotice, setExportNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!enrich?.config) return;
    setWhisperProvider(enrich.config.whisper_provider);
    setWhisperModel(enrich.config.whisper_model);
    setWhisperDevice(enrich.config.whisper_device);
    setWhisperBaseUrl(enrich.config.whisper_base_url);
    setWhisperLang(enrich.config.whisper_language || '');
    setAllowLan(enrich.config.allow_lan);
    setAllowCloud(enrich.config.allow_cloud);
    setOcrLang(enrich.config.ocr_language || 'eng');
    setOcrMaxPages(enrich.config.ocr_max_pages || 50);
  }, [enrich?.config]);

  const saveConfigMutation = useMutation({
    mutationFn: () =>
      api.saveEnrichmentConfig({
        whisper_provider: whisperProvider,
        whisper_model: whisperModel.trim() || 'base',
        whisper_device: whisperDevice,
        whisper_base_url: whisperBaseUrl.trim() || 'http://127.0.0.1:8000/v1',
        whisper_language: whisperLang.trim(),
        allow_lan: allowLan,
        allow_cloud: allowCloud,
        ocr_language: ocrLang.trim() || 'eng',
        ocr_max_pages: ocrMaxPages,
      }),
    onSuccess: () => {
      setEnrichNotice('Enrichment settings saved.');
      qc.invalidateQueries({ queryKey: ['enrichment-status'] });
    },
  });

  const transcribeMutation = useMutation({
    mutationFn: () => api.runTranscription({ limit: 25 }),
    onSuccess: (job) => {
      setEnrichNotice(`Queued media transcription job (${job.id.slice(0, 8)}…).`);
      qc.invalidateQueries({ queryKey: ['enrichment-status'] });
      qc.invalidateQueries({ queryKey: ['jobs'] });
    },
  });

  const ocrMutation = useMutation({
    mutationFn: (target: 'pdfs' | 'images') => api.runOcr({ limit: 25, target }),
    onSuccess: (job, target) => {
      setEnrichNotice(`Queued local ${target === 'images' ? 'image' : 'PDF'} OCR job (${job.id.slice(0, 8)}…).`);
      qc.invalidateQueries({ queryKey: ['enrichment-status'] });
      qc.invalidateQueries({ queryKey: ['jobs'] });
    },
  });

  const obsidianMutation = useMutation({
    mutationFn: () =>
      api.exportObsidian({
        target_dir: exportDir.trim(),
        domain: exportDomain || null,
        year_from: exportYearFrom ? Number(exportYearFrom) : null,
        year_to: exportYearTo ? Number(exportYearTo) : null,
        include_chunks: includeChunks,
        include_restricted: includeRestricted,
      }),
    onSuccess: (res) => {
      setExportNotice(
        `Exported ${res.files_written.toLocaleString()} Markdown note(s) across ${res.domains_count} domain(s) to ${res.target_dir} (Index: ${res.index_file}).`,
      );
    },
  });

  const jsonUrl = api.portableJsonExportUrl({
    domain: exportDomain || undefined,
    year_from: exportYearFrom ? Number(exportYearFrom) : undefined,
    year_to: exportYearTo ? Number(exportYearTo) : undefined,
    include_chunks: includeChunks,
    include_restricted: includeRestricted,
  });

  return (
    <div className="space-y-6">
      {/* 1. Local Whisper Transcription & Scanned PDF OCR */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <AudioLines className="h-4 w-4 text-teal-700" />
              Optional Audio/Video Transcription & Scanned PDF OCR
            </h2>
            <p className="mt-1 text-xs text-stone-500">
              Turn audio/video recordings and image-only PDFs into timestamped, searchable archive text locally — zero cloud required.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            <span className="rounded-full bg-stone-100 px-2.5 py-0.5 font-medium text-stone-700">
              Untranscribed Media: {enrich?.counts.untranscribed_media ?? 0}
            </span>
            <span className="rounded-full bg-amber-50 px-2.5 py-0.5 font-medium text-amber-800">
              PDFs Needing OCR: {enrich?.counts.pdfs_needing_ocr ?? 0}
            </span>
            <span className="rounded-full bg-sky-50 px-2.5 py-0.5 font-medium text-sky-800">
              Images Without OCR: {enrich?.counts.images_without_ocr ?? 0}
            </span>
          </div>
        </div>

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          {/* Whisper Column */}
          <div className="space-y-3 rounded-xl border border-stone-200 bg-stone-50/60 p-4 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-stone-800">Whisper Transcription</span>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                  enrich?.capabilities.faster_whisper_available
                    ? 'bg-emerald-50 text-emerald-800'
                    : 'bg-stone-200 text-stone-700'
                }`}
              >
                {enrich?.capabilities.faster_whisper_available ? 'faster-whisper installed' : 'optional extra'}
              </span>
            </div>

            <div className="grid gap-2.5 sm:grid-cols-2">
              <label className="block">
                <span className="font-medium text-stone-600">Provider</span>
                <select
                  value={whisperProvider}
                  onChange={(e) => setWhisperProvider(e.target.value as EnrichmentConfig['whisper_provider'])}
                  className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="none">Disabled</option>
                  <option value="faster_whisper">Local faster-whisper (on-device)</option>
                  <option value="openai_compatible">OpenAI-compatible Whisper (LAN / Speaches)</option>
                </select>
              </label>

              <label className="block">
                <span className="font-medium text-stone-600">Model</span>
                <input
                  type="text"
                  value={whisperModel}
                  onChange={(e) => setWhisperModel(e.target.value)}
                  placeholder="base / small / large-v3"
                  className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                />
              </label>

              {whisperProvider === 'faster_whisper' && (
                <label className="block">
                  <span className="font-medium text-stone-600">Device</span>
                  <select
                    value={whisperDevice}
                    onChange={(e) => setWhisperDevice(e.target.value as EnrichmentConfig['whisper_device'])}
                    className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <option value="auto">Auto (GPU if available)</option>
                    <option value="cpu">CPU (int8)</option>
                    <option value="cuda">CUDA GPU</option>
                  </select>
                </label>
              )}

              {whisperProvider === 'openai_compatible' && (
                <label className="block sm:col-span-2">
                  <span className="font-medium text-stone-600">Whisper Endpoint Base URL</span>
                  <input
                    type="text"
                    value={whisperBaseUrl}
                    onChange={(e) => setWhisperBaseUrl(e.target.value)}
                    placeholder="http://192.168.1.50:8000/v1"
                    className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                  />
                </label>
              )}

              <label className="block">
                <span className="font-medium text-stone-600">Language (optional)</span>
                <input
                  type="text"
                  value={whisperLang}
                  onChange={(e) => setWhisperLang(e.target.value)}
                  placeholder="auto (or e.g. en)"
                  className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs"
                />
              </label>
            </div>

            {whisperProvider === 'openai_compatible' && (
              <div className="flex flex-wrap gap-3 pt-1 text-[11px] text-stone-600">
                <label className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={allowLan} onChange={(e) => setAllowLan(e.target.checked)} />
                  Allow private LAN endpoints
                </label>
                <label className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={allowCloud} onChange={(e) => setAllowCloud(e.target.checked)} />
                  Allow HTTPS cloud endpoints
                </label>
              </div>
            )}

            <div className="text-[11px] text-stone-500">{enrich?.capabilities.transcription_status}</div>

            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                onClick={() => transcribeMutation.mutate()}
                disabled={transcribeMutation.isPending || whisperProvider === 'none'}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-45"
              >
                <AudioLines className="h-3.5 w-3.5" />
                Transcribe Pending ({enrich?.counts.untranscribed_media ?? 0})
              </button>
            </div>
          </div>

          {/* OCR Column */}
          <div className="space-y-3 rounded-xl border border-stone-200 bg-stone-50/60 p-4 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-stone-800">Local PDF &amp; Image OCR</span>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                  enrich?.capabilities.ocr_ready || enrich?.capabilities.image_ocr_ready
                    ? 'bg-emerald-50 text-emerald-800'
                    : 'bg-stone-200 text-stone-700'
                }`}
              >
                {enrich?.capabilities.ocr_ready
                  ? 'PDF + Image OCR ready'
                  : enrich?.capabilities.image_ocr_ready
                    ? 'Image OCR ready (Tesseract)'
                    : 'optional extra'}
              </span>
            </div>

            <div className="grid gap-2.5 sm:grid-cols-2">
              <label className="block">
                <span className="font-medium text-stone-600">Tesseract Language</span>
                <input
                  type="text"
                  value={ocrLang}
                  onChange={(e) => setOcrLang(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                />
              </label>

              <label className="block">
                <span className="font-medium text-stone-600">Max Pages / PDF</span>
                <input
                  type="number"
                  min={1}
                  max={500}
                  value={ocrMaxPages}
                  onChange={(e) => setOcrMaxPages(Number(e.target.value) || 50)}
                  className="mt-1 w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs"
                />
              </label>
            </div>

            <div className="text-[11px] text-stone-500">
              {enrich?.capabilities.ocr_status}. Standalone image OCR (JPG/PNG/WebP/TIFF screenshots &amp; receipts) works whenever Tesseract is on PATH.
            </div>

            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                onClick={() => ocrMutation.mutate('pdfs')}
                disabled={ocrMutation.isPending || !enrich?.capabilities.ocr_ready}
                className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-800 hover:bg-stone-100 disabled:opacity-45"
              >
                <FileScan className="h-3.5 w-3.5" />
                Run PDF OCR ({enrich?.counts.pdfs_needing_ocr ?? 0})
              </button>
              <button
                type="button"
                onClick={() => ocrMutation.mutate('images')}
                disabled={ocrMutation.isPending || !enrich?.capabilities.image_ocr_ready}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-medium text-sky-900 hover:bg-sky-100 disabled:opacity-45"
              >
                <FileScan className="h-3.5 w-3.5" />
                Run Image OCR ({enrich?.counts.images_without_ocr ?? 0})
              </button>
            </div>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => saveConfigMutation.mutate()}
            disabled={saveConfigMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-xl bg-stone-900 px-4 py-2 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            Save Enrichment Config
          </button>

          {enrichNotice && (
            <span className="inline-flex items-center gap-1 text-xs text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {enrichNotice}
            </span>
          )}
          {(saveConfigMutation.error || transcribeMutation.error || ocrMutation.error) && (
            <span className="inline-flex items-center gap-1 text-xs text-rose-700">
              <AlertTriangle className="h-3.5 w-3.5" />
              {((saveConfigMutation.error || transcribeMutation.error || ocrMutation.error) as Error).message}
            </span>
          )}
        </div>

        {enrich?.recent_jobs && enrich.recent_jobs.length > 0 && (
          <div className="mt-4 rounded-xl border border-stone-200 bg-stone-50 p-3 text-xs">
            <div className="mb-1.5 font-semibold text-stone-700">Recent Enrichment Jobs</div>
            <div className="space-y-1">
              {enrich.recent_jobs.slice(0, 5).map((j) => {
                const p = (j.payload || {}) as Record<string, unknown>;
                return (
                  <div key={j.id} className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="font-mono text-stone-700">
                      [{j.job_type}] {String(p.message || j.status)}
                    </span>
                    <span className="rounded bg-white px-2 py-0.5 font-medium text-stone-600 ring-1 ring-stone-200">
                      {j.status} ({Number(p.progress_done || 0)}/{Number(p.progress_total || 0)})
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </section>

      {/* 2. One-Way Obsidian Markdown & Portable JSON Export */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
          <FolderOutput className="h-4 w-4 text-teal-700" />
          One-Way Obsidian Markdown &amp; Portable JSON Export
        </h2>
        <p className="mt-1 text-xs text-stone-500">
          Generate clean Markdown notes with YAML frontmatter, wiki-links, and a Map of Content (<code className="font-mono">_LifeScribe_Index.md</code>) in a separate folder — never modifies your original vault files.
        </p>

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          <div className="sm:col-span-2 lg:col-span-4">
            <label className="font-medium text-stone-700">Target Export Folder (separate from indexed sources)</label>
            <div className="mt-1 flex gap-2">
              <input
                type="text"
                value={exportDir}
                onChange={(e) => setExportDir(e.target.value)}
                placeholder="e.g. D:\My Data\Obsidian LifeScribe Export"
                className="flex-1 rounded-xl border border-stone-300 bg-stone-50/40 px-3 py-2 font-mono text-xs"
              />
              <button
                type="button"
                onClick={() => setExportBrowseOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-2 text-xs font-medium text-stone-700 hover:bg-stone-50"
              >
                <FolderOpen className="h-3.5 w-3.5" />
                Browse…
              </button>
            </div>
          </div>

          <label className="block">
            <span className="font-medium text-stone-700">Filter by Life Domain</span>
            <select
              value={exportDomain}
              onChange={(e) => setExportDomain(e.target.value)}
              className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-xs"
            >
              <option value="">All Domains</option>
              {domains.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </label>

          <label className="block">
            <span className="font-medium text-stone-700">Year From</span>
            <input
              type="number"
              min={1900}
              max={2100}
              value={exportYearFrom}
              onChange={(e) => setExportYearFrom(e.target.value)}
              placeholder="e.g. 2015"
              className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 font-mono text-xs"
            />
          </label>

          <label className="block">
            <span className="font-medium text-stone-700">Year To</span>
            <input
              type="number"
              min={1900}
              max={2100}
              value={exportYearTo}
              onChange={(e) => setExportYearTo(e.target.value)}
              placeholder="e.g. 2026"
              className="mt-1 w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 font-mono text-xs"
            />
          </label>

          <div className="flex flex-col justify-center gap-2 pt-3 text-xs text-stone-700">
            <label className="inline-flex items-center gap-2">
              <input type="checkbox" checked={includeChunks} onChange={(e) => setIncludeChunks(e.target.checked)} />
              Include extracted text & transcripts
            </label>
            <label className="inline-flex items-center gap-2 text-amber-800">
              <input
                type="checkbox"
                checked={includeRestricted}
                onChange={(e) => setIncludeRestricted(e.target.checked)}
              />
              Include restricted privacy items
            </label>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={!exportDir.trim() || obsidianMutation.isPending}
            onClick={() => {
              setExportNotice(null);
              obsidianMutation.mutate();
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-teal-700 px-4 py-2 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-45"
          >
            <FolderOutput className="h-3.5 w-3.5" />
            {obsidianMutation.isPending ? 'Exporting…' : 'Export to Obsidian Markdown'}
          </button>

          <a
            href={jsonUrl}
            className="inline-flex items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-medium text-stone-700 hover:bg-stone-50"
          >
            <Download className="h-3.5 w-3.5" />
            Download Portable Archive JSON
          </a>
        </div>

        {exportNotice && (
          <div className="mt-3 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
            <span className="break-all">{exportNotice}</span>
          </div>
        )}
        {obsidianMutation.error && (
          <div className="mt-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{(obsidianMutation.error as Error).message}</span>
          </div>
        )}
      </section>

      {/* 3. Headless Ubuntu / Docker Home Server Card */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-stone-900">
          <Server className="h-4 w-4 text-teal-700" />
          Headless Home Server (Docker + LAN Auth)
        </h2>
        <div className="mt-2 rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-xs text-stone-600">
          <p>
            Deploy on an Ubuntu or NAS home server with <code className="font-mono">Dockerfile</code> &amp;{' '}
            <code className="font-mono">docker-compose.yml</code>. Set{' '}
            <code className="font-mono">LIFESCRIBE_LAN_TOKEN</code> (≥12 chars) to enable token + HttpOnly cookie auth on private LAN access.
          </p>
          <pre className="mt-2 overflow-x-auto rounded-lg bg-stone-900 p-2.5 font-mono text-[11px] text-stone-100">
            {`LIFESCRIBE_LAN_TOKEN="your-long-secret-token" docker compose up -d`}
          </pre>
        </div>
      </section>

      <LocalBrowserModal
        open={exportBrowseOpen}
        initialPath={exportDir}
        foldersOnly
        title="Choose One-Way Obsidian Export Folder"
        onSelect={(picked) => setExportDir(picked)}
        onClose={() => setExportBrowseOpen(false)}
      />
    </div>
  );
}
