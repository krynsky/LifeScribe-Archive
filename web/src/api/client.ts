export interface StorageInfo {
  data_dir: string;
  db_path: string;
  db_exists: boolean;
  db_size_bytes: number;
  resolution_source: string;
  needs_setup: boolean;
  env_override: boolean;
  env_var_name: string;
  bootstrap_path: string;
  suggested_default: string;
  subdirs: Record<string, { file_count: number; total_bytes: number }>;
}

export interface CapabilitiesInfo {
  extractors: string[];
  supported_extensions: string[];
  exiftool_available: boolean;
  exiftool_status: string;
  tesseract_available: boolean;
  ocr_status: string;
  geocoding: string;
  privacy: string;
}

export interface SystemStatus {
  app: string;
  version: string;
  phase: number;
  storage: StorageInfo;
  totals: { items: number; chunks: number; sources: number };
  capabilities: CapabilitiesInfo;
  taxonomy: {
    domains: string[];
    managed_tags?: { tag_type: string; value: string }[];
    content_types: string[];
    source_platforms: string[];
    privacy_labels: string[];
  };
}

export interface SourceRecord {
  id: string;
  name: string;
  root_path: string;
  mode: 'reference' | 'managed_upload';
  default_domain: string | null;
  folder_domain_map: Record<string, string>;
  default_tags: string[];
  enabled: boolean;
  watch_enabled: boolean;
  delete_policy: 'auto_delete' | 'keep_missing';
  last_scanned_at: string | null;
  created_at: string;
  item_count: number;
  available_count?: number;
  missing_count?: number;
  offline_count?: number;
}

export interface WatcherStatus {
  enabled: boolean;
  running: boolean;
  paused: boolean;
  debounce_seconds: number;
  watched_count: number;
  watched_sources: {
    source_id: string;
    name: string;
    root_path: string;
    active: boolean;
    error: string | null;
  }[];
  pending_batches: number;
  last_event_at: string | null;
  total_batches_dispatched: number;
}

export interface FolderPreview {
  root_path: string;
  is_file?: boolean;
  suggested_name: string;
  total_files: number;
  total_bytes: number;
  root_level_files: number;
  truncated: boolean;
  default_domain: string | null;
  proposed_folder_domain_map: Record<string, string>;
  subfolders: {
    folder: string;
    proposed_domain: string;
    file_count: number;
    total_bytes: number;
    top_extensions: { ext: string; count: number }[];
  }[];
  extensions: { ext: string; count: number }[];
  canonical_domains: string[];
}

