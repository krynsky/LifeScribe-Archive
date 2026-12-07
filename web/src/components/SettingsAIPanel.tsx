import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bot,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  KeyRound,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  ShieldAlert,
  Sparkles,
  Terminal,
  Trash2,
  Wifi,
  WifiOff,
  X,
} from 'lucide-react';
import { api, type EmbeddingStatus, type SavedLLMProvider } from '../api/client';

const PROVIDER_PRESETS: Record<
  SavedLLMProvider['provider'],
  { label: string; defaultName: string; baseUrl: string; allowCloud: boolean; hint: string }
> = {
  ollama: {
    label: 'Ollama (Local / LAN GPU)',
    defaultName: 'Ollama (Local)',
    baseUrl: 'http://127.0.0.1:11434/v1',
    allowCloud: false,
    hint: 'Use http://127.0.0.1:11434/v1 locally or http://<lan-ip>:11434/v1 for a LAN GPU box.',
  },
  lmstudio: {
    label: 'LM Studio (Local / LAN)',
    defaultName: 'LM Studio',
    baseUrl: 'http://127.0.0.1:1234/v1',
    allowCloud: false,
    hint: 'Enable the OpenAI-compatible Local Server in LM Studio.',
  },
  openai: {
    label: 'OpenAI API (Cloud Opt-In)',
    defaultName: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    allowCloud: true,
    hint: 'Requires explicit Cloud opt-in and HTTPS. API key is stored in OS credential store.',
  },
  github_models: {
    label: 'GitHub Models (Cloud Opt-In)',
    defaultName: 'GitHub Models',
    baseUrl: 'https://models.inference.ai.azure.com',
    allowCloud: true,
    hint: 'Requires explicit Cloud opt-in and a GitHub PAT with models:read.',
  },
  custom: {
    label: 'Custom OpenAI-Compatible Endpoint',
    defaultName: 'Custom LLM Server',
    baseUrl: 'http://127.0.0.1:8000/v1',
    allowCloud: false,
    hint: 'Any OpenAI-compatible /v1/chat/completions server.',
  },
};

function ProviderStatusPill({ providerId }: { providerId: string }) {
  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['llm-provider-models', providerId],
    queryFn: () => api.probeLLMProviderModels(providerId),
    staleTime: 30000,
    retry: false,
  });

  if (isLoading || isFetching) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-medium text-stone-500">
        <Loader2 className="h-3 w-3 animate-spin" /> Checking…
      </span>
    );
  }
  if (data?.online) {
    return (
      <button
        type="button"
        onClick={() => refetch()}
        title="Click to refresh model list"
        className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-800 hover:bg-emerald-100"
      >
        <Wifi className="h-3 w-3" />
        Online · {data.models.length} model{data.models.length === 1 ? '' : 's'}
      </button>
    );
  }
  return (
    <button
      type="button"
      onClick={() => refetch()}
      title={data?.error || 'Server unreachable — click to retry'}
      className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-medium text-rose-700 hover:bg-rose-100"
    >
      <WifiOff className="h-3 w-3" />
      Offline
    </button>
  );
}

