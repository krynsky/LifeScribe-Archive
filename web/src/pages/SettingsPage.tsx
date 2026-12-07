import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRightLeft,
  BookmarkCheck,
  Bot,
  Check,
  CheckCircle2,
  FolderOpen,
  FolderOutput,
  FolderSync,
  GitMerge,
  HardDrive,
  Layers,
  Pencil,
  Plus,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  Tags,
  Trash2,
  X,
} from 'lucide-react';
import { api, formatBytes } from '../api/client';
import { LocalBrowserModal } from '../components/LocalBrowserModal';
import { SettingsAIPanel } from '../components/SettingsAIPanel';
import { SettingsEnrichmentExportPanel } from '../components/SettingsEnrichmentExportPanel';

type SettingsTab = 'storage' | 'domains' | 'tags' | 'ai' | 'enrichment';
type TagScope = 'archive' | 'curated';

const TAG_TYPES = ['keyword', 'category', 'person', 'place', 'topic'];

export function SettingsPage() {
  const qc = useQueryClient();
  const [activeTab, setActiveTab] = useState<SettingsTab>('storage');

  const { data: settingsData } = useQuery({ queryKey: ['settings'], queryFn: api.getSettings });
  const { data: storageData } = useQuery({ queryKey: ['storage'], queryFn: api.getStorage });

  // Storage & preferences state
  const [switchDir, setSwitchDir] = useState('');
  const [migrateDir, setMigrateDir] = useState('');
  const [browseTarget, setBrowseTarget] = useState<'switch' | 'migrate' | null>(null);
  const [storageMsg, setStorageMsg] = useState<string | null>(null);
  const [genThumbs, setGenThumbs] = useState(true);
  const [useExiftool, setUseExiftool] = useState(true);
  const [defaultPrivacy, setDefaultPrivacy] = useState('private');
  const [scanHidden, setScanHidden] = useState(false);
  const [autoWatchEnabled, setAutoWatchEnabled] = useState(true);
  const [autoScanOnStartup, setAutoScanOnStartup] = useState(true);
  const [watchDebounceSeconds, setWatchDebounceSeconds] = useState(2.5);
  const [defaultDeletePolicy, setDefaultDeletePolicy] = useState<'auto_delete' | 'keep_missing'>('auto_delete');
  const [massDeleteGuard, setMassDeleteGuard] = useState(50);
  const [prefsSaved, setPrefsSaved] = useState(false);

  // Life Domains editor state
  const [newDomain, setNewDomain] = useState('');
  const [editingDomain, setEditingDomain] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [domainNotice, setDomainNotice] = useState<string | null>(null);

  // Tags & Vocabulary table state
  const [tagScope, setTagScope] = useState<TagScope>('archive');
  const [tagSearchInput, setTagSearchInput] = useState('');
  const [tagSearch, setTagSearch] = useState('');
  const [tagTypeFilter, setTagTypeFilter] = useState('');
  const [tagSort, setTagSort] = useState<'count_desc' | 'alpha_asc'>('count_desc');
  const [tagOffset, setTagOffset] = useState(0);
  const tagLimit = 25;

  const [newTagType, setNewTagType] = useState('keyword');
  const [newTagValue, setNewTagValue] = useState('');
  const [selectedTags, setSelectedTags] = useState<{ key: string; tag_type: string; value: string }[]>([]);
  const [mergeTargetValue, setMergeTargetValue] = useState('');
  const [mergeTargetType, setMergeTargetType] = useState('keyword');
  const [editingTagKey, setEditingTagKey] = useState<string | null>(null);
  const [renameTagValue, setRenameTagValue] = useState('');
  const [renameTagType, setRenameTagType] = useState('keyword');
  const [tagNotice, setTagNotice] = useState<string | null>(null);

  const { data: tagsPage, isFetching: tagsLoading } = useQuery({
    queryKey: ['settings-tags-page', { q: tagSearch, tag_type: tagTypeFilter, sort: tagSort, offset: tagOffset, limit: tagLimit }],
    queryFn: () =>
      api.getTags({
        q: tagSearch || undefined,
        tag_type: tagTypeFilter || undefined,
        sort: tagSort,
        offset: tagOffset,
        limit: tagLimit,
      }),
  });

  useEffect(() => {
    if (!settingsData) return;
    setGenThumbs(settingsData.settings.generate_thumbnails);
    setUseExiftool(settingsData.settings.use_exiftool);
    setDefaultPrivacy(settingsData.settings.default_privacy_label);
    setScanHidden(settingsData.settings.scan_hidden_files);
    setAutoWatchEnabled(settingsData.settings.auto_watch_enabled ?? true);
    setAutoScanOnStartup(settingsData.settings.auto_scan_on_startup ?? true);
    setWatchDebounceSeconds(settingsData.settings.watch_debounce_seconds ?? 2.5);
    setDefaultDeletePolicy(settingsData.settings.default_delete_policy ?? 'auto_delete');
    setMassDeleteGuard(settingsData.settings.mass_delete_guard_threshold ?? 50);
  }, [settingsData]);

  const domains = settingsData?.domains || [];
  const managedTags = tagsPage?.managed_tags || settingsData?.tags?.managed_tags || [];
  const usedTags = tagsPage?.used_tags || [];
  const usedTotal = tagsPage?.used_total ?? settingsData?.tags?.used_total ?? 0;
  const typeCounts = tagsPage?.type_counts || {};
  const managedKeySet = new Set(managedTags.map((t) => `${t.tag_type}::${t.value.toLowerCase()}`));

  const filteredCuratedTags = managedTags.filter((t) => {
    if (tagTypeFilter && t.tag_type !== tagTypeFilter) return false;
    if (tagSearch && !t.value.toLowerCase().includes(tagSearch.toLowerCase())) return false;
    return true;
  });

  const saveSettingsMutation = useMutation({
    mutationFn: () =>
      api.updateSettings({
        generate_thumbnails: genThumbs,
        use_exiftool: useExiftool,
        default_privacy_label: defaultPrivacy,
        scan_hidden_files: scanHidden,
        auto_watch_enabled: autoWatchEnabled,
        auto_scan_on_startup: autoScanOnStartup,
        watch_debounce_seconds: watchDebounceSeconds,
        default_delete_policy: defaultDeletePolicy,
        mass_delete_guard_threshold: massDeleteGuard,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['settings'] });
      qc.invalidateQueries({ queryKey: ['watcher-status'] });
      setPrefsSaved(true);
      setTimeout(() => setPrefsSaved(false), 2500);
    },
  });

  const replaceDomainsMutation = useMutation({
    mutationFn: (nextDomains: string[]) => api.replaceDomains(nextDomains),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['settings'] });
      qc.invalidateQueries({ queryKey: ['system-status'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      setNewDomain('');
      setDomainNotice('Life Domains updated.');
      setTimeout(() => setDomainNotice(null), 3000);
    },
  });

  const renameDomainMutation = useMutation({
    mutationFn: ({ oldName, newName }: { oldName: string; newName: string }) => api.renameDomain(oldName, newName),
    onSuccess: (res, vars) => {
      qc.invalidateQueries();
      setEditingDomain(null);
      setRenameValue('');
      setDomainNotice(
        `Renamed "${vars.oldName}" → "${vars.newName}" (updated ${res.items_updated} items, ${res.sources_updated} sources, ${res.rules_updated} rules).`,
      );
      setTimeout(() => setDomainNotice(null), 5000);
    },
  });

  const resetDomainsMutation = useMutation({
    mutationFn: () => api.resetDomains(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['settings'] });
      qc.invalidateQueries({ queryKey: ['system-status'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      setDomainNotice('Reset Life Domains to defaults.');
      setTimeout(() => setDomainNotice(null), 3000);
    },
  });

  const saveTagsMutation = useMutation({
    mutationFn: (nextTags: { tag_type: string; value: string }[]) => api.replaceManagedTags(nextTags),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['settings'] });
      qc.invalidateQueries({ queryKey: ['settings-tags-page'] });
      qc.invalidateQueries({ queryKey: ['settings-tags'] });
      qc.invalidateQueries({ queryKey: ['system-status'] });
      setNewTagValue('');
      setTagNotice('Curated tag vocabulary updated.');
      setTimeout(() => setTagNotice(null), 3000);
    },
  });

  const renameTagMutation = useMutation({
    mutationFn: (payload: { old_value: string; new_value: string; tag_type: string; new_tag_type: string }) =>
      api.renameTag(payload),
    onSuccess: (res, vars) => {
      qc.invalidateQueries();
      setEditingTagKey(null);
      setSelectedTags([]);
      setTagNotice(
        `Updated "${vars.old_value}" → "${vars.new_value}" (${res.items_updated} items, ${res.sources_updated} sources, ${res.rules_updated} rules).`,
      );
      setTimeout(() => setTagNotice(null), 5000);
    },
  });

  const deleteTagMutation = useMutation({
    mutationFn: (payload: { value: string; tag_type: string; remove_from_items: boolean }) => api.deleteTag(payload),
    onSuccess: (res, vars) => {
      qc.invalidateQueries();
      setSelectedTags([]);
      setTagNotice(
        vars.remove_from_items
          ? `Removed "${vars.value}" from vocabulary and ${res.items_updated} item(s).`
          : `Removed "${vars.value}" from curated vocabulary.`,
      );
      setTimeout(() => setTagNotice(null), 4000);
    },
  });

  const bulkMergeMutation = useMutation({
    mutationFn: () =>
      api.bulkMergeTags({
        source_tags: selectedTags.map(({ tag_type, value }) => ({ tag_type, value })),
        target_value: mergeTargetValue.trim(),
        target_tag_type: mergeTargetType,
      }),
    onSuccess: (res) => {
      qc.invalidateQueries();
      setSelectedTags([]);
      setMergeTargetValue('');
      setTagNotice(`Merged ${res.merged_count} tag(s) into "${res.target_value}" (${res.items_updated} item updates).`);
      setTimeout(() => setTagNotice(null), 5000);
    },
  });

  const bulkDeleteMutation = useMutation({
    mutationFn: (removeFromItems: boolean) =>
      api.bulkDeleteTags({
        tags: selectedTags.map(({ tag_type, value }) => ({ tag_type, value })),
        remove_from_items: removeFromItems,
      }),
    onSuccess: (res, removeFromItems) => {
      qc.invalidateQueries();
      setSelectedTags([]);
      setTagNotice(
        removeFromItems
          ? `Deleted ${res.deleted_count} tag(s) from vocabulary and ${res.items_updated} item(s).`
          : `Removed ${res.deleted_count} tag(s) from curated vocabulary.`,
      );
      setTimeout(() => setTagNotice(null), 5000);
    },
  });

  const switchMutation = useMutation({
    mutationFn: (target: string) => api.switchStorage(target),
    onSuccess: (res) => {
      setStorageMsg(`Switched active storage to ${res.storage.data_dir}. Services reloaded cleanly.`);
      setSwitchDir('');
      qc.invalidateQueries();
    },
  });

  const migrateMutation = useMutation({
    mutationFn: (target: string) => api.migrateStorage(target),
    onSuccess: (res) => {
      setStorageMsg(
        `Migrated ${res.migration.files_verified} verified file(s) (${formatBytes(res.migration.total_bytes)}) to ${res.migration.target_dir}. ` +
          `WAL checkpointed & SHA-256 verified (${res.migration.db_sha256?.slice(0, 12) || 'ok'}…). Previous copy left intact.`,
      );
      setMigrateDir('');
      qc.invalidateQueries();
    },
  });

  const storage = storageData?.storage || settingsData?.storage;
  const caps = settingsData?.capabilities;

  const handleAddDomain = () => {
    const cleaned = newDomain.trim();
    if (!cleaned) return;
    if (domains.some((d) => d.toLowerCase() === cleaned.toLowerCase())) {
      setDomainNotice(`"${cleaned}" already exists.`);
      return;
    }
    const withoutUnclassified = domains.filter((d) => d.toLowerCase() !== 'unclassified');
    replaceDomainsMutation.mutate([...withoutUnclassified, cleaned, 'Unclassified']);
  };

  const handleAddTag = () => {
    const val = newTagValue.trim();
    if (!val) return;
    if (managedKeySet.has(`${newTagType}::${val.toLowerCase()}`)) {
      setTagNotice(`"${val}" (${newTagType}) is already in your curated vocabulary.`);
      return;
    }
    saveTagsMutation.mutate([...managedTags, { tag_type: newTagType, value: val }]);
  };

  const togglePinTag = (tagType: string, value: string) => {
    const key = `${tagType}::${value.toLowerCase()}`;
    if (managedKeySet.has(key)) {
      saveTagsMutation.mutate(managedTags.filter((t) => `${t.tag_type}::${t.value.toLowerCase()}` !== key));
    } else {
      saveTagsMutation.mutate([...managedTags, { tag_type: tagType, value }]);
    }
  };

  const toggleSelectTag = (entry: { key: string; tag_type: string; value: string }) => {
    setSelectedTags((prev) =>
      prev.some((x) => x.key === entry.key) ? prev.filter((x) => x.key !== entry.key) : [...prev, entry],
    );
  };

  const visibleRows =
    tagScope === 'curated'
      ? filteredCuratedTags.map((t) => ({
          key: `${t.tag_type}::${t.value.toLowerCase()}`,
          tag_type: t.tag_type,
          value: t.value,
          item_count: null as number | null,
          sources: ['curated'],
          isCurated: true,
        }))
      : usedTags.map((t) => ({
          key: `${t.tag_type}::${t.normalized_value}`,
          tag_type: t.tag_type,
          value: t.value,
          item_count: t.item_count,
          sources: t.sources,
          isCurated: managedKeySet.has(`${t.tag_type}::${t.normalized_value}`),
        }));

  return (
    <div className="space-y-5">
      {/* Header + Clean Section Tabs */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-stone-900">Settings & Configuration</h1>
          <p className="mt-1 text-sm text-stone-600">
            Manage storage location, extraction preferences, Life Domains, and tag vocabulary.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-stone-200 bg-white p-1 text-xs font-medium shadow-2xs">
          <button
            type="button"
            onClick={() => setActiveTab('storage')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-colors ${
              activeTab === 'storage' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            <HardDrive className="h-3.5 w-3.5" />
            Storage & Preferences
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('domains')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-colors ${
              activeTab === 'domains' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            Life Domains ({domains.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('tags')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-colors ${
              activeTab === 'tags' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            <Tags className="h-3.5 w-3.5" />
            Tags ({usedTotal > 0 ? usedTotal.toLocaleString() : managedTags.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('ai')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-colors ${
              activeTab === 'ai' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            <Bot className="h-3.5 w-3.5" />
            AI, Embeddings & MCP
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('enrichment')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-colors ${
              activeTab === 'enrichment' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'
            }`}
          >
            <FolderOutput className="h-3.5 w-3.5" />
            Enrichment & Export
          </button>
        </div>
      </div>

      {/* TAB 4: AI, EMBEDDINGS & MCP */}
      {activeTab === 'ai' && <SettingsAIPanel />}

      {/* TAB 5: ENRICHMENT (WHISPER / OCR) & EXPORT */}
      {activeTab === 'enrichment' && <SettingsEnrichmentExportPanel domains={domains} />}

      {/* TAB 1: STORAGE & PREFERENCES */}
      {activeTab === 'storage' && (
        <div className="space-y-6">
          <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
            <div className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <HardDrive className="h-4 w-4 text-teal-700" />
              Active Application Data Directory
            </div>

            {storage && (
              <div className="mt-4 space-y-4">
                <div className="rounded-xl border border-stone-200 bg-stone-50 p-3.5 text-xs">
                  <div className="font-mono text-sm font-semibold text-stone-900">{storage.data_dir}</div>
                  <div className="mt-2 grid gap-2 text-stone-600 sm:grid-cols-3">
                    <div>Resolution Source: <strong className="text-stone-900">{storage.resolution_source}</strong></div>
                    <div>SQLite DB Size: <strong className="text-stone-900">{formatBytes(storage.db_size_bytes)}</strong></div>
                    <div>Schema Migrations: <strong className="text-stone-900">{(storageData?.migrations || []).join(', ') || '—'}</strong></div>
                  </div>
                  <div className="mt-1.5 text-[11px] text-stone-500">
                    Bootstrap Pointer: <span className="font-mono">{storage.bootstrap_path}</span>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {Object.entries(storage.subdirs).map(([name, info]) => (
                    <div key={name} className="rounded-xl border border-stone-200 bg-white p-3 text-xs">
                      <div className="font-mono font-medium text-stone-800">{name}/</div>
                      <div className="mt-1 text-stone-500">
                        {info.file_count} files · {formatBytes(info.total_bytes)}
                      </div>
                    </div>
                  ))}
                </div>

                {storage.env_override && (
                  <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                    <span>
                      Currently overridden by environment variable <code className="font-mono">{storage.env_var_name}</code>.
                      Unset it and restart to switch or migrate via Settings.
                    </span>
                  </div>
                )}

                {storageMsg && (
                  <div className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                    <span>{storageMsg}</span>
                  </div>
                )}

                {(switchMutation.isError || migrateMutation.isError) && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
                    {((switchMutation.error || migrateMutation.error) as Error).message}
                  </div>
                )}

                <div className="grid gap-4 md:grid-cols-2">
                  <div className="rounded-xl border border-stone-200 p-4 text-xs">
                    <div className="flex items-center gap-1.5 font-semibold text-stone-900">
                      <FolderSync className="h-4 w-4 text-teal-700" />
                      Mode 1: Switch to Existing Directory
                    </div>
                    <p className="mt-1 text-stone-600">
                      Validates target contains a compatible <code className="font-mono">archive.sqlite3</code> (or initializes a fresh empty one), updates <code className="font-mono">bootstrap.json</code>, and reloads services.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (switchDir.trim()) switchMutation.mutate(switchDir.trim());
                      }}
                      className="mt-3 flex flex-wrap gap-2"
                    >
                      <input
                        type="text"
                        value={switchDir}
                        onChange={(e) => setSwitchDir(e.target.value)}
                        disabled={storage.env_override}
                        placeholder={storage.suggested_default}
                        className="min-w-[160px] flex-1 rounded-lg border border-stone-300 px-2.5 py-1.5 font-mono text-xs disabled:bg-stone-100"
                      />
                      <button
                        type="button"
                        disabled={storage.env_override}
                        onClick={() => setBrowseTarget('switch')}
                        className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-40"
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        Browse…
                      </button>
                      <button
                        type="submit"
                        disabled={storage.env_override || !switchDir.trim() || switchMutation.isPending}
                        className="rounded-lg border border-teal-700 bg-white px-3 py-1.5 font-medium text-teal-800 hover:bg-teal-50 disabled:opacity-40"
                      >
                        {switchMutation.isPending ? 'Switching...' : 'Switch'}
                      </button>
                    </form>
                  </div>

                  <div className="rounded-xl border border-teal-200 bg-teal-50/30 p-4 text-xs">
                    <div className="flex items-center gap-1.5 font-semibold text-teal-950">
                      <ArrowRightLeft className="h-4 w-4 text-teal-700" />
                      Mode 2: Migrate Current Data
                    </div>
                    <p className="mt-1 text-stone-600">
                      Pauses background workers, executes <code className="font-mono">PRAGMA wal_checkpoint(TRUNCATE)</code>, copies DB & subdirectories, verifies SHA-256 checksums, and keeps old copy intact.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (migrateDir.trim()) migrateMutation.mutate(migrateDir.trim());
                      }}
                      className="mt-3 flex flex-wrap gap-2"
                    >
                      <input
                        type="text"
                        value={migrateDir}
                        onChange={(e) => setMigrateDir(e.target.value)}
                        disabled={storage.env_override}
                        placeholder="D:\My Data\App Data\LifeScribe Archive"
                        className="min-w-[160px] flex-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono text-xs disabled:bg-stone-100"
                      />
                      <button
                        type="button"
                        disabled={storage.env_override}
                        onClick={() => setBrowseTarget('migrate')}
                        className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-40"
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        Browse…
                      </button>
                      <button
                        type="submit"
                        disabled={storage.env_override || !migrateDir.trim() || migrateMutation.isPending}
                        className="rounded-lg bg-teal-700 px-3 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
                      >
                        {migrateMutation.isPending ? 'Migrating...' : 'Migrate Data'}
                      </button>
                    </form>
                  </div>
                </div>
              </div>
            )}
          </section>

          <div className="grid gap-6 md:grid-cols-2">
            <section className="rounded-2xl border border-stone-200 bg-white p-5 text-xs shadow-xs">
              <div className="mb-3 text-sm font-semibold text-stone-900">Indexing & Extraction Preferences</div>
              <div className="space-y-3">
                <label className="flex items-center justify-between gap-3">
                  <span>Generate lightweight JPEG thumbnails (max 600px) for photos</span>
                  <input type="checkbox" checked={genThumbs} onChange={(e) => setGenThumbs(e.target.checked)} />
                </label>
                <label className="flex items-center justify-between gap-3">
                  <span>Use external ExifTool when installed on PATH</span>
                  <input type="checkbox" checked={useExiftool} onChange={(e) => setUseExiftool(e.target.checked)} />
                </label>
                <label className="flex items-center justify-between gap-3">
                  <span>Include hidden dot-files during folder scans</span>
                  <input type="checkbox" checked={scanHidden} onChange={(e) => setScanHidden(e.target.checked)} />
                </label>
                <div className="flex items-center justify-between gap-3">
                  <span>Default privacy label for new items</span>
                  <select
                    value={defaultPrivacy}
                    onChange={(e) => setDefaultPrivacy(e.target.value)}
                    className="rounded-lg border border-stone-300 px-2.5 py-1"
                  >
                    <option value="private">private</option>
                    <option value="shareable">shareable</option>
                    <option value="publishable">publishable</option>
                    <option value="restricted">restricted</option>
                  </select>
                </div>

                <div className="border-t border-stone-200 pt-3">
                  <div className="mb-2 font-semibold text-stone-800">Live File Monitoring &amp; Sync</div>
                  <div className="space-y-2.5">
                    <label className="flex items-center justify-between gap-3">
                      <span>Auto-watch enabled sources for file edits, moves &amp; deletes</span>
                      <input
                        type="checkbox"
                        checked={autoWatchEnabled}
                        onChange={(e) => setAutoWatchEnabled(e.target.checked)}
                      />
                    </label>
                    <label className="flex items-center justify-between gap-3">
                      <span>Run incremental catch-up scan on app startup</span>
                      <input
                        type="checkbox"
                        checked={autoScanOnStartup}
                        onChange={(e) => setAutoScanOnStartup(e.target.checked)}
                      />
                    </label>
                    <div className="flex items-center justify-between gap-3">
                      <span>Default behavior for new sources when disk files are deleted</span>
                      <select
                        value={defaultDeletePolicy}
                        onChange={(e) => setDefaultDeletePolicy(e.target.value as 'auto_delete' | 'keep_missing')}
                        className="rounded-lg border border-stone-300 px-2.5 py-1"
                      >
                        <option value="auto_delete">Auto-delete imported data</option>
                        <option value="keep_missing">Keep as Missing</option>
                      </select>
                    </div>
                    <div className="flex items-center justify-between gap-3">
                      <span>Atomic-save debounce window (seconds)</span>
                      <input
                        type="number"
                        min={0.2}
                        max={30}
                        step={0.5}
                        value={watchDebounceSeconds}
                        onChange={(e) => setWatchDebounceSeconds(Number(e.target.value) || 2.5)}
                        className="w-20 rounded-lg border border-stone-300 px-2 py-1 text-right font-mono"
                      />
                    </div>
                    <div className="flex items-center justify-between gap-3">
                      <span>Mass-deletion safety guard threshold (files)</span>
                      <input
                        type="number"
                        min={0}
                        max={10000}
                        step={10}
                        value={massDeleteGuard}
                        onChange={(e) => setMassDeleteGuard(Math.max(0, Number(e.target.value) || 0))}
                        className="w-20 rounded-lg border border-stone-300 px-2 py-1 text-right font-mono"
                      />
                    </div>
                  </div>
                </div>
              </div>
              <div className="mt-4 flex items-center justify-between">
                {prefsSaved ? <span className="text-emerald-700">Preferences saved.</span> : <span />}
                <button
                  type="button"
                  onClick={() => saveSettingsMutation.mutate()}
                  disabled={saveSettingsMutation.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3.5 py-1.5 font-medium text-white hover:bg-teal-800"
                >
                  <Save className="h-3.5 w-3.5" /> Save Preferences
                </button>
              </div>
            </section>

            <section className="rounded-2xl border border-stone-200 bg-white p-5 text-xs shadow-xs">
              <div className="mb-3 flex items-center gap-1.5 text-sm font-semibold text-stone-900">
                <ShieldCheck className="h-4 w-4 text-teal-700" />
                Local Extraction Capabilities
              </div>
              {caps && (
                <dl className="space-y-2.5">
                  <div>
                    <dt className="font-medium text-stone-700">Privacy Boundary</dt>
                    <dd className="text-stone-600">{caps.privacy}</dd>
                  </div>
                  <div>
                    <dt className="font-medium text-stone-700">ExifTool (MWG-RS / QuickTime)</dt>
                    <dd className="text-stone-600">{caps.exiftool_status}</dd>
                  </div>
                  <div>
                    <dt className="font-medium text-stone-700">OCR</dt>
                    <dd className="text-stone-600">{caps.ocr_status}</dd>
                  </div>
                  <div>
                    <dt className="font-medium text-stone-700">Offline Geocoding</dt>
                    <dd className="text-stone-600">{caps.geocoding}</dd>
                  </div>
                  <div>
                    <dt className="font-medium text-stone-700">Registered Extractors</dt>
                    <dd className="mt-1 flex flex-wrap gap-1">
                      {caps.extractors.map((ext) => (
                        <span key={ext} className="rounded bg-stone-100 px-2 py-0.5 font-mono text-[10px] text-stone-700">
                          {ext}
                        </span>
                      ))}
                    </dd>
                  </div>
                </dl>
              )}
            </section>
          </div>
        </div>
      )}

      {/* TAB 2: LIFE DOMAINS */}
      {activeTab === 'domains' && (
        <section className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-stone-900">
                <Layers className="h-4 w-4 text-teal-700" />
                Life Domains ({domains.length})
              </div>
              <p className="mt-0.5 text-xs text-stone-500">
                High-level life buckets shown across Sources, Explorer, Inspector, and Classification Rules. Renaming propagates to indexed items, source mappings, and saved rules.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                if (window.confirm('Reset Life Domains list back to the default taxonomy?')) {
                  resetDomainsMutation.mutate();
                }
              }}
              disabled={resetDomainsMutation.isPending}
              className="inline-flex items-center gap-1 rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Defaults
            </button>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleAddDomain();
            }}
            className="mt-4 flex flex-wrap gap-2"
          >
            <input
              type="text"
              value={newDomain}
              onChange={(e) => setNewDomain(e.target.value)}
              placeholder="Add a custom Life Domain (e.g. Family, Home, Hobbies, Legal)..."
              className="min-w-[240px] flex-1 rounded-xl border border-stone-300 bg-stone-50/50 px-3 py-1.5 text-xs focus:border-teal-600 focus:bg-white focus:outline-none"
            />
            <button
              type="submit"
              disabled={!newDomain.trim() || replaceDomainsMutation.isPending}
              className="inline-flex items-center gap-1 rounded-xl bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-40"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Domain
            </button>
          </form>

          {domainNotice && (
            <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              {domainNotice}
            </div>
          )}
          {(replaceDomainsMutation.isError || renameDomainMutation.isError) && (
            <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {((replaceDomainsMutation.error || renameDomainMutation.error) as Error).message}
            </div>
          )}

          <div className="mt-4 divide-y divide-stone-100 rounded-xl border border-stone-200">
            {domains.map((dom) => {
              const isFallback = dom.toLowerCase() === 'unclassified';
              const isEditing = editingDomain === dom;
              return (
                <div key={dom} className="flex items-center justify-between gap-3 px-3.5 py-2 text-xs hover:bg-stone-50/70">
                  {isEditing ? (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (renameValue.trim() && renameValue.trim() !== dom) {
                          renameDomainMutation.mutate({ oldName: dom, newName: renameValue.trim() });
                        } else {
                          setEditingDomain(null);
                        }
                      }}
                      className="flex flex-1 items-center gap-2"
                    >
                      <input
                        type="text"
                        value={renameValue}
                        onChange={(e) => setRenameValue(e.target.value)}
                        autoFocus
                        className="w-56 rounded-lg border border-teal-400 bg-white px-2 py-1 text-xs focus:outline-none"
                      />
                      <button
                        type="submit"
                        disabled={renameDomainMutation.isPending}
                        className="rounded-lg bg-teal-700 px-2.5 py-1 text-xs font-medium text-white"
                      >
                        Save
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingDomain(null)}
                        className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 text-xs text-stone-600"
                      >
                        Cancel
                      </button>
                    </form>
                  ) : (
                    <>
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-stone-900">{dom}</span>
                        {isFallback && (
                          <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] text-stone-500">
                            Built-in fallback
                          </span>
                        )}
                      </div>
                      {!isFallback && (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingDomain(dom);
                              setRenameValue(dom);
                            }}
                            className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-stone-500 hover:bg-stone-100 hover:text-stone-800"
                          >
                            <Pencil className="h-3 w-3" /> Rename
                          </button>
                          <button
                            type="button"
                            onClick={() => replaceDomainsMutation.mutate(domains.filter((d) => d !== dom))}
                            disabled={replaceDomainsMutation.isPending}
                            className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-stone-400 hover:bg-rose-50 hover:text-rose-700"
                          >
                            <Trash2 className="h-3 w-3" /> Remove
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* TAB 3: TAGS & VOCABULARY (COMPACT, SEARCHABLE, PAGINATED TABLE) */}
      {activeTab === 'tags' && (
        <section className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          {/* Top bar: scope toggle + add curated tag */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-100 pb-4">
            <div className="inline-flex rounded-xl border border-stone-200 bg-stone-50 p-0.5 text-xs font-medium">
              <button
                type="button"
                onClick={() => {
                  setTagScope('archive');
                  setSelectedTags([]);
                  setTagOffset(0);
                }}
                className={`rounded-lg px-3 py-1.5 ${
                  tagScope === 'archive' ? 'bg-white text-stone-900 shadow-2xs' : 'text-stone-600 hover:text-stone-900'
                }`}
              >
                All Archive Tags ({usedTotal.toLocaleString()})
              </button>
              <button
                type="button"
                onClick={() => {
                  setTagScope('curated');
                  setSelectedTags([]);
                  setTagOffset(0);
                }}
                className={`rounded-lg px-3 py-1.5 ${
                  tagScope === 'curated' ? 'bg-white text-stone-900 shadow-2xs' : 'text-stone-600 hover:text-stone-900'
                }`}
              >
                Curated Vocabulary ({managedTags.length})
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleAddTag();
              }}
              className="flex flex-wrap items-center gap-2 text-xs"
            >
              <select
                value={newTagType}
                onChange={(e) => setNewTagType(e.target.value)}
                className="rounded-lg border border-stone-300 bg-white px-2 py-1.5"
              >
                {TAG_TYPES.map((tt) => (
                  <option key={tt} value={tt}>{tt}</option>
                ))}
              </select>
              <input
                type="text"
                value={newTagValue}
                onChange={(e) => setNewTagValue(e.target.value)}
                placeholder="Add curated tag..."
                className="w-48 rounded-lg border border-stone-300 bg-stone-50/50 px-2.5 py-1.5 focus:border-teal-600 focus:bg-white focus:outline-none"
              />
              <button
                type="submit"
                disabled={!newTagValue.trim() || saveTagsMutation.isPending}
                className="inline-flex items-center gap-1 rounded-lg bg-teal-700 px-3 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" /> Add
              </button>
            </form>
          </div>

          {/* Filter, search, sort bar */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                setTagSearch(tagSearchInput.trim());
                setTagOffset(0);
              }}
              className="relative flex min-w-[220px] flex-1 items-center gap-1.5"
            >
              <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-stone-400" />
              <input
                type="text"
                value={tagSearchInput}
                onChange={(e) => {
                  setTagSearchInput(e.target.value);
                  setTagSearch(e.target.value.trim());
                  setTagOffset(0);
                }}
                placeholder="Filter tags (e.g. poetry, wordpress, mom)..."
                className="w-full rounded-lg border border-stone-300 bg-stone-50/50 py-1.5 pl-8 pr-7 focus:border-teal-600 focus:bg-white focus:outline-none"
              />
              {tagSearchInput && (
                <button
                  type="button"
                  onClick={() => {
                    setTagSearchInput('');
                    setTagSearch('');
                    setTagOffset(0);
                  }}
                  className="absolute right-2 text-stone-400 hover:text-stone-700"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </form>

            <select
              value={tagTypeFilter}
              onChange={(e) => {
                setTagTypeFilter(e.target.value);
                setTagOffset(0);
              }}
              className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
            >
              <option value="">All types</option>
              {TAG_TYPES.map((tt) => (
                <option key={tt} value={tt}>
                  {tt} {typeCounts[tt] ? `(${typeCounts[tt]})` : ''}
                </option>
              ))}
            </select>

            {tagScope === 'archive' && (
              <select
                value={tagSort}
                onChange={(e) => {
                  setTagSort(e.target.value as 'count_desc' | 'alpha_asc');
                  setTagOffset(0);
                }}
                className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              >
                <option value="count_desc">Sort: Most used</option>
                <option value="alpha_asc">Sort: A–Z</option>
              </select>
            )}
          </div>

          {/* Bulk Merge / Delete bar */}
          {selectedTags.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-teal-300 bg-teal-50 px-3.5 py-2 text-xs">
              <span className="font-semibold text-teal-950">{selectedTags.length} selected</span>
              <div className="flex flex-wrap items-center gap-1.5">
                <select
                  value={mergeTargetType}
                  onChange={(e) => setMergeTargetType(e.target.value)}
                  className="rounded-lg border border-teal-300 bg-white px-2 py-1"
                >
                  {TAG_TYPES.map((tt) => (
                    <option key={tt} value={tt}>{tt}</option>
                  ))}
                </select>
                <input
                  type="text"
                  value={mergeTargetValue}
                  onChange={(e) => setMergeTargetValue(e.target.value)}
                  placeholder="Merge selected into tag name..."
                  className="w-52 rounded-lg border border-teal-300 bg-white px-2.5 py-1"
                />
                <button
                  type="button"
                  disabled={!mergeTargetValue.trim() || bulkMergeMutation.isPending}
                  onClick={() => bulkMergeMutation.mutate()}
                  className="inline-flex items-center gap-1 rounded-lg bg-teal-700 px-2.5 py-1 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
                >
                  <GitMerge className="h-3.5 w-3.5" />
                  Merge
                </button>
              </div>
              <button
                type="button"
                disabled={bulkDeleteMutation.isPending}
                onClick={() => {
                  if (
                    window.confirm(
                      `Delete ${selectedTags.length} selected tag(s) from vocabulary and remove them from all tagged items?`,
                    )
                  ) {
                    bulkDeleteMutation.mutate(true);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-300 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Delete Selected
              </button>
              <button
                type="button"
                onClick={() => setSelectedTags([])}
                className="ml-auto text-stone-600 hover:text-stone-900"
              >
                Clear
              </button>
            </div>
          )}

          {tagNotice && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              {tagNotice}
            </div>
          )}
          {(saveTagsMutation.isError ||
            renameTagMutation.isError ||
            deleteTagMutation.isError ||
            bulkMergeMutation.isError ||
            bulkDeleteMutation.isError) && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {(
                (saveTagsMutation.error ||
                  renameTagMutation.error ||
                  deleteTagMutation.error ||
                  bulkMergeMutation.error ||
                  bulkDeleteMutation.error) as Error
              ).message}
            </div>
          )}

          {/* Compact Paginated Table */}
          <div className="overflow-x-auto rounded-xl border border-stone-200">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-stone-200 bg-stone-50 text-[11px] uppercase tracking-wider text-stone-500">
                <tr>
                  <th className="w-9 px-3 py-2">
                    <input
                      type="checkbox"
                      checked={visibleRows.length > 0 && visibleRows.every((r) => selectedTags.some((s) => s.key === r.key))}
                      onChange={() => {
                        const allSelected = visibleRows.every((r) => selectedTags.some((s) => s.key === r.key));
                        if (allSelected) {
                          setSelectedTags([]);
                        } else {
                          setSelectedTags(visibleRows.map(({ key, tag_type, value }) => ({ key, tag_type, value })));
                        }
                      }}
                    />
                  </th>
                  <th className="px-3 py-2">Tag</th>
                  <th className="w-28 px-3 py-2">Type</th>
                  <th className="w-24 px-3 py-2">Items</th>
                  <th className="px-3 py-2">Sources</th>
                  <th className="w-44 px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {visibleRows.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-stone-500">
                      {tagsLoading
                        ? 'Loading tags...'
                        : tagScope === 'curated'
                          ? 'No curated tags yet. Add one above or click the bookmark icon on any archive tag to pin it.'
                          : 'No matching tags found.'}
                    </td>
                  </tr>
                ) : (
                  visibleRows.map((row) => {
                    const isEditing = editingTagKey === row.key;
                    const checked = selectedTags.some((s) => s.key === row.key);
                    return (
                      <tr key={row.key} className={checked ? 'bg-teal-50/40' : 'hover:bg-stone-50/70'}>
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleSelectTag({ key: row.key, tag_type: row.tag_type, value: row.value })}
                          />
                        </td>
                        <td className="px-3 py-2 font-medium text-stone-900">
                          {isEditing ? (
                            <form
                              onSubmit={(e) => {
                                e.preventDefault();
                                if (renameTagValue.trim()) {
                                  renameTagMutation.mutate({
                                    old_value: row.value,
                                    new_value: renameTagValue.trim(),
                                    tag_type: row.tag_type,
                                    new_tag_type: renameTagType,
                                  });
                                } else {
                                  setEditingTagKey(null);
                                }
                              }}
                              className="flex flex-wrap items-center gap-1.5"
                            >
                              <select
                                value={renameTagType}
                                onChange={(e) => setRenameTagType(e.target.value)}
                                className="rounded border border-teal-300 bg-white px-1.5 py-0.5 text-xs"
                              >
                                {TAG_TYPES.map((tt) => (
                                  <option key={tt} value={tt}>{tt}</option>
                                ))}
                              </select>
                              <input
                                type="text"
                                value={renameTagValue}
                                onChange={(e) => setRenameTagValue(e.target.value)}
                                autoFocus
                                className="w-44 rounded border border-teal-400 bg-white px-2 py-0.5 text-xs focus:outline-none"
                              />
                              <button
                                type="submit"
                                disabled={renameTagMutation.isPending}
                                className="rounded bg-teal-700 p-1 text-white"
                                title="Save"
                              >
                                <Check className="h-3 w-3" />
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingTagKey(null)}
                                className="rounded bg-stone-200 p-1 text-stone-600"
                                title="Cancel"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </form>
                          ) : (
                            <span className="inline-flex items-center gap-1.5">
                              <span>{row.value}</span>
                              {row.isCurated && (
                                <span className="rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-medium text-teal-800">
                                  curated
                                </span>
                              )}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-stone-700">
                            {row.tag_type}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-mono text-stone-600">
                          {row.item_count !== null ? row.item_count.toLocaleString() : '—'}
                        </td>
                        <td className="px-3 py-2 text-[11px] text-stone-500">
                          {row.sources.join(', ')}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => togglePinTag(row.tag_type, row.value)}
                              className={`rounded p-1 ${
                                row.isCurated
                                  ? 'text-teal-700 hover:bg-teal-50'
                                  : 'text-stone-400 hover:bg-stone-100 hover:text-stone-700'
                              }`}
                              title={row.isCurated ? 'Unpin from curated vocabulary' : 'Pin to curated vocabulary'}
                            >
                              <BookmarkCheck className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingTagKey(row.key);
                                setRenameTagValue(row.value);
                                setRenameTagType(row.tag_type);
                              }}
                              className="rounded p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-800"
                              title="Rename or merge"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                const removeFromItems =
                                  row.item_count && row.item_count > 0
                                    ? window.confirm(
                                        `Also remove "${row.value}" from all ${row.item_count} tagged item(s)?\n\nOK = delete from items too, Cancel = only remove from curated list.`,
                                      )
                                    : false;
                                deleteTagMutation.mutate({
                                  value: row.value,
                                  tag_type: row.tag_type,
                                  remove_from_items: removeFromItems,
                                });
                              }}
                              className="rounded p-1 text-stone-400 hover:bg-rose-50 hover:text-rose-700"
                              title="Delete tag"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {/* Pagination footer for Archive Tags */}
          {tagScope === 'archive' && usedTotal > 0 && (
            <div className="flex items-center justify-between text-xs text-stone-600">
              <span>
                Showing <strong>{tagOffset + 1}–{Math.min(tagOffset + usedTags.length, usedTotal)}</strong> of{' '}
                <strong>{usedTotal.toLocaleString()}</strong> distinct archive tags
              </span>
              {usedTotal > tagLimit && (
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={tagOffset === 0}
                    onClick={() => {
                      setTagOffset(Math.max(0, tagOffset - tagLimit));
                      setSelectedTags([]);
                    }}
                    className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={tagOffset + tagLimit >= usedTotal}
                    onClick={() => {
                      setTagOffset(tagOffset + tagLimit);
                      setSelectedTags([]);
                    }}
                    className="rounded-lg border border-stone-300 bg-white px-2.5 py-1 disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              )}
            </div>
          )}
        </section>
      )}
      <LocalBrowserModal
        open={browseTarget !== null}
        initialPath={(browseTarget === 'switch' ? switchDir : migrateDir) || storage?.data_dir || ''}
        foldersOnly
        title={browseTarget === 'switch' ? 'Choose Existing Archive Directory' : 'Choose Migration Target Directory'}
        onSelect={(picked) => {
          if (browseTarget === 'switch') setSwitchDir(picked);
          else if (browseTarget === 'migrate') setMigrateDir(picked);
        }}
        onClose={() => setBrowseTarget(null)}
      />
    </div>
  );
}