export interface JobRecord {
  id: string;
  job_type: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted';
  payload: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ItemTag {
  id?: number;
  tag_type: string;
  value: string;
  normalized_value?: string;
  source: string;
  verified: number | boolean;
}

export interface ItemSummary {
  id: string;
  source_id: string;
  parent_item_id: string | null;
  content_hash: string;
  canonical_path: string;
  title: string;
  extension: string;
  mime_type: string;
  file_size: number;
  availability: 'available' | 'missing' | 'offline';
  extraction_status: 'ready' | 'partial' | 'metadata_only' | 'unsupported' | 'failed';
  extractor_name: string;
  warning: string;
  domain: string;
  domain_source: string;
  content_type: string;
  source_platform: string;
  privacy_label: string;
  primary_date: string | null;
  primary_date_type: string | null;
  word_count: number;
  duration_seconds: number | null;
  user_notes: string;
  imported_at: string;
  updated_at: string;
  match_snippet?: string | null;
  tags?: ItemTag[];
  places?: string[];
}

export interface ItemDetail extends ItemSummary {
  source_name: string;
  source_root_path: string;
  source_mode: string;
  metadata: Record<string, unknown>;
  paths: { path: string; source_id: string; is_current: number; first_seen_at: string; last_seen_at: string }[];
  dates: { id: number; date_value: string; date_year: number | null; date_month: number | null; date_type: string; source: string }[];
  locations: {
    id: number;
    latitude: number | null;
    longitude: number | null;
    country: string | null;
    region: string | null;
    city: string | null;
    place_label: string | null;
    visited_at: string | null;
    source: string;
    verified: number;
  }[];
  tags: ItemTag[];
  chunks: {
    id: number;
    chunk_index: number;
    locator: string;
    text: string;
    start_time_sec: number | null;
    end_time_sec: number | null;
  }[];
  children: {
    id: string;
    title: string;
    content_type: string;
    primary_date: string | null;
    word_count: number;
  }[];
}

export interface SearchItemsResponse {
  total: number;
  offset: number;
  limit: number;
  items: ItemSummary[];
}

export interface FacetCount {
  value: string | number;
  count: number;
}

export interface FacetsResponse {
  totals: { items: number; chunks: number; sources: number };
  domains: FacetCount[];
  content_types: FacetCount[];
  source_platforms: FacetCount[];
  extraction_statuses: FacetCount[];
  availability: FacetCount[];
  countries: FacetCount[];
  years: FacetCount[];
  top_tags: { tag_type: string; value: string; count: number }[];
  canonical_domains: string[];
  canonical_content_types: string[];
  canonical_platforms: string[];
}

export interface ClassificationRule {
  id: string;
  name: string;
  priority: number;
  enabled: boolean;
  conditions: Record<string, unknown>;
  actions: Record<string, unknown>;
  created_at: string;
}

export interface RulePreviewResponse {
  match_count: number;
  manual_locked_count: number;
  samples: {
    id: string;
    title: string;
    canonical_path: string;
    domain: string;
    domain_source: string;
    content_type: string;
    extension: string;
  }[];
}

export interface TagsOverview {
  managed_tags: { tag_type: string; value: string }[];
  used_tags: {
    tag_type: string;
    value: string;
    normalized_value: string;
    item_count: number;
    sources: string[];
  }[];
  used_total: number;
  type_counts: Record<string, number>;
  offset: number;
  limit: number;
}

export interface AnalyticsFilterParams {
  domain?: string;
  content_type?: string;
  year_from?: number | null;
  year_to?: number | null;
  country?: string;
  tag?: string;
}

export interface AnalyticsOverviewResponse {
  kpis: {
    total_items: number;
    total_words: number;
    total_bytes: number;
    dated_items: number;
    min_year: number | null;
    max_year: number | null;
    sources_count: number;
    countries_count: number;
    cities_count: number;
    geotagged_items: number;
    duplicate_groups: number;
    duplicate_files: number;
    missing_offline_count: number;
    unsupported_count: number;
    unclassified_count: number;
  };
  top_domains: { domain: string; count: number; words: number }[];
  top_countries: { country: string; count: number }[];
  top_people: { value: string; count: number }[];
  timeline_sparkline: { year: number; count: number }[];
}

export interface AnalyticsTimelineResponse {
  granularity: 'decade' | 'year' | 'month';
  dated_items: number;
  undated_items: number;
  series: {
    period: string;
    year_from: number;
    year_to: number;
    total: number;
    documents: number;
    blog_posts: number;
    communications: number;
    transcripts: number;
    photos_videos: number;
    other: number;
  }[];
}

export interface MapPin {
  id: string;
  latitude: number;
  longitude: number;
  point_count: number;
  item_count: number;
  country: string | null;
  region: string | null;
  city: string | null;
  label: string;
  sources: string[];
  min_year: number | null;
  max_year: number | null;
  sample_titles: string[];
}

export interface AnalyticsMapResponse {
  total_points: number;
  geotagged_items: number;
  countries_count: number;
  cities_count: number;
  year_bounds: { min_year: number | null; max_year: number | null };
  pins: MapPin[];
  countries: {
    country: string;
    item_count: number;
    point_count: number;
    min_year: number | null;
    max_year: number | null;
  }[];
  cities: {
    city: string;
    region: string | null;
    country: string | null;
    item_count: number;
    latitude: number | null;
    longitude: number | null;
  }[];
}

export interface AnalyticsDomainsResponse {
  domains: {
    domain: string;
    item_count: number;
    word_count: number;
    total_bytes: number;
    dated_count: number;
  }[];
  content_types: {
    content_type: string;
    item_count: number;
    word_count: number;
    total_bytes: number;
  }[];
  extensions: {
    extension: string;
    item_count: number;
    total_bytes: number;
  }[];
  domain_series_keys: string[];
  domains_over_time: Record<string, number>[];
}

export interface AnalyticsHealthResponse {
  kpis: {
    total_items: number;
    duplicate_groups: number;
    duplicate_extra_files: number;
    reclaimable_bytes: number;
    missing_count: number;
    offline_count: number;
    unsupported_count: number;
    failed_count: number;
    pdfs_needing_ocr_count: number;
    unclassified_count: number;
    missing_date_count: number;
    dated_coverage_pct: number;
    media_missing_gps_count: number;
  };
  duplicate_groups: {
    content_hash: string;
    copy_count: number;
    file_size: number;
    reclaimable_bytes: number;
    items: {
      id: string;
      title: string;
      canonical_path: string;
      domain: string;
      file_size: number;
      availability: string;
      source_name: string;
    }[];
  }[];
  missing_offline_items: {
    id: string;
    title: string;
    canonical_path: string;
    domain: string;
    availability: string;
    file_size: number;
    updated_at: string;
    source_name: string;
    source_id: string;
  }[];
  unsupported_by_ext: {
    extension: string;
    count: number;
    total_bytes: number;
    sample_warning: string;
  }[];
  pdfs_needing_ocr: {
    id: string;
    title: string;
    canonical_path: string;
    domain: string;
    file_size: number;
    warning: string;
  }[];
  unclassified_items: {
    id: string;
    title: string;
    canonical_path: string;
    domain: string;
    content_type: string;
    extension: string;
    file_size: number;
  }[];
}

export interface MentionItem {
  value: string;
  item_count: number;
  yearly_trend: { year: number; count: number }[];
  tag_type?: string;
  verified?: boolean;
  sources?: string[];
  country?: string | null;
  city?: string | null;
}

export interface AnalyticsMentionsResponse {
  people: MentionItem[];
  places: MentionItem[];
  keywords: MentionItem[];
  recurring_terms: MentionItem[];
}

export interface SavedLLMProvider {
  id: string;
  display_name: string;
  provider: 'ollama' | 'lmstudio' | 'openai' | 'github_models' | 'custom';
  base_url: string;
  model: string;
  allow_lan: boolean;
  allow_cloud: boolean;
  enable_tool_calling: boolean;
  temperature: number;
  locality: string;
  has_api_key: boolean;
  is_active: boolean;
}

export interface LLMProvidersResponse {
  active_provider_id: string | null;
  active_provider: string;
  active_model: string;
  key_storage: string;
  providers: SavedLLMProvider[];
}

export interface ProviderModelsProbe {
  provider_id: string;
  ok: boolean;
  online: boolean;
  locality: string;
  models: string[];
  error: string | null;
}

export interface AuthStatus {
  lan_auth_enabled: boolean;
  authenticated: boolean;
}

export interface EnrichmentConfig {
  whisper_provider: 'none' | 'faster_whisper' | 'openai_compatible';
  whisper_model: string;
  whisper_device: 'auto' | 'cpu' | 'cuda';
  whisper_base_url: string;
  whisper_language: string;
  allow_lan: boolean;
  allow_cloud: boolean;
  ocr_enabled: boolean;
  ocr_language: string;
  ocr_max_pages: number;
}

export interface EnrichmentStatus {
  config: EnrichmentConfig;
  capabilities: {
    faster_whisper_available: boolean;
    ffmpeg_available: boolean;
    transcription_status: string;
    tesseract_available: boolean;
    image_ocr_ready: boolean;
    ocr_ready: boolean;
    ocr_status: string;
  };
  counts: {
    untranscribed_media: number;
    transcribed_media: number;
    pdfs_needing_ocr: number;
    images_without_ocr: number;
  };
  active_job_id: string | null;
  recent_jobs: JobRecord[];
}

export interface ObsidianExportResult {
  target_dir: string;
  index_file: string;
  files_written: number;
  domains_count: number;
  include_restricted: boolean;
  exported_at: string;
}

export interface SettingsResponse {
  settings: {
    generate_thumbnails: boolean;
    use_exiftool: boolean;
    default_privacy_label: string;
    scan_hidden_files: boolean;
    auto_watch_enabled: boolean;
    watch_debounce_seconds: number;
    auto_scan_on_startup: boolean;
    default_delete_policy: 'auto_delete' | 'keep_missing';
    mass_delete_guard_threshold: number;
  };
  domains: string[];
  tags?: TagsOverview;
  storage: StorageInfo;
  capabilities: CapabilitiesInfo;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || 'GET').toUpperCase();
  const headers = new Headers(init?.headers);
  if (method !== 'GET' && method !== 'HEAD') {
    headers.set('X-LifeScribe-Request', '1');
  }
  if (init?.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const errJson = await resp.json();
      if (errJson?.detail) {
        detail = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  return resp.json() as Promise<T>;
}

export interface FsEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size?: number;
  extension?: string;
}

export interface FsListing {
  current_path: string;
  parent_path: string | null;
  breadcrumbs: { name: string; path: string }[];
  drives: { name: string; path: string }[];
  shortcuts: { name: string; path: string }[];
  folders: FsEntry[];
  files: FsEntry[];
  warning: string | null;
}

export interface EmbeddingStatus {
  config: {
    provider: 'none' | 'fastembed' | 'openai_compatible';
    model: string;
    base_url: string;
    allow_lan: boolean;
    allow_cloud: boolean;
  };
  meta: { provider?: string; model?: string; dimension?: number };
  vec_available: boolean;
  fastembed_available: boolean;
  vector_count: number;
  items_ready: number;
  items_pending: number;
  items_failed: number;
  items_skipped: number;
}

export interface LLMConfig {
  provider: 'none' | 'ollama' | 'lmstudio' | 'openai' | 'github_models' | 'custom';
  base_url: string;
  model: string;
  allow_lan: boolean;
  allow_cloud: boolean;
  enable_tool_calling: boolean;
  temperature: number;
  has_api_key: boolean;
  key_storage: string;
}

export interface MCPInfo {
  server_name: string;
  transport: string;
  read_only: boolean;
  tools: string[];
  command: string;
  args: string[];
  cli_command: string;
  claude_desktop_json: Record<string, unknown>;
  gemini_cli_json: Record<string, unknown>;
  codex_toml: string;
}

export interface ChatCitation {
  marker: string;
  item_id: string;
  chunk_id: number;
  title: string;
  locator: string;
  domain: string;
  primary_date: string | null;
  snippet: string;
  resolved: boolean;
}

export interface ChatMessageRecord {
  id: string;
  session_id: string;
  role: 'user' | 'assistant';
  content: string;
  reasoning_content: string;
  citations: ChatCitation[];
  tool_calls: { step?: number; tool: string; arguments: Record<string, unknown>; sources_added?: number }[];
  created_at: string;
}

export interface ChatSessionSummary {
  id: string;
  title: string;
  provider_id: string | null;
  model: string | null;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ChatSessionDetail extends ChatSessionSummary {
  messages: ChatMessageRecord[];
}

export interface AISuggestionRecord {
  id: string;
  item_id: string;
  status: 'pending' | 'approved' | 'rejected';
  suggested_domain: string | null;
  suggested_content_type: string | null;
  suggested_tags: string[];
  suggested_date: string | null;
  rationale: string;
  model: string;
  created_at: string;
  title: string;
  canonical_path: string;
  current_domain: string;
  current_domain_source: string;
  current_content_type: string;
  current_primary_date: string | null;
}

export const api = {
  getSystemStatus: () => apiFetch<SystemStatus>('/api/system/status'),
  listFs: (path = '', folders_only = false) =>
    apiFetch<FsListing>(`/api/system/fs${buildQueryString({ path, folders_only })}`),
  browsePath: (mode: 'folder' | 'file', initial_dir?: string, title?: string) =>
    apiFetch<{ path: string | null; cancelled: boolean }>('/api/system/browse', {
      method: 'POST',
      body: JSON.stringify({ mode, initial_dir: initial_dir || null, title: title || null }),
    }),

  // Sources & Jobs
  listSources: () => apiFetch<SourceRecord[]>('/api/sources'),
  getWatcherStatus: () => apiFetch<WatcherStatus>('/api/sources/watcher-status'),
  previewFolder: (root_path: string) =>
    apiFetch<FolderPreview>('/api/sources/preview', {
      method: 'POST',
      body: JSON.stringify({ root_path }),
    }),
  createSource: (payload: {
    name: string;
    root_path: string;
    default_domain: string | null;
    folder_domain_map: Record<string, string>;
    default_tags: string[];
    auto_scan?: boolean;
    watch_enabled?: boolean;
    delete_policy?: 'auto_delete' | 'keep_missing';
  }) =>
    apiFetch<{ source: SourceRecord; job: JobRecord | null }>('/api/sources', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateSource: (sourceId: string, payload: Partial<SourceRecord>) =>
    apiFetch<SourceRecord>(`/api/sources/${sourceId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteSource: (sourceId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/sources/${sourceId}`, { method: 'DELETE' }),
  scanSource: (sourceId: string) =>
    apiFetch<JobRecord>(`/api/sources/${sourceId}/scan`, { method: 'POST' }),
  uploadFiles: (files: FileList | File[]) => {
    const form = new FormData();
    Array.from(files).forEach((f) => form.append('files', f));
    return apiFetch<{ source: SourceRecord; job: JobRecord; uploaded_files: number }>('/api/uploads', {
      method: 'POST',
      body: form,
    });
  },
  listJobs: (limit = 30) => apiFetch<JobRecord[]>(`/api/jobs?limit=${limit}`),
  cancelJob: (jobId: string) => apiFetch<JobRecord>(`/api/jobs/${jobId}/cancel`, { method: 'POST' }),

  // Items & Search
  searchItems: (params: Record<string, string | number | boolean | undefined | null>) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        qs.set(k, String(v));
      }
    });
    return apiFetch<SearchItemsResponse>(`/api/items?${qs.toString()}`);
  },
  getFacets: () => apiFetch<FacetsResponse>('/api/items/facets'),
  getItem: (itemId: string) => apiFetch<ItemDetail>(`/api/items/${itemId}`),
  patchItem: (
    itemId: string,
    payload: {
      domain?: string;
      privacy_label?: string;
      user_notes?: string;
      manual_tags?: { tag_type: string; value: string }[];
      manual_dates?: { date_value: string; date_type: string }[];
      manual_locations?: Record<string, unknown>[];
    },
  ) =>
    apiFetch<ItemDetail>(`/api/items/${itemId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  bulkTriage: (payload: {
    item_ids: string[];
    domain?: string | null;
    privacy_label?: string | null;
    add_tags?: { tag_type: string; value: string }[];
    remove_tags?: string[];
  }) =>
    apiFetch<{ updated: number }>('/api/items/bulk-triage', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  rescanItem: (itemId: string) =>
    apiFetch<{ status: 'updated' | 'deleted' | 'missing' | 'offline'; item?: ItemDetail | null; item_id?: string }>(
      `/api/items/${itemId}/rescan`,
      { method: 'POST' },
    ),
  deleteItem: (itemId: string) =>
    apiFetch<{ deleted: boolean; item_id: string; children_deleted: number; thumbnails_removed: number }>(
      `/api/items/${itemId}`,
      { method: 'DELETE' },
    ),
  purgeMissingItems: (payload: { item_ids?: string[] | null; source_id?: string | null } = {}) =>
    apiFetch<{ deleted: number; children_deleted: number; thumbnails_removed: number }>('/api/items/purge-missing', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Rules
  listRules: () => apiFetch<ClassificationRule[]>('/api/rules'),
  createRule: (payload: {
    name: string;
    priority: number;
    enabled: boolean;
    conditions: Record<string, unknown>;
    actions: Record<string, unknown>;
  }) =>
    apiFetch<ClassificationRule>('/api/rules', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateRule: (ruleId: string, payload: Partial<ClassificationRule>) =>
    apiFetch<ClassificationRule>(`/api/rules/${ruleId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteRule: (ruleId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/rules/${ruleId}`, { method: 'DELETE' }),
  previewAdhocRule: (conditions: Record<string, unknown>) =>
    apiFetch<RulePreviewResponse>('/api/rules/preview', {
      method: 'POST',
      body: JSON.stringify({ conditions }),
    }),
  previewRule: (ruleId: string) =>
    apiFetch<RulePreviewResponse>(`/api/rules/${ruleId}/preview`, { method: 'POST' }),
  applyRule: (ruleId: string, respect_manual = true) =>
    apiFetch<{ matched: number; updated: number; skipped_manual_domain: number }>(`/api/rules/${ruleId}/apply`, {
      method: 'POST',
      body: JSON.stringify({ respect_manual }),
    }),
  applyAllRules: (respect_manual = true) =>
    apiFetch<{ rules_evaluated: number; total_updated: number }>('/api/rules/apply-all', {
      method: 'POST',
      body: JSON.stringify({ respect_manual }),
    }),

  // Settings & Storage
  getSettings: () => apiFetch<SettingsResponse>('/api/settings'),
  updateSettings: (payload: Partial<SettingsResponse['settings']>) =>
    apiFetch<SettingsResponse>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  replaceDomains: (domains: string[]) =>
    apiFetch<{ domains: string[] }>('/api/settings/domains', {
      method: 'PUT',
      body: JSON.stringify({ domains }),
    }),
  renameDomain: (old_name: string, new_name: string) =>
    apiFetch<{
      domains: string[];
      items_updated: number;
      sources_updated: number;
      rules_updated: number;
    }>('/api/settings/domains/rename', {
      method: 'POST',
      body: JSON.stringify({ old_name, new_name }),
    }),
  resetDomains: () =>
    apiFetch<{ domains: string[] }>('/api/settings/domains/reset', {
      method: 'POST',
    }),
  getTags: (params?: { q?: string; tag_type?: string; sort?: 'count_desc' | 'alpha_asc'; offset?: number; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set('q', params.q);
    if (params?.tag_type) qs.set('tag_type', params.tag_type);
    if (params?.sort) qs.set('sort', params.sort);
    if (params?.offset !== undefined) qs.set('offset', String(params.offset));
    if (params?.limit !== undefined) qs.set('limit', String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiFetch<TagsOverview>(`/api/settings/tags${suffix}`);
  },
  replaceManagedTags: (tags: { tag_type: string; value: string }[]) =>
    apiFetch<TagsOverview>('/api/settings/tags', {
      method: 'PUT',
      body: JSON.stringify({ tags }),
    }),
  renameTag: (payload: { old_value: string; new_value: string; tag_type?: string | null; new_tag_type?: string | null }) =>
    apiFetch<TagsOverview & { items_updated: number; sources_updated: number; rules_updated: number }>(
      '/api/settings/tags/rename',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  deleteTag: (payload: { value: string; tag_type?: string | null; remove_from_items?: boolean }) =>
    apiFetch<TagsOverview & { items_updated: number }>('/api/settings/tags/delete', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  bulkMergeTags: (payload: {
    source_tags: { tag_type: string; value: string }[];
    target_value: string;
    target_tag_type: string;
  }) =>
    apiFetch<{ target_value: string; merged_count: number; items_updated: number }>('/api/settings/tags/bulk-merge', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  bulkDeleteTags: (payload: { tags: { tag_type: string; value: string }[]; remove_from_items: boolean }) =>
    apiFetch<{ deleted_count: number; items_updated: number }>('/api/settings/tags/bulk-delete', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getStorage: () => apiFetch<{ storage: StorageInfo; migrations: string[] }>('/api/storage'),

  // Phase 2 Analytics
  getAnalyticsOverview: (filters?: AnalyticsFilterParams) =>
    apiFetch<AnalyticsOverviewResponse>(`/api/analytics/overview${buildQueryString(filters)}`),
  getAnalyticsTimeline: (params?: AnalyticsFilterParams & { granularity?: 'decade' | 'year' | 'month' }) =>
    apiFetch<AnalyticsTimelineResponse>(`/api/analytics/timeline${buildQueryString(params)}`),
  getAnalyticsMap: (filters?: AnalyticsFilterParams) =>
    apiFetch<AnalyticsMapResponse>(`/api/analytics/map${buildQueryString(filters)}`),
  getWorldGeoJson: () => apiFetch<GeoJSON.FeatureCollection>('/api/analytics/world-geojson'),
  getAnalyticsDomains: (filters?: AnalyticsFilterParams) =>
    apiFetch<AnalyticsDomainsResponse>(`/api/analytics/domains${buildQueryString(filters)}`),
  getAnalyticsHealth: (filters?: AnalyticsFilterParams) =>
    apiFetch<AnalyticsHealthResponse>(`/api/analytics/health${buildQueryString(filters)}`),
  getAnalyticsMentions: (params?: AnalyticsFilterParams & { limit?: number }) =>
    apiFetch<AnalyticsMentionsResponse>(`/api/analytics/mentions${buildQueryString(params)}`),
  setupStorage: (target_dir: string) =>
    apiFetch<{ storage: StorageInfo }>('/api/storage/setup', {
      method: 'POST',
      body: JSON.stringify({ target_dir }),
    }),
  switchStorage: (target_dir: string) =>
    apiFetch<{ storage: StorageInfo; migrations: string[] }>('/api/storage/switch', {
      method: 'POST',
      body: JSON.stringify({ target_dir }),
    }),
  migrateStorage: (target_dir: string) =>
    apiFetch<{
      storage: StorageInfo;
      migration: {
        source_dir: string;
        target_dir: string;
        files_verified: number;
        total_bytes: number;
        db_sha256: string | null;
        old_copy_retained: boolean;
      };
    }>('/api/storage/migrate', {
      method: 'POST',
      body: JSON.stringify({ target_dir }),
    }),

  // Phase 3: Embeddings, LLM, Chat, AI Triage, MCP
  getEmbeddingsStatus: () => apiFetch<EmbeddingStatus>('/api/embeddings/status'),
  saveEmbeddingsConfig: (payload: Partial<EmbeddingStatus['config']>) =>
    apiFetch<EmbeddingStatus>('/api/embeddings/config', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  runEmbeddings: (force_rebuild = false) =>
    apiFetch<JobRecord>('/api/embeddings/run', {
      method: 'POST',
      body: JSON.stringify({ force_rebuild }),
    }),
  getLLMConfig: () => apiFetch<LLMConfig>('/api/llm/config'),
  saveLLMConfig: (payload: Partial<LLMConfig> & { api_key?: string | null }) =>
    apiFetch<LLMConfig>('/api/llm/config', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  testLLMConnection: () =>
    apiFetch<{ ok: boolean; locality: string; base_url: string; models: string[]; message: string }>('/api/llm/test', {
      method: 'POST',
    }),
  getMCPInfo: () => apiFetch<MCPInfo>('/api/mcp/info'),
  listChatSessions: () => apiFetch<ChatSessionSummary[]>('/api/chat/sessions'),
  getChatSession: (sessionId: string) => apiFetch<ChatSessionDetail>(`/api/chat/sessions/${sessionId}`),
  deleteChatSession: (sessionId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/chat/sessions/${sessionId}`, { method: 'DELETE' }),
  listAISuggestions: (status: 'pending' | 'approved' | 'rejected' | 'all' = 'pending') =>
    apiFetch<AISuggestionRecord[]>(`/api/ai-triage/suggestions?status=${status}`),
  generateAISuggestions: (limit = 10) =>
    apiFetch<{ candidates_evaluated: number; suggestions_created: number; failed: number }>('/api/ai-triage/generate', {
      method: 'POST',
      body: JSON.stringify({ limit }),
    }),
  approveAISuggestions: (suggestion_ids: string[]) =>
    apiFetch<{ approved: number; skipped_manual: number }>('/api/ai-triage/approve', {
      method: 'POST',
      body: JSON.stringify({ suggestion_ids }),
    }),
  rejectAISuggestions: (suggestion_ids: string[]) =>
    apiFetch<{ rejected: number }>('/api/ai-triage/reject', {
      method: 'POST',
      body: JSON.stringify({ suggestion_ids }),
    }),
  // Phase 4: LAN Auth, Enrichment (Whisper / OCR) & Exports
  getAuthStatus: () => apiFetch<AuthStatus>('/api/auth/status'),
  lanLogin: (token: string) =>
    apiFetch<AuthStatus>('/api/auth/login', { method: 'POST', body: JSON.stringify({ token }) }),
  lanLogout: () => apiFetch<{ authenticated: boolean }>('/api/auth/logout', { method: 'POST' }),
  getEnrichmentStatus: () => apiFetch<EnrichmentStatus>('/api/enrichment/status'),
  saveEnrichmentConfig: (patch: Partial<EnrichmentConfig>) =>
    apiFetch<EnrichmentStatus>('/api/enrichment/config', { method: 'PUT', body: JSON.stringify(patch) }),
  runTranscription: (opts?: { item_ids?: string[]; limit?: number }) =>
    apiFetch<JobRecord>('/api/enrichment/transcribe', { method: 'POST', body: JSON.stringify(opts || {}) }),
  runOcr: (opts?: { item_ids?: string[]; limit?: number; target?: 'pdfs' | 'images' | 'all' }) =>
    apiFetch<JobRecord>('/api/enrichment/ocr', { method: 'POST', body: JSON.stringify(opts || {}) }),
  listLLMProviders: () => apiFetch<LLMProvidersResponse>('/api/llm/providers'),
  createLLMProvider: (payload: {
    display_name: string;
    provider: SavedLLMProvider['provider'];
    base_url: string;
    model?: string;
    api_key?: string;
    allow_lan?: boolean;
    allow_cloud?: boolean;
    enable_tool_calling?: boolean;
    temperature?: number;
    set_active?: boolean;
  }) => apiFetch<SavedLLMProvider>('/api/llm/providers', { method: 'POST', body: JSON.stringify(payload) }),
  updateLLMProvider: (
    providerId: string,
    patch: Partial<{
      display_name: string;
      provider: SavedLLMProvider['provider'];
      base_url: string;
      model: string;
      api_key: string;
      allow_lan: boolean;
      allow_cloud: boolean;
      enable_tool_calling: boolean;
      temperature: number;
    }>,
  ) => apiFetch<SavedLLMProvider>(`/api/llm/providers/${providerId}`, { method: 'PUT', body: JSON.stringify(patch) }),
  deleteLLMProvider: (providerId: string) =>
    apiFetch<{ deleted: boolean; provider_id: string }>(`/api/llm/providers/${providerId}`, { method: 'DELETE' }),
  activateLLMProvider: (providerId: string, model?: string) =>
    apiFetch<LLMConfig>(`/api/llm/providers/${providerId}/activate`, {
      method: 'POST',
      body: JSON.stringify(model !== undefined ? { model } : {}),
    }),
  probeLLMProviderModels: (providerId: string) =>
    apiFetch<ProviderModelsProbe>(`/api/llm/providers/${providerId}/models`),
  cancelEnrichmentJob: (jobId: string) =>
    apiFetch<JobRecord>(`/api/enrichment/cancel/${jobId}`, { method: 'POST' }),
  exportObsidian: (payload: {
    target_dir: string;
    domain?: string | null;
    year_from?: number | null;
    year_to?: number | null;
    include_restricted?: boolean;
    include_chunks?: boolean;
    limit?: number;
  }) => apiFetch<ObsidianExportResult>('/api/export/obsidian', { method: 'POST', body: JSON.stringify(payload) }),
  portableJsonExportUrl: (params?: {
    domain?: string;
    year_from?: number;
    year_to?: number;
    include_restricted?: boolean;
    include_chunks?: boolean;
  }) => `/api/export/json${buildQueryString(params)}`,
};

export async function streamChatMessage(
  payload: {
    message: string;
    session_id?: string | null;
    filters?: Record<string, unknown>;
    provider_id?: string | null;
    model?: string | null;
  },
  handlers: {
    onSession?: (data: { session_id: string; title: string }) => void;
    onToolCall?: (data: { step: number; tool: string; arguments: Record<string, unknown>; sources_added: number }) => void;
    onRetrieval?: (data: { mode: string; sources: ChatCitation[] }) => void;
    onReasoning?: (delta: string) => void;
    onChunk?: (delta: string) => void;
    onCitations?: (data: { citations: ChatCitation[]; warning: string }) => void;
    onDone?: (data: { finish_reason: string; message_id: string }) => void;
    onError?: (detail: string) => void;
  },
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch('/api/chat/send', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-LifeScribe-Request': '1',
    },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok || !resp.body) {
    let detail = `Chat request failed (${resp.status})`;
    try {
      const err = await resp.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore
    }
    handlers.onError?.(detail);
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const dispatchBlock = (block: string) => {
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith('event:')) eventName = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(dataLines.join('\n'));
    } catch {
      return;
    }
    if (eventName === 'session') handlers.onSession?.(parsed as { session_id: string; title: string });
    else if (eventName === 'tool_call')
      handlers.onToolCall?.(
        parsed as { step: number; tool: string; arguments: Record<string, unknown>; sources_added: number },
      );
    else if (eventName === 'retrieval') handlers.onRetrieval?.(parsed as { mode: string; sources: ChatCitation[] });
    else if (eventName === 'reasoning') handlers.onReasoning?.(String(parsed.delta || ''));
    else if (eventName === 'chunk') handlers.onChunk?.(String(parsed.delta || ''));
    else if (eventName === 'citations')
      handlers.onCitations?.(parsed as { citations: ChatCitation[]; warning: string });
    else if (eventName === 'done') handlers.onDone?.(parsed as { finish_reason: string; message_id: string });
    else if (eventName === 'error') handlers.onError?.(String(parsed.detail || 'Stream error'));
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() || '';
    for (const part of parts) {
      if (part.trim()) dispatchBlock(part);
    }
  }
  if (buffer.trim()) dispatchBlock(buffer);
}

function buildQueryString(params?: object): string {
  if (!params) return '';
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      qs.set(k, String(v));
    }
  });
  const str = qs.toString();
  return str ? `?${str}` : '';
}

export function buildExplorerUrl(params: Record<string, string | number | boolean | undefined | null>): string {
  return `/explorer${buildQueryString(params)}`;
}

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val < 10 && idx > 0 ? val.toFixed(1) : Math.round(val)} ${units[idx]}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return '';
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${m}:${String(s).padStart(2, '0')}`;
}
