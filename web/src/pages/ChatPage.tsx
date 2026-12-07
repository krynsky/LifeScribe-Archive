import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Bot,
  Brain,
  Cpu,
  FileText,
  MessageSquarePlus,
  Send,
  Settings,
  Square,
  Trash2,
  Wrench,
} from 'lucide-react';
import {
  api,
  buildExplorerUrl,
  streamChatMessage,
  type ChatCitation,
  type ChatMessageRecord,
} from '../api/client';

interface LiveTurn {
  userContent: string;
  assistantContent: string;
  reasoning: string;
  toolCalls: { step: number; tool: string; arguments: Record<string, unknown>; sources_added: number }[];
  retrievedSources: ChatCitation[];
  citations: ChatCitation[];
  warning: string;
}

export function ChatPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [domainFilter, setDomainFilter] = useState('');
  const [selectedProviderId, setSelectedProviderId] = useState<string>('__default__');
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [streaming, setStreaming] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [liveTurn, setLiveTurn] = useState<LiveTurn | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const { data: llmCfg } = useQuery({ queryKey: ['llm-config'], queryFn: api.getLLMConfig });
  const { data: providersResp } = useQuery({ queryKey: ['llm-providers'], queryFn: api.listLLMProviders });
  const savedProviders = providersResp?.providers || [];

  const effectiveProviderId =
    selectedProviderId === '__default__' ? providersResp?.active_provider_id || 'none' : selectedProviderId;

  const { data: probedModels } = useQuery({
    queryKey: ['llm-provider-models', effectiveProviderId],
    queryFn: () => api.probeLLMProviderModels(effectiveProviderId),
    enabled: Boolean(effectiveProviderId && effectiveProviderId !== 'none'),
    staleTime: 30000,
    retry: false,
  });

  const activeSavedProvider = savedProviders.find((p) => p.id === effectiveProviderId) || null;

  useEffect(() => {
    if (effectiveProviderId === 'none') {
      setSelectedModel('');
      return;
    }
    const defaultM = activeSavedProvider?.model || llmCfg?.model || '';
    setSelectedModel(defaultM);
  }, [effectiveProviderId, activeSavedProvider?.model, llmCfg?.model]);

  const { data: facets } = useQuery({ queryKey: ['items-facets'], queryFn: api.getFacets });
  const { data: sessions = [] } = useQuery({ queryKey: ['chat-sessions'], queryFn: api.listChatSessions });
  const { data: sessionDetail } = useQuery({
    queryKey: ['chat-session', activeSessionId],
    queryFn: () => api.getChatSession(activeSessionId!),
    enabled: Boolean(activeSessionId) && !streaming,
  });

  const deleteMutation = useMutation({
    mutationFn: (sid: string) => api.deleteChatSession(sid),
    onSuccess: (_res, sid) => {
      if (activeSessionId === sid) setActiveSessionId(null);
      qc.invalidateQueries({ queryKey: ['chat-sessions'] });
    },
  });

  const handleSend = async () => {
    const msg = input.trim();
    if (!msg || streaming) return;

    setInput('');
    setStreamError(null);
    setStreaming(true);
    setLiveTurn({
      userContent: msg,
      assistantContent: '',
      reasoning: '',
      toolCalls: [],
      retrievedSources: [],
      citations: [],
      warning: '',
    });

    const controller = new AbortController();
    abortRef.current = controller;
    let resolvedSessionId = activeSessionId;

    try {
      await streamChatMessage(
        {
          message: msg,
          session_id: activeSessionId,
          filters: domainFilter ? { domain: domainFilter } : {},
          provider_id: selectedProviderId === '__default__' ? null : selectedProviderId,
          model: effectiveProviderId === 'none' ? null : selectedModel.trim() || null,
        },
        {
          onSession: (s) => {
            resolvedSessionId = s.session_id;
            setActiveSessionId(s.session_id);
          },
          onToolCall: (tc) => {
            setLiveTurn((prev) => (prev ? { ...prev, toolCalls: [...prev.toolCalls, tc] } : prev));
          },
          onRetrieval: (ret) => {
            setLiveTurn((prev) => (prev ? { ...prev, retrievedSources: ret.sources || [] } : prev));
          },
          onReasoning: (delta) => {
            setLiveTurn((prev) => (prev ? { ...prev, reasoning: prev.reasoning + delta } : prev));
          },
          onChunk: (delta) => {
            setLiveTurn((prev) => (prev ? { ...prev, assistantContent: prev.assistantContent + delta } : prev));
          },
          onCitations: (c) => {
            setLiveTurn((prev) => (prev ? { ...prev, citations: c.citations || [], warning: c.warning || '' } : prev));
          },
          onDone: () => {
            qc.invalidateQueries({ queryKey: ['chat-sessions'] });
          },
          onError: (detail) => {
            setStreamError(detail);
          },
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setStreamError((err as Error).message);
      }
    } finally {
      if (resolvedSessionId) {
        try {
          await qc.fetchQuery({
            queryKey: ['chat-session', resolvedSessionId],
            queryFn: () => api.getChatSession(resolvedSessionId!),
            staleTime: 0,
          });
        } catch {
          // ignore refetch error; liveTurn/error banner handles display
        }
      }
      qc.invalidateQueries({ queryKey: ['chat-sessions'] });
      setStreaming(false);
      setLiveTurn(null);
      abortRef.current = null;
    }
  };

  const messages: ChatMessageRecord[] = sessionDetail?.messages || [];

  return (
    <div className="grid gap-5 lg:grid-cols-12">
      {/* Sessions Sidebar */}
      <aside className="space-y-3 lg:col-span-3">
        <div className="rounded-2xl border border-stone-200 bg-white p-3.5 shadow-xs">
          <button
            type="button"
            onClick={() => {
              setActiveSessionId(null);
              setLiveTurn(null);
              setStreamError(null);
            }}
            className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-teal-700 px-3 py-2 text-xs font-medium text-white hover:bg-teal-800"
          >
            <MessageSquarePlus className="h-4 w-4" />
            New Chat Session
          </button>

          <div className="mt-3 rounded-xl border border-stone-200 bg-stone-50 p-2.5 text-[11px]">
            <div className="flex items-center justify-between text-stone-600">
              <span className="font-medium">Model Provider</span>
              <Link to="/settings" className="inline-flex items-center gap-0.5 text-teal-700 hover:underline">
                <Settings className="h-3 w-3" /> Configure
              </Link>
            </div>
            <div className="mt-1 font-mono font-semibold text-stone-900">
              {effectiveProviderId === 'none'
                ? 'Evidence-only (Zero-AI)'
                : `${activeSavedProvider?.display_name || llmCfg?.provider || '—'} · ${selectedModel || activeSavedProvider?.model || '(select model)'}`}
            </div>
          </div>

          <div className="mt-3 max-h-[420px] space-y-1 overflow-y-auto">
            {sessions.length === 0 ? (
              <div className="py-6 text-center text-xs text-stone-400">No chat history yet.</div>
            ) : (
              sessions.map((s) => (
                <div
                  key={s.id}
                  className={`group flex items-center justify-between rounded-xl px-2.5 py-2 text-xs transition-colors ${
                    activeSessionId === s.id
                      ? 'bg-teal-50 text-teal-950 ring-1 ring-teal-200'
                      : 'text-stone-700 hover:bg-stone-100'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => setActiveSessionId(s.id)}
                    className="min-w-0 flex-1 text-left"
                  >
                    <div className="truncate font-medium">{s.title}</div>
                    <div className="text-[10px] text-stone-400">{s.message_count} messages</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => deleteMutation.mutate(s.id)}
                    className="rounded p-1 text-stone-400 opacity-0 hover:bg-rose-50 hover:text-rose-700 group-hover:opacity-100"
                    title="Delete session"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      </aside>

      {/* Chat Thread & Composer */}
      <section className="flex min-h-[600px] flex-col rounded-2xl border border-stone-200 bg-white shadow-xs lg:col-span-9">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 px-5 py-3.5">
          <div>
            <h1 className="flex items-center gap-2 text-base font-semibold text-stone-900">
              <Bot className="h-4 w-4 text-teal-700" />
              Archive Chat (Grounded RAG & Tool Calling)
            </h1>
            <p className="text-xs text-stone-500">
              Uses hybrid FTS5 + semantic vectors with verified <code className="font-mono">[S1]</code> citations. Works in evidence-only mode when no LLM is configured.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* In-Chat Model Switcher Pill */}
            <div className="inline-flex flex-wrap items-center gap-1.5 rounded-xl border border-stone-200 bg-stone-50 px-2.5 py-1 text-xs">
              <Cpu className="h-3.5 w-3.5 text-teal-700" />
              <select
                value={selectedProviderId === '__default__' ? effectiveProviderId : selectedProviderId}
                onChange={(e) => setSelectedProviderId(e.target.value)}
                aria-label="Select LLM provider for chat"
                className="bg-transparent font-medium text-stone-800 focus:outline-none"
              >
                <option value="none">Evidence-only (Zero-AI)</option>
                {savedProviders.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.display_name} ({p.locality})
                  </option>
                ))}
              </select>

              {effectiveProviderId !== 'none' && (
                <>
                  <span className="text-stone-300">/</span>
                  {probedModels?.models && probedModels.models.length > 0 ? (
                    <select
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      aria-label="Select chat model"
                      className="max-w-[180px] bg-transparent font-mono text-[11px] text-stone-700 focus:outline-none"
                    >
                      {!probedModels.models.includes(selectedModel) && selectedModel && (
                        <option value={selectedModel}>{selectedModel}</option>
                      )}
                      {probedModels.models.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      placeholder="model name"
                      aria-label="Chat model name"
                      className="w-32 bg-transparent font-mono text-[11px] text-stone-700 focus:outline-none"
                    />
                  )}
                  <span
                    className={`h-2 w-2 rounded-full ${probedModels?.online ? 'bg-emerald-500' : 'bg-stone-300'}`}
                    title={
                      probedModels?.online
                        ? `Online (${probedModels.models.length} models)`
                        : probedModels?.error || 'Checking status…'
                    }
                  />
                </>
              )}
            </div>

            <select
              value={domainFilter}
              onChange={(e) => setDomainFilter(e.target.value)}
              className="rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 text-xs text-stone-700"
              aria-label="Scope chat to Life Domain"
            >
              <option value="">Scope: All Domains</option>
              {(facets?.domains || []).map((d) => (
                <option key={String(d.value)} value={String(d.value)}>
                  Domain: {String(d.value)}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {messages.length === 0 && !liveTurn && (
            <div className="mx-auto max-w-lg py-12 text-center">
              <div className="text-sm font-semibold text-stone-900">Ask questions about your indexed life archive</div>
              <p className="mt-1 text-xs text-stone-500">
                Try asking about trips, health records, old blog posts, emails, or transcripts. Want to use your existing Claude Pro, ChatGPT, or Gemini subscription instead? Grab the Local MCP config under{' '}
                <Link to="/settings" className="font-medium text-teal-700 underline">
                  Settings → AI, Embeddings & MCP
                </Link>
                .
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-2 text-xs">
                {[
                  'What places did I visit in 2023?',
                  'Summarize my Health records and lab results',
                  'What blog posts did I write about hiking or poetry?',
                ].map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => setInput(prompt)}
                    className="rounded-xl border border-stone-200 bg-stone-50 px-3 py-1.5 text-stone-700 hover:border-teal-300 hover:bg-teal-50/40"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => (
            <MessageBubble key={m.id} msg={m} onInspect={(id) => navigate(buildExplorerUrl({ inspect: id }))} />
          ))}

          {/* Live streaming turn */}
          {liveTurn && (
            <>
              <div className="flex justify-end">
                <div className="max-w-2xl rounded-2xl bg-teal-700 px-4 py-2.5 text-sm text-white">
                  {liveTurn.userContent}
                </div>
              </div>
              <div className="max-w-3xl space-y-2.5 rounded-2xl border border-stone-200 bg-stone-50/60 p-4 text-sm">
                {liveTurn.toolCalls.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {liveTurn.toolCalls.map((tc, i) => (
                      <span
                        key={i}
                        className="inline-flex items-center gap-1 rounded-lg border border-teal-200 bg-teal-50 px-2 py-0.5 font-mono text-[11px] text-teal-900"
                      >
                        <Wrench className="h-3 w-3" />
                        {tc.tool}({JSON.stringify(tc.arguments).slice(0, 60)})
                      </span>
                    ))}
                  </div>
                )}

                {liveTurn.reasoning && (
                  <details open className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs text-stone-600">
                    <summary className="flex cursor-pointer items-center gap-1.5 font-medium text-stone-700">
                      <Brain className="h-3.5 w-3.5 text-violet-600" />
                      Model Reasoning
                    </summary>
                    <pre className="mt-2 whitespace-pre-wrap font-sans text-xs leading-relaxed text-stone-500">
                      {liveTurn.reasoning}
                    </pre>
                  </details>
                )}

                <div className="whitespace-pre-wrap leading-relaxed text-stone-800">
                  {liveTurn.assistantContent || (streaming ? 'Searching archive & composing grounded answer...' : '')}
                </div>

                {(liveTurn.citations.length > 0 || liveTurn.retrievedSources.length > 0) && (
                  <CitationStrip
                    citations={liveTurn.citations.length > 0 ? liveTurn.citations : liveTurn.retrievedSources}
                    onInspect={(id) => navigate(buildExplorerUrl({ inspect: id }))}
                  />
                )}
              </div>
            </>
          )}

          {streamError && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{streamError}</span>
            </div>
          )}
        </div>

        {/* Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
          className="flex items-center gap-2 border-t border-stone-200 p-3.5"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask a question grounded in your archive..."
            disabled={streaming}
            className="flex-1 rounded-xl border border-stone-300 bg-stone-50/50 px-3.5 py-2.5 text-sm focus:border-teal-600 focus:bg-white focus:outline-none disabled:opacity-60"
          />
          {streaming ? (
            <button
              type="button"
              onClick={() => abortRef.current?.abort()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2.5 text-xs font-medium text-white hover:bg-rose-700"
            >
              <Square className="h-3.5 w-3.5" /> Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-teal-700 px-4 py-2.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" /> Send
            </button>
          )}
        </form>
      </section>
    </div>
  );
}

function MessageBubble({ msg, onInspect }: { msg: ChatMessageRecord; onInspect: (itemId: string) => void }) {
  if (msg.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-2xl rounded-2xl bg-teal-700 px-4 py-2.5 text-sm text-white">{msg.content}</div>
      </div>
    );
  }
  return (
    <div className="max-w-3xl space-y-2.5 rounded-2xl border border-stone-200 bg-stone-50/60 p-4 text-sm">
      {msg.tool_calls && msg.tool_calls.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {msg.tool_calls.map((tc, i) => (
            <span
              key={i}
              className="inline-flex items-center gap-1 rounded-lg border border-teal-200 bg-teal-50 px-2 py-0.5 font-mono text-[11px] text-teal-900"
            >
              <Wrench className="h-3 w-3" />
              {tc.tool}
            </span>
          ))}
        </div>
      )}

      {msg.reasoning_content && (
        <details className="rounded-xl border border-stone-200 bg-white px-3 py-2 text-xs text-stone-600">
          <summary className="flex cursor-pointer items-center gap-1.5 font-medium text-stone-700">
            <Brain className="h-3.5 w-3.5 text-violet-600" />
            Reasoning Trace
          </summary>
          <pre className="mt-2 whitespace-pre-wrap font-sans text-xs leading-relaxed text-stone-500">
            {msg.reasoning_content}
          </pre>
        </details>
      )}

      <div className="whitespace-pre-wrap leading-relaxed text-stone-800">{msg.content}</div>

      {msg.citations && msg.citations.length > 0 && (
        <CitationStrip citations={msg.citations} onInspect={onInspect} />
      )}
    </div>
  );
}

function CitationStrip({ citations, onInspect }: { citations: ChatCitation[]; onInspect: (id: string) => void }) {
  return (
    <div className="border-t border-stone-200 pt-2.5">
      <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-stone-400">
        Cited Sources ({citations.length})
      </div>
      <div className="grid gap-1.5 sm:grid-cols-2">
        {citations.map((c, idx) => (
          <button
            key={`${c.marker}-${idx}`}
            type="button"
            disabled={!c.item_id}
            onClick={() => c.item_id && onInspect(c.item_id)}
            className="flex items-start gap-2 rounded-xl border border-stone-200 bg-white p-2 text-left text-xs transition-colors hover:border-teal-300 hover:bg-teal-50/40 disabled:opacity-60"
          >
            <span className="shrink-0 rounded bg-teal-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-teal-900">
              [{c.marker}]
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1 font-medium text-stone-900">
                <FileText className="h-3 w-3 shrink-0 text-stone-400" />
                <span className="truncate">{c.title}</span>
              </div>
              <div className="truncate text-[10px] text-stone-500">
                {c.locator} {c.primary_date ? `· ${c.primary_date.slice(0, 10)}` : ''}
              </div>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
