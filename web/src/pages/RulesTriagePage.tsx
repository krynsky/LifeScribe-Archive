import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Eye, Loader2, Play, Plus, SlidersHorizontal, Sparkles, Trash2, X } from 'lucide-react';
import { api, type RulePreviewResponse } from '../api/client';
import { DomainBadge } from '../components/Badges';

export function RulesTriagePage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<'triage' | 'rules' | 'ai_queue'>('triage');
  const [selectedSuggestions, setSelectedSuggestions] = useState<string[]>([]);
  const [aiQueueNotice, setAiQueueNotice] = useState('');

  // Triage queue state
  const [triageOnlyUnclassified, setTriageOnlyUnclassified] = useState(true);
  const [triageSelected, setTriageSelected] = useState<string[]>([]);
  const [triageDomain, setTriageDomain] = useState('Knowledge');
  const [triageTags, setTriageTags] = useState('');
  const [triagePrivacy, setTriagePrivacy] = useState('');
  const [triageFeedback, setTriageFeedback] = useState('');

  // Rule builder state
  const [ruleName, setRuleName] = useState('');
  const [priority, setPriority] = useState(100);
  const [pathContains, setPathContains] = useState('');
  const [titleContains, setTitleContains] = useState('');
  const [extIn, setExtIn] = useState('');
  const [textMatches, setTextMatches] = useState('');
  const [tagPresent, setTagPresent] = useState('');
  const [condDomain, setCondDomain] = useState('');
  const [actionDomain, setActionDomain] = useState('');
  const [actionTags, setActionTags] = useState('');
  const [actionPrivacy, setActionPrivacy] = useState('');
  const [previewResult, setPreviewResult] = useState<RulePreviewResponse | null>(null);
  const [applyFeedback, setApplyFeedback] = useState('');

  const { data: status } = useQuery({ queryKey: ['system-status'], queryFn: api.getSystemStatus });
  const canonicalDomains = status?.taxonomy.domains || [];

  const { data: triageItems } = useQuery({
    queryKey: ['triage-items', triageOnlyUnclassified],
    queryFn: () =>
      api.searchItems({
        unclassified_only: triageOnlyUnclassified,
        sort: 'updated_desc',
        limit: 100,
      }),
  });

  const { data: rules = [] } = useQuery({
    queryKey: ['rules'],
    queryFn: api.listRules,
  });

  const { data: aiSuggestions = [] } = useQuery({
    queryKey: ['ai-suggestions'],
    queryFn: () => api.listAISuggestions('pending'),
  });

  const { data: llmCfg } = useQuery({
    queryKey: ['llm-config'],
    queryFn: api.getLLMConfig,
  });

  const generateAiMutation = useMutation({
    mutationFn: () => api.generateAISuggestions(10),
    onSuccess: (res) => {
      setAiQueueNotice(
        `Evaluated ${res.candidates_evaluated} item(s); queued ${res.suggestions_created} reviewable suggestion(s).`,
      );
      qc.invalidateQueries({ queryKey: ['ai-suggestions'] });
    },
  });

  const approveAiMutation = useMutation({
    mutationFn: (ids: string[]) => api.approveAISuggestions(ids),
    onSuccess: (res) => {
      setSelectedSuggestions([]);
      setAiQueueNotice(`Approved ${res.approved} suggestion(s) (${res.skipped_manual} manually locked skipped).`);
      qc.invalidateQueries();
    },
  });

  const rejectAiMutation = useMutation({
    mutationFn: (ids: string[]) => api.rejectAISuggestions(ids),
    onSuccess: (res) => {
      setSelectedSuggestions([]);
      setAiQueueNotice(`Rejected ${res.rejected} suggestion(s).`);
      qc.invalidateQueries({ queryKey: ['ai-suggestions'] });
    },
  });

  const buildRulePayload = () => {
    const conditions: Record<string, unknown> = {};
    if (pathContains.trim()) conditions.path_contains = pathContains.trim();
    if (titleContains.trim()) conditions.title_contains = titleContains.trim();
    if (extIn.trim()) {
      conditions.ext_in = extIn
        .split(',')
        .map((e) => e.trim())
        .filter(Boolean);
    }
    if (textMatches.trim()) conditions.text_matches = textMatches.trim();
    if (tagPresent.trim()) conditions.tag_present = tagPresent.trim();
    if (condDomain) conditions.domain_in = [condDomain];

    const actions: Record<string, unknown> = {};
    if (actionDomain) actions.set_domain = actionDomain;
    if (actionTags.trim()) {
      actions.add_tags = actionTags
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean);
    }
    if (actionPrivacy) actions.set_privacy_label = actionPrivacy;
    return { conditions, actions };
  };

  const bulkTriageMutation = useMutation({
    mutationFn: () =>
      api.bulkTriage({
        item_ids: triageSelected,
        domain: triageDomain || null,
        privacy_label: triagePrivacy || null,
        add_tags: triageTags
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean)
          .map((value) => ({ tag_type: 'keyword', value })),
      }),
    onSuccess: (res) => {
      setTriageFeedback(`Updated ${res.updated} item(s) with manual lock.`);
      setTriageSelected([]);
      setTriageTags('');
      qc.invalidateQueries({ queryKey: ['triage-items'] });
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
    },
  });

  const previewMutation = useMutation({
    mutationFn: () => api.previewAdhocRule(buildRulePayload().conditions),
    onSuccess: (data) => setPreviewResult(data),
  });

  const createRuleMutation = useMutation({
    mutationFn: () => {
      const { conditions, actions } = buildRulePayload();
      return api.createRule({
        name: ruleName.trim(),
        priority,
        enabled: true,
        conditions,
        actions,
      });
    },
    onSuccess: () => {
      setRuleName('');
      setPathContains('');
      setTitleContains('');
      setExtIn('');
      setTextMatches('');
      setTagPresent('');
      setCondDomain('');
      setActionDomain('');
      setActionTags('');
      setActionPrivacy('');
      setPreviewResult(null);
      qc.invalidateQueries({ queryKey: ['rules'] });
    },
  });

  const applyRuleMutation = useMutation({
    mutationFn: (ruleId: string) => api.applyRule(ruleId, true),
    onSuccess: (res) => {
      setApplyFeedback(
        `Matched ${res.matched} item(s), updated ${res.updated} (${res.skipped_manual_domain} manually locked skipped).`,
      );
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      qc.invalidateQueries({ queryKey: ['triage-items'] });
    },
  });

  const applyAllMutation = useMutation({
    mutationFn: () => api.applyAllRules(true),
    onSuccess: (res) => {
      setApplyFeedback(`Evaluated ${res.rules_evaluated} rule(s); updated ${res.total_updated} item(s).`);
      qc.invalidateQueries({ queryKey: ['items-search'] });
      qc.invalidateQueries({ queryKey: ['items-facets'] });
      qc.invalidateQueries({ queryKey: ['triage-items'] });
    },
  });

  const toggleRuleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) => api.updateRule(id, { enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rules'] }),
  });

  const deleteRuleMutation = useMutation({
    mutationFn: (id: string) => api.deleteRule(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rules'] }),
  });

  const queueItems = triageItems?.items || [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-stone-900">Classification Rules & Bulk Triage</h1>
          <p className="mt-1 text-sm text-stone-600">
            Organize mixed or legacy catch-all folders deterministically — zero LLM required. Manual assignments stay locked against re-scans.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-stone-200 bg-white p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => setTab('triage')}
            className={`rounded-lg px-3.5 py-1.5 ${tab === 'triage' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'}`}
          >
            Bulk Triage ({queueItems.length})
          </button>
          <button
            type="button"
            onClick={() => setTab('rules')}
            className={`rounded-lg px-3.5 py-1.5 ${tab === 'rules' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'}`}
          >
            Saved Rules ({rules.length})
          </button>
          <button
            type="button"
            onClick={() => setTab('ai_queue')}
            className={`rounded-lg px-3.5 py-1.5 ${tab === 'ai_queue' ? 'bg-teal-700 text-white' : 'text-stone-600 hover:bg-stone-100'}`}
          >
            AI Review Queue ({aiSuggestions.length})
          </button>
        </div>
      </div>

      {/* TAB 1: BULK TRIAGE */}
      {tab === 'triage' && (
        <section className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-100 pb-4">
            <label className="flex items-center gap-2 text-xs font-medium text-stone-700">
              <input
                type="checkbox"
                checked={triageOnlyUnclassified}
                onChange={(e) => {
                  setTriageOnlyUnclassified(e.target.checked);
                  setTriageSelected([]);
                }}
                className="rounded border-stone-300 text-teal-700"
              />
              Show only Misc & Unclassified items
            </label>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={triageDomain}
                onChange={(e) => setTriageDomain(e.target.value)}
                className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              >
                {canonicalDomains.map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
              <input
                type="text"
                value={triageTags}
                onChange={(e) => setTriageTags(e.target.value)}
                placeholder="Tags to add (comma-separated)"
                className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
              <select
                value={triagePrivacy}
                onChange={(e) => setTriagePrivacy(e.target.value)}
                className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              >
                <option value="">Keep privacy</option>
                <option value="private">private</option>
                <option value="shareable">shareable</option>
                <option value="publishable">publishable</option>
                <option value="restricted">restricted</option>
              </select>
              <button
                type="button"
                disabled={triageSelected.length === 0 || bulkTriageMutation.isPending}
                onClick={() => bulkTriageMutation.mutate()}
                className="rounded-lg bg-teal-700 px-3.5 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
              >
                Assign to {triageSelected.length} selected
              </button>
            </div>
          </div>

          {triageFeedback && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              {triageFeedback}
            </div>
          )}

          {queueItems.length === 0 ? (
            <div className="py-10 text-center text-sm text-stone-500">
              All items are classified! Uncheck the filter above to bulk-edit any items.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-stone-200 bg-stone-50 text-[11px] uppercase tracking-wider text-stone-500">
                  <tr>
                    <th className="w-8 px-3 py-2">
                      <input
                        type="checkbox"
                        checked={queueItems.length > 0 && queueItems.every((i) => triageSelected.includes(i.id))}
                        onChange={() =>
                          setTriageSelected(
                            queueItems.every((i) => triageSelected.includes(i.id)) ? [] : queueItems.map((i) => i.id),
                          )
                        }
                      />
                    </th>
                    <th className="px-3 py-2">Title & Path</th>
                    <th className="px-3 py-2">Domain</th>
                    <th className="px-3 py-2">Type</th>
                    <th className="px-3 py-2">Platform</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {queueItems.map((it) => (
                    <tr key={it.id} className="hover:bg-stone-50/70">
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          checked={triageSelected.includes(it.id)}
                          onChange={() =>
                            setTriageSelected((prev) =>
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
                        <DomainBadge domain={it.domain} source={it.domain_source} />
                      </td>
                      <td className="px-3 py-2 text-stone-600">{it.content_type}</td>
                      <td className="px-3 py-2 text-stone-500">{it.source_platform}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* TAB 2: SAVED CLASSIFICATION RULES */}
      {tab === 'rules' && (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Rule Builder */}
          <section className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-xs lg:col-span-5">
            <div className="flex items-center gap-2 text-sm font-semibold text-stone-900">
              <SlidersHorizontal className="h-4 w-4 text-teal-700" />
              Create Classification Rule
            </div>

            <div className="grid gap-3 text-xs sm:grid-cols-3">
              <div className="sm:col-span-2">
                <label className="mb-1 block font-medium text-stone-700">Rule Name</label>
                <input
                  type="text"
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  placeholder="e.g. Kaiser Medical PDFs"
                  className="w-full rounded-lg border border-stone-300 px-3 py-1.5 focus:border-teal-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-stone-700">Priority</label>
                <input
                  type="number"
                  value={priority}
                  onChange={(e) => setPriority(Number(e.target.value))}
                  className="w-full rounded-lg border border-stone-300 px-3 py-1.5 focus:border-teal-600 focus:outline-none"
                />
              </div>
            </div>

            <div className="space-y-2.5 rounded-xl border border-stone-200 bg-stone-50/60 p-3.5 text-xs">
              <div className="font-semibold text-stone-800">Conditions (all specified must match)</div>
              <input
                type="text"
                value={pathContains}
                onChange={(e) => setPathContains(e.target.value)}
                placeholder="Path contains (e.g. Kaiser, Dell 400sc)"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                value={titleContains}
                onChange={(e) => setTitleContains(e.target.value)}
                placeholder="Title contains"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                value={extIn}
                onChange={(e) => setExtIn(e.target.value)}
                placeholder="Extensions (comma-separated, e.g. .pdf, .docx)"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                value={textMatches}
                onChange={(e) => setTextMatches(e.target.value)}
                placeholder="Text matches (regex or phrase)"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  value={tagPresent}
                  onChange={(e) => setTagPresent(e.target.value)}
                  placeholder="Tag present"
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
                />
                <select
                  value={condDomain}
                  onChange={(e) => setCondDomain(e.target.value)}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
                >
                  <option value="">Any current domain</option>
                  {canonicalDomains.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
            </div>

            <div className="space-y-2.5 rounded-xl border border-teal-200 bg-teal-50/40 p-3.5 text-xs">
              <div className="font-semibold text-teal-950">Actions</div>
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={actionDomain}
                  onChange={(e) => setActionDomain(e.target.value)}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
                >
                  <option value="">Set domain...</option>
                  {canonicalDomains.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
                <select
                  value={actionPrivacy}
                  onChange={(e) => setActionPrivacy(e.target.value)}
                  className="rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
                >
                  <option value="">Set privacy...</option>
                  <option value="private">private</option>
                  <option value="shareable">shareable</option>
                  <option value="publishable">publishable</option>
                  <option value="restricted">restricted</option>
                </select>
              </div>
              <input
                type="text"
                value={actionTags}
                onChange={(e) => setActionTags(e.target.value)}
                placeholder="Add tags (comma-separated, e.g. medical, lab-report)"
                className="w-full rounded-lg border border-stone-300 bg-white px-2.5 py-1.5"
              />
            </div>

            {(previewMutation.isError || createRuleMutation.isError) && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                {((previewMutation.error || createRuleMutation.error) as Error).message}
              </div>
            )}

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => previewMutation.mutate()}
                disabled={previewMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50"
              >
                <Eye className="h-3.5 w-3.5" /> Preview Matches
              </button>
              <button
                type="button"
                onClick={() => createRuleMutation.mutate()}
                disabled={createRuleMutation.isPending || !ruleName.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" /> Save Rule
              </button>
            </div>

            {previewResult && (
              <div className="rounded-xl border border-stone-200 bg-stone-50 p-3 text-xs">
                <div className="font-semibold text-stone-800">
                  Preview: {previewResult.match_count} matching item(s)
                  {previewResult.manual_locked_count > 0 && (
                    <span className="ml-1 font-normal text-stone-500">
                      ({previewResult.manual_locked_count} manually locked)
                    </span>
                  )}
                </div>
                <ul className="mt-2 max-h-36 space-y-1 overflow-y-auto text-[11px] text-stone-600">
                  {previewResult.samples.map((s) => (
                    <li key={s.id} className="truncate">
                      <strong>{s.title}</strong> ({s.domain}) — <span className="font-mono text-stone-400">{s.canonical_path}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* Saved Rules List */}
          <section className="space-y-3 lg:col-span-7">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-stone-900">Saved Auto-Classification Rules</h2>
              <button
                type="button"
                onClick={() => applyAllMutation.mutate()}
                disabled={rules.length === 0 || applyAllMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-40"
              >
                <Sparkles className="h-3.5 w-3.5" /> Apply All Enabled Rules
              </button>
            </div>

            {applyFeedback && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs text-emerald-800">
                {applyFeedback}
              </div>
            )}

            {rules.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center text-sm text-stone-500">
                No saved classification rules yet. Build one on the left to automatically organize future imports and retroactive items.
              </div>
            ) : (
              rules.map((rule) => (
                <div key={rule.id} className="rounded-2xl border border-stone-200 bg-white p-4 text-xs shadow-xs">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-stone-900">{rule.name}</span>
                        <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                          priority {rule.priority}
                        </span>
                        <button
                          type="button"
                          onClick={() => toggleRuleMutation.mutate({ id: rule.id, enabled: !rule.enabled })}
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            rule.enabled ? 'bg-emerald-50 text-emerald-700' : 'bg-stone-100 text-stone-500'
                          }`}
                        >
                          {rule.enabled ? 'Enabled' : 'Disabled'}
                        </button>
                      </div>
                      <div className="mt-2 font-mono text-[11px] text-stone-600">
                        IF {JSON.stringify(rule.conditions)}
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-teal-800">
                        THEN {JSON.stringify(rule.actions)}
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => applyRuleMutation.mutate(rule.id)}
                        disabled={applyRuleMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-lg border border-teal-300 bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-900 hover:bg-teal-100"
                      >
                        <Play className="h-3 w-3" /> Apply Now
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteRuleMutation.mutate(rule.id)}
                        className="rounded-lg p-1.5 text-stone-400 hover:bg-rose-50 hover:text-rose-700"
                        title="Delete rule"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                </div>
              ))
            )}
          </section>
        </div>
      )}

      {/* TAB 3: OPTIONAL AI SUGGESTION REVIEW QUEUE */}
      {tab === 'ai_queue' && (
        <section className="space-y-4 rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-100 pb-4">
            <div>
              <div className="text-sm font-semibold text-stone-900">
                Optional AI Classification Review Queue
              </div>
              <p className="text-xs text-stone-500">
                On-demand suggestions for Misc/Unclassified items. Suggestions never mutate your data until you explicitly approve them.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <button
                type="button"
                disabled={llmCfg?.provider === 'none' || generateAiMutation.isPending}
                onClick={() => generateAiMutation.mutate()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-700 px-3.5 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
              >
                {generateAiMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                Generate Suggestions (Up to 10)
              </button>
              {selectedSuggestions.length > 0 && (
                <>
                  <button
                    type="button"
                    onClick={() => approveAiMutation.mutate(selectedSuggestions)}
                    disabled={approveAiMutation.isPending}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-3 py-1.5 font-medium text-white hover:bg-emerald-800"
                  >
                    <Check className="h-3.5 w-3.5" /> Approve ({selectedSuggestions.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => rejectAiMutation.mutate(selectedSuggestions)}
                    disabled={rejectAiMutation.isPending}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-300 bg-white px-3 py-1.5 font-medium text-rose-700 hover:bg-rose-50"
                  >
                    <X className="h-3.5 w-3.5" /> Reject ({selectedSuggestions.length})
                  </button>
                </>
              )}
            </div>
          </div>

          {llmCfg?.provider === 'none' && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
              No LLM provider is configured. Configure local Ollama, LM Studio, or an opt-in cloud model under{' '}
              <Link to="/settings" className="font-semibold underline">
                Settings → AI, Embeddings & MCP
              </Link>{' '}
              to enable optional AI triage suggestions.
            </div>
          )}

          {generateAiMutation.isError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs text-rose-800">
              {(generateAiMutation.error as Error).message}
            </div>
          )}
          {aiQueueNotice && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs text-emerald-800">
              {aiQueueNotice}
            </div>
          )}

          {aiSuggestions.length === 0 ? (
            <div className="py-10 text-center text-sm text-stone-500">
              No pending AI suggestions. Click <strong>Generate Suggestions</strong> when an LLM provider is configured.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-stone-200 bg-stone-50 text-[11px] uppercase text-stone-500">
                  <tr>
                    <th className="w-8 px-3 py-2">
                      <input
                        type="checkbox"
                        checked={aiSuggestions.length > 0 && aiSuggestions.every((s) => selectedSuggestions.includes(s.id))}
                        onChange={() =>
                          setSelectedSuggestions(
                            aiSuggestions.every((s) => selectedSuggestions.includes(s.id))
                              ? []
                              : aiSuggestions.map((s) => s.id),
                          )
                        }
                      />
                    </th>
                    <th className="px-3 py-2">Item</th>
                    <th className="px-3 py-2">Proposed Classification</th>
                    <th className="px-3 py-2">Rationale</th>
                    <th className="px-3 py-2 text-right">Review</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {aiSuggestions.map((sug) => (
                    <tr key={sug.id} className="hover:bg-stone-50/70">
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          checked={selectedSuggestions.includes(sug.id)}
                          onChange={() =>
                            setSelectedSuggestions((prev) =>
                              prev.includes(sug.id) ? prev.filter((x) => x !== sug.id) : [...prev, sug.id],
                            )
                          }
                        />
                      </td>
                      <td className="max-w-xs px-3 py-2">
                        <div className="truncate font-medium text-stone-900">{sug.title}</div>
                        <div className="truncate font-mono text-[10px] text-stone-400">{sug.canonical_path}</div>
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <DomainBadge domain={sug.suggested_domain || sug.current_domain} source="llm_suggested" />
                          {sug.suggested_content_type && (
                            <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] text-stone-700">
                              {sug.suggested_content_type}
                            </span>
                          )}
                          {sug.suggested_date && (
                            <span className="font-mono text-[10px] text-teal-800">{sug.suggested_date}</span>
                          )}
                        </div>
                        {sug.suggested_tags.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {sug.suggested_tags.map((t) => (
                              <span key={t} className="rounded-full bg-teal-50 px-1.5 py-0.5 text-[10px] text-teal-800">
                                +{t}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="max-w-sm px-3 py-2 text-stone-600">{sug.rationale || '—'}</td>
                      <td className="px-3 py-2 text-right">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => approveAiMutation.mutate([sug.id])}
                            className="rounded-lg bg-emerald-50 px-2 py-1 font-medium text-emerald-800 hover:bg-emerald-100"
                          >
                            Approve
                          </button>
                          <button
                            type="button"
                            onClick={() => rejectAiMutation.mutate([sug.id])}
                            className="rounded-lg bg-rose-50 px-2 py-1 font-medium text-rose-700 hover:bg-rose-100"
                          >
                            Reject
                          </button>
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
    </div>
  );
}