export function SettingsAIPanel() {
  const qc = useQueryClient();
  const { data: embStatus } = useQuery({
    queryKey: ['embeddings-status'],
    queryFn: api.getEmbeddingsStatus,
    refetchInterval: 4000,
  });
  const { data: providersResp } = useQuery({
    queryKey: ['llm-providers'],
    queryFn: api.listLLMProviders,
  });
  const { data: mcpInfo } = useQuery({ queryKey: ['mcp-info'], queryFn: api.getMCPInfo });

  // Embeddings form state
  const [embProvider, setEmbProvider] = useState<EmbeddingStatus['config']['provider']>('none');
  const [embModel, setEmbModel] = useState('BAAI/bge-small-en-v1.5');
  const [embBaseUrl, setEmbBaseUrl] = useState('http://127.0.0.1:11434/v1');
  const [embAllowLan, setEmbAllowLan] = useState(true);
  const [embAllowCloud, setEmbAllowCloud] = useState(false);
  const [embNotice, setEmbNotice] = useState('');

  // Multi-provider LLM Add/Edit form state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formType, setFormType] = useState<SavedLLMProvider['provider']>('ollama');
  const [formName, setFormName] = useState('Ollama (Local)');
  const [formBaseUrl, setFormBaseUrl] = useState('http://127.0.0.1:11434/v1');
  const [formModel, setFormModel] = useState('');
  const [formApiKey, setFormApiKey] = useState('');
  const [formAllowLan, setFormAllowLan] = useState(true);
  const [formAllowCloud, setFormAllowCloud] = useState(false);
  const [formEnableTools, setFormEnableTools] = useState(true);
  const [formSetActive, setFormSetActive] = useState(true);
  const [llmNotice, setLlmNotice] = useState('');

  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [mcpTab, setMcpTab] = useState<'claude' | 'gemini' | 'codex' | 'cli'>('claude');

  useEffect(() => {
    if (!embStatus) return;
    setEmbProvider(embStatus.config.provider);
    setEmbModel(embStatus.config.model);
    setEmbBaseUrl(embStatus.config.base_url);
    setEmbAllowLan(embStatus.config.allow_lan);
    setEmbAllowCloud(embStatus.config.allow_cloud);
  }, [embStatus]);

  const resetProviderForm = (presetType: SavedLLMProvider['provider'] = 'ollama') => {
    const preset = PROVIDER_PRESETS[presetType];
    setEditingId(null);
    setFormType(presetType);
    setFormName(preset.defaultName);
    setFormBaseUrl(preset.baseUrl);
    setFormModel('');
    setFormApiKey('');
    setFormAllowLan(true);
    setFormAllowCloud(preset.allowCloud);
    setFormEnableTools(true);
    setFormSetActive(true);
  };

  const startEditProvider = (p: SavedLLMProvider) => {
    setEditingId(p.id);
    setFormType(p.provider);
    setFormName(p.display_name);
    setFormBaseUrl(p.base_url);
    setFormModel(p.model);
    setFormApiKey('');
    setFormAllowLan(p.allow_lan);
    setFormAllowCloud(p.allow_cloud);
    setFormEnableTools(p.enable_tool_calling);
    setLlmNotice('');
  };

  const saveEmbMutation = useMutation({
    mutationFn: () =>
      api.saveEmbeddingsConfig({
        provider: embProvider,
        model: embModel.trim(),
        base_url: embBaseUrl.trim(),
        allow_lan: embAllowLan,
        allow_cloud: embAllowCloud,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['embeddings-status'] });
      setEmbNotice('Embedding settings saved.');
      setTimeout(() => setEmbNotice(''), 3000);
    },
  });

  const runEmbMutation = useMutation({
    mutationFn: (forceRebuild: boolean) => api.runEmbeddings(forceRebuild),
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ['embeddings-status'] });
      qc.invalidateQueries({ queryKey: ['jobs'] });
      setEmbNotice(`Background embedding job queued (${job.id.slice(0, 8)}…).`);
    },
  });

  const saveProviderMutation = useMutation({
    mutationFn: async () => {
      if (editingId) {
        return api.updateLLMProvider(editingId, {
          display_name: formName.trim(),
          provider: formType,
          base_url: formBaseUrl.trim(),
          model: formModel.trim(),
          api_key: formApiKey.trim() ? formApiKey.trim() : undefined,
          allow_lan: formAllowLan,
          allow_cloud: formAllowCloud,
          enable_tool_calling: formEnableTools,
        });
      }
      return api.createLLMProvider({
        display_name: formName.trim() || PROVIDER_PRESETS[formType].defaultName,
        provider: formType,
        base_url: formBaseUrl.trim(),
        model: formModel.trim(),
        api_key: formApiKey.trim() ? formApiKey.trim() : undefined,
        allow_lan: formAllowLan,
        allow_cloud: formAllowCloud,
        enable_tool_calling: formEnableTools,
        set_active: formSetActive,
      });
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ['llm-providers'] });
      qc.invalidateQueries({ queryKey: ['llm-config'] });
      qc.invalidateQueries({ queryKey: ['llm-provider-models', saved.id] });
      setLlmNotice(editingId ? `Updated "${saved.display_name}".` : `Added provider "${saved.display_name}".`);
      resetProviderForm('ollama');
    },
  });

  const activateMutation = useMutation({
    mutationFn: ({ id, model }: { id: string; model?: string }) => api.activateLLMProvider(id, model),
    onSuccess: (_res, vars) => {
      qc.invalidateQueries({ queryKey: ['llm-providers'] });
      qc.invalidateQueries({ queryKey: ['llm-config'] });
      setLlmNotice(vars.id === 'none' ? 'Switched default chat to Evidence-only (Zero-AI).' : 'Updated active default LLM provider.');
    },
  });

  const deleteProviderMutation = useMutation({
    mutationFn: (id: string) => api.deleteLLMProvider(id),
    onSuccess: (_res, id) => {
      if (editingId === id) resetProviderForm('ollama');
      qc.invalidateQueries({ queryKey: ['llm-providers'] });
      qc.invalidateQueries({ queryKey: ['llm-config'] });
      setLlmNotice('Removed saved provider.');
    },
  });

  const copySnippet = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      // ignore clipboard restrictions
    }
  };

  const mcpSnippetText = !mcpInfo
    ? ''
    : mcpTab === 'claude'
      ? JSON.stringify(mcpInfo.claude_desktop_json, null, 2)
      : mcpTab === 'gemini'
        ? JSON.stringify(mcpInfo.gemini_cli_json, null, 2)
        : mcpTab === 'codex'
          ? mcpInfo.codex_toml
          : mcpInfo.cli_command;

  const savedProviders = providersResp?.providers || [];
  const activeProviderId = providersResp?.active_provider_id || null;

  return (
    <div className="space-y-6">
      {/* 1. Background Semantic Embeddings (sqlite-vec) */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 text-xs shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <Cpu className="h-4 w-4 text-teal-700" />
              Background Semantic Embeddings (sqlite-vec + RRF Hybrid Search)
            </div>
            <p className="mt-0.5 text-stone-500">
              Optional vector index merged with FTS5 via Reciprocal Rank Fusion. Search and all 5 dashboards work without it.
            </p>
          </div>
          {embStatus && (
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              <span className="rounded-full bg-teal-50 px-2.5 py-0.5 font-medium text-teal-800">
                {embStatus.vector_count.toLocaleString()} vectors
              </span>
              <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-stone-700">
                {embStatus.items_ready} ready · {embStatus.items_pending} pending
              </span>
              <span
                className={`rounded-full px-2.5 py-0.5 ${
                  embStatus.vec_available ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                }`}
              >
                sqlite-vec: {embStatus.vec_available ? 'loaded' : 'unavailable'}
              </span>
            </div>
          )}
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <div>
            <label className="mb-1 block font-medium text-stone-700">Embedding Engine</label>
            <select
              value={embProvider}
              onChange={(e) => {
                const next = e.target.value as EmbeddingStatus['config']['provider'];
                setEmbProvider(next);
                if (next === 'fastembed') setEmbModel('BAAI/bge-small-en-v1.5');
                if (next === 'openai_compatible') setEmbModel('nomic-embed-text');
              }}
              className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
            >
              <option value="none">Disabled (FTS5 Lexical Only)</option>
              <option value="fastembed">
                Local ONNX (fastembed){embStatus?.fastembed_available ? '' : ' — not installed'}
              </option>
              <option value="openai_compatible">OpenAI-Compatible /v1/embeddings (Ollama / LAN)</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block font-medium text-stone-700">Embedding Model</label>
            <input
              type="text"
              value={embModel}
              onChange={(e) => setEmbModel(e.target.value)}
              disabled={embProvider === 'none'}
              className="w-full rounded-lg border border-stone-300 px-2.5 py-1.5 font-mono disabled:bg-stone-100"
            />
          </div>

          {embProvider === 'openai_compatible' && (
            <div>
              <label className="mb-1 block font-medium text-stone-700">Embeddings Base URL</label>
              <input
                type="text"
                value={embBaseUrl}
                onChange={(e) => setEmbBaseUrl(e.target.value)}
                placeholder="http://127.0.0.1:11434/v1"
                className="w-full rounded-lg border border-stone-300 px-2.5 py-1.5 font-mono"
              />
            </div>
          )}
        </div>

        {embProvider === 'openai_compatible' && (
          <div className="mt-3 flex flex-wrap gap-4">
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={embAllowLan} onChange={(e) => setEmbAllowLan(e.target.checked)} />
              Allow LAN server (e.g. Ubuntu GPU box)
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={embAllowCloud} onChange={(e) => setEmbAllowCloud(e.target.checked)} />
              Allow Cloud HTTPS embeddings (opt-in)
            </label>
          </div>
        )}

        {(saveEmbMutation.isError || runEmbMutation.isError) && (
          <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
            {((saveEmbMutation.error || runEmbMutation.error) as Error).message}
          </div>
        )}
        {embNotice && (
          <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-800">
            {embNotice}
          </div>
        )}

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => saveEmbMutation.mutate()}
            disabled={saveEmbMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-1.5 font-medium text-stone-700 hover:bg-stone-50"
          >
            <Save className="h-3.5 w-3.5" /> Save Embedding Config
          </button>
          <button
            type="button"
            onClick={() => runEmbMutation.mutate(false)}
            disabled={embProvider === 'none' || runEmbMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3.5 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
          >
            <Sparkles className="h-3.5 w-3.5" /> Embed Pending Items
          </button>
          <button
            type="button"
            onClick={() => {
              if (window.confirm('Rebuild all semantic vectors from scratch?')) runEmbMutation.mutate(true);
            }}
            disabled={embProvider === 'none' || runEmbMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-1.5 font-medium text-stone-600 hover:bg-stone-50 disabled:opacity-40"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Rebuild All
          </button>
        </div>
      </section>

      {/* 2. Saved LLM Providers (Multi-Provider Registry + Live Online/Offline Status) */}
      <section className="rounded-2xl border border-stone-200 bg-white p-5 text-xs shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <Bot className="h-4 w-4 text-teal-700" />
              Saved LLM Providers (Built-in Chat &amp; AI Triage)
            </div>
            <p className="mt-0.5 text-stone-500">
              Save multiple local (Ollama, LM Studio, LAN GPU) or opt-in cloud endpoints and switch models anytime directly inside Archive Chat. Zero outbound calls occur in Evidence-only mode.
            </p>
          </div>
          <button
            type="button"
            onClick={() => activateMutation.mutate({ id: 'none' })}
            disabled={!activeProviderId || activateMutation.isPending}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium ${
              !activeProviderId
                ? 'border-teal-300 bg-teal-50 text-teal-900'
                : 'border-stone-300 bg-white text-stone-700 hover:bg-stone-50'
            }`}
          >
            {!activeProviderId && <CheckCircle2 className="h-3.5 w-3.5 text-teal-700" />}
            Evidence-only (Zero-AI) {!activeProviderId ? '· Active' : ''}
          </button>
        </div>

        {/* Saved Provider List */}
        <div className="mt-4 space-y-2">
          {savedProviders.length === 0 ? (
            <div className="rounded-xl border border-dashed border-stone-300 bg-stone-50/70 p-4 text-center text-stone-500">
              No saved LLM providers yet. Add Ollama, LM Studio, or an API provider below — or stay in Zero-AI Evidence-Only mode.
            </div>
          ) : (
            savedProviders.map((p) => (
              <div
                key={p.id}
                className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 transition-colors ${
                  p.is_active ? 'border-teal-300 bg-teal-50/40' : 'border-stone-200 bg-stone-50/40'
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-stone-900">{p.display_name}</span>
                    <span className="rounded bg-stone-200/80 px-1.5 py-0.5 font-mono text-[10px] text-stone-700">
                      {p.provider} · {p.locality}
                    </span>
                    <ProviderStatusPill providerId={p.id} />
                    {p.has_api_key && (
                      <span className="inline-flex items-center gap-0.5 text-[10px] text-emerald-700">
                        <KeyRound className="h-3 w-3" /> Key saved
                      </span>
                    )}
                    {p.is_active && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-teal-700 px-2 py-0.5 text-[10px] font-medium text-white">
                        <Check className="h-3 w-3" /> Active Default
                      </span>
                    )}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[11px] text-stone-500">
                    <span className="truncate">{p.base_url}</span>
                    <span>Model: {p.model || '(pick in Chat)'}</span>
                  </div>
                </div>

                <div className="flex items-center gap-1.5">
                  {!p.is_active && (
                    <button
                      type="button"
                      onClick={() => activateMutation.mutate({ id: p.id })}
                      disabled={activateMutation.isPending}
                      className="rounded-lg bg-teal-700 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-teal-800"
                    >
                      Set Active
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => startEditProvider(p)}
                    className="rounded-lg border border-stone-300 bg-white p-1.5 text-stone-600 hover:bg-stone-100"
                    title="Edit provider"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (window.confirm(`Delete saved provider "${p.display_name}"?`)) {
                        deleteProviderMutation.mutate(p.id);
                      }
                    }}
                    className="rounded-lg border border-stone-300 bg-white p-1.5 text-stone-500 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
                    title="Delete provider"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        {/* Add / Edit Provider Form */}
        <div className="mt-4 rounded-xl border border-stone-200 bg-stone-50/70 p-4">
          <div className="mb-3 flex items-center justify-between">
            <span className="font-semibold text-stone-800">
              {editingId ? 'Edit Saved Provider' : 'Add LLM Provider'}
            </span>
            {editingId && (
              <button
                type="button"
                onClick={() => resetProviderForm('ollama')}
                className="inline-flex items-center gap-1 text-[11px] text-stone-500 hover:text-stone-800"
              >
                <X className="h-3.5 w-3.5" /> Cancel Edit
              </button>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-medium text-stone-700">Provider Preset</label>
              <select
                value={formType}
                onChange={(e) => {
                  const next = e.target.value as SavedLLMProvider['provider'];
                  setFormType(next);
                  const preset = PROVIDER_PRESETS[next];
                  if (!editingId) {
                    setFormName(preset.defaultName);
                    setFormBaseUrl(preset.baseUrl);
                    setFormAllowCloud(preset.allowCloud);
                  }
                }}
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              >
                {Object.entries(PROVIDER_PRESETS).map(([k, info]) => (
                  <option key={k} value={k}>
                    {info.label}
                  </option>
                ))}
              </select>
              <div className="mt-1 text-[11px] text-stone-500">{PROVIDER_PRESETS[formType].hint}</div>
            </div>

            <div>
              <label className="mb-1 block font-medium text-stone-700">Display Name</label>
              <input
                type="text"
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                placeholder="e.g. Ubuntu RTX 4070 Ollama"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
            </div>

            <div>
              <label className="mb-1 block font-medium text-stone-700">Base URL</label>
              <input
                type="text"
                value={formBaseUrl}
                onChange={(e) => setFormBaseUrl(e.target.value)}
                placeholder="http://127.0.0.1:11434/v1"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono"
              />
            </div>

            <div>
              <label className="mb-1 block font-medium text-stone-700">Default Model (optional — can also pick in Chat)</label>
              <input
                type="text"
                value={formModel}
                onChange={(e) => setFormModel(e.target.value)}
                placeholder="e.g. qwen2.5:14b, llama3.1:8b, gpt-4o-mini"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono"
              />
            </div>

            <div className="sm:col-span-2">
              <label className="mb-1 flex items-center justify-between font-medium text-stone-700">
                <span>API Key (optional for local Ollama · stored in {providersResp?.key_storage || 'OS keyring'})</span>
              </label>
              <input
                type="password"
                value={formApiKey}
                onChange={(e) => setFormApiKey(e.target.value)}
                placeholder={editingId ? 'Leave blank to keep existing saved key' : 'Enter API key if required'}
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5 font-mono"
              />
            </div>
          </div>

          <div className="mt-3 flex flex-wrap gap-4">
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={formAllowLan} onChange={(e) => setFormAllowLan(e.target.checked)} />
              Allow private LAN endpoints
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input type="checkbox" checked={formAllowCloud} onChange={(e) => setFormAllowCloud(e.target.checked)} />
              <span className="inline-flex items-center gap-1">
                <ShieldAlert className="h-3.5 w-3.5 text-amber-600" />
                Explicitly allow remote Cloud HTTPS
              </span>
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={formEnableTools}
                onChange={(e) => setFormEnableTools(e.target.checked)}
              />
              Enable bounded tool calling
            </label>
            {!editingId && (
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={formSetActive}
                  onChange={(e) => setFormSetActive(e.target.checked)}
                />
                Set as active default
              </label>
            )}
          </div>

          {(saveProviderMutation.isError || activateMutation.isError || deleteProviderMutation.isError) && (
            <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
              {((saveProviderMutation.error || activateMutation.error || deleteProviderMutation.error) as Error).message}
            </div>
          )}
          {llmNotice && (
            <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-800">
              {llmNotice}
            </div>
          )}

          <div className="mt-3 flex items-center gap-2">
            <button
              type="button"
              onClick={() => saveProviderMutation.mutate()}
              disabled={!formBaseUrl.trim() || saveProviderMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3.5 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
            >
              {editingId ? <Save className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
              {editingId ? 'Save Provider Changes' : 'Save Provider'}
            </button>
          </div>
        </div>
      </section>

      {/* 3. Monthly AI Subscriptions via Local MCP */}
      <section className="rounded-2xl border border-teal-200 bg-teal-50/30 p-5 text-xs shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-sm font-semibold text-teal-950">
              <Terminal className="h-4 w-4 text-teal-700" />
              Use Your Monthly AI Subscriptions via Local MCP (Read-Only)
            </div>
            <p className="mt-0.5 text-teal-900/80">
              Connect <strong>Claude Desktop (Pro/Max)</strong>, <strong>ChatGPT / Codex</strong>, <strong>Gemini CLI</strong>, or <strong>Antigravity</strong> directly to your local archive using your existing monthly plan — zero extra API fees.
            </p>
          </div>
          {mcpInfo && (
            <div className="flex flex-wrap gap-1">
              {mcpInfo.tools.map((t) => (
                <span key={t} className="rounded bg-white px-2 py-0.5 font-mono text-[10px] text-teal-900 ring-1 ring-teal-200">
                  {t}
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-xl border border-teal-200 bg-white p-0.5 text-xs font-medium">
            {(
              [
                ['claude', 'Claude Desktop'],
                ['gemini', 'Gemini CLI / Antigravity'],
                ['codex', 'Codex / ChatGPT'],
                ['cli', 'Direct CLI Command'],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setMcpTab(k)}
                className={`rounded-lg px-3 py-1 ${mcpTab === k ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'}`}
              >
                {lbl}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => copySnippet(mcpTab, mcpSnippetText)}
            className="inline-flex items-center gap-1 rounded-lg border border-teal-300 bg-white px-3 py-1.5 font-medium text-teal-900 hover:bg-teal-50"
          >
            {copiedKey === mcpTab ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
            {copiedKey === mcpTab ? 'Copied!' : 'Copy Config'}
          </button>
        </div>

        <pre className="mt-3 overflow-x-auto rounded-xl border border-teal-200 bg-stone-900 p-3.5 font-mono text-[11px] leading-relaxed text-stone-100">
          {mcpSnippetText || 'Loading MCP configuration...'}
        </pre>
      </section>
    </div>
  );
}
