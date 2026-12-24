"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, Plus, RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import { PoisonCompareCard } from "@/components/PoisonCompareCard";
import { WaterfallBar } from "@/components/WaterfallBar";
import {
  bumpKbVersion,
  createEntry,
  deleteEntry,
  fetchEntries,
  fetchScenarios,
  fetchState,
  resetWorkspace,
  runLookup,
} from "@/lib/api";
import type {
  CacheEntryItem,
  LookupResponse,
  ScenarioItem,
  WorkspaceStateResponse,
} from "@/lib/types";

export default function ComparatorPage() {
  const [state, setState] = useState<WorkspaceStateResponse | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioItem[]>([]);
  const [entries, setEntries] = useState<CacheEntryItem[]>([]);
  const [query, setQuery] = useState("Cancel order #ORD-202 status and rules");
  const [tenantId, setTenantId] = useState("tenant_acme");
  const [presetId, setPresetId] = useState("sonnet-4");
  const [naiveThreshold, setNaiveThreshold] = useState(0.9);
  const [guardedThreshold, setGuardedThreshold] = useState(0.92);
  const [prefixAligned, setPrefixAligned] = useState(true);

  const [lookupResult, setLookupResult] = useState<LookupResponse | null>(null);
  const [waterfallMode, setWaterfallMode] = useState<"guarded" | "naive">("guarded");
  const [loading, setLoading] = useState(false);
  const [bootstrapping, setBootstrapping] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [showAddForm, setShowAddForm] = useState(false);
  const [newQuery, setNewQuery] = useState("");
  const [newResponse, setNewResponse] = useState("");
  const [newTenant, setNewTenant] = useState("tenant_acme");
  const [newTtl, setNewTtl] = useState(3600);
  const [savingEntry, setSavingEntry] = useState(false);
  const [entryTenantFilter, setEntryTenantFilter] = useState("all");
  const [entryStatusFilter, setEntryStatusFilter] = useState<"all" | "active" | "stale" | "expired">("all");

  const refreshMetadata = useCallback(async () => {
    const [st, sc, ent] = await Promise.all([
      fetchState(),
      fetchScenarios(),
      fetchEntries(),
    ]);
    setState(st);
    setScenarios(sc);
    setEntries(ent);
    return st;
  }, []);

  const executeLookup = useCallback(
    async (opts?: {
      q?: string;
      tenant?: string;
      nTh?: number;
      gTh?: number;
      preset?: string;
      aligned?: boolean;
    }) => {
      const targetQuery = (opts?.q ?? query).trim();
      if (!targetQuery) {
        setError("Enter a query before running lookup.");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const res = await runLookup({
          query: targetQuery,
          tenant_id: opts?.tenant ?? tenantId,
          naive_threshold: opts?.nTh ?? naiveThreshold,
          guarded_threshold: opts?.gTh ?? guardedThreshold,
          preset_id: opts?.preset ?? presetId,
          prefix_aligned: opts?.aligned ?? prefixAligned,
        });
        setLookupResult(res);
        const st = await fetchState();
        setState(st);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Lookup failed.");
      } finally {
        setLoading(false);
      }
    },
    [guardedThreshold, naiveThreshold, prefixAligned, presetId, query, tenantId],
  );

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        await refreshMetadata();
        if (!active) return;
        const initial = await runLookup({
          query: "Cancel order #ORD-202 status and rules",
          tenant_id: "tenant_acme",
          naive_threshold: 0.9,
          guarded_threshold: 0.92,
          preset_id: "sonnet-4",
          prefix_aligned: true,
        });
        if (!active) return;
        setLookupResult(initial);
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to initialize workspace.");
      } finally {
        if (active) setBootstrapping(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [refreshMetadata]);

  const handleScenarioClick = async (sc: ScenarioItem) => {
    setQuery(sc.query);
    setTenantId(sc.tenant_id);
    setNotice(null);
    await executeLookup({ q: sc.query, tenant: sc.tenant_id });
  };

  const handleBumpKb = async () => {
    setError(null);
    setNotice(null);
    try {
      const res = await bumpKbVersion();
      await refreshMetadata();
      setNotice(`Published KB v${res.kb_version}. Previous cached entries are now invalidated in Guarded mode.`);
      await executeLookup();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to bump KB version.");
    }
  };

  const handleReset = async () => {
    setError(null);
    setNotice(null);
    try {
      await resetWorkspace();
      await refreshMetadata();
      setNotice("Workspace reset to seeded KB v1 baseline.");
      await executeLookup();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset workspace.");
    }
  };

  const handleCreateEntry = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingEntry(true);
    setError(null);
    setNotice(null);
    try {
      await createEntry({
        tenant_id: newTenant,
        query: newQuery.trim(),
        response: newResponse.trim(),
        ttl_seconds: newTtl,
      });
      setNewQuery("");
      setNewResponse("");
      setShowAddForm(false);
      await refreshMetadata();
      setNotice("Added custom entry to active KB version.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save cache entry.");
    } finally {
      setSavingEntry(false);
    }
  };

  const handleDeleteEntry = async (id: string) => {
    setError(null);
    try {
      await deleteEntry(id);
      await refreshMetadata();
      setNotice("Removed cache entry.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete entry.");
    }
  };

  const activeOutcome =
    lookupResult && (waterfallMode === "guarded" ? lookupResult.guarded : lookupResult.naive);

  const filteredEntries = entries.filter((entry) => {
    if (entryTenantFilter !== "all" && entry.tenant_id !== entryTenantFilter) {
      return false;
    }
    const stale = state ? entry.kb_version !== state.kb_version : false;
    if (entryStatusFilter === "expired") return entry.is_expired;
    if (entryStatusFilter === "stale") return !entry.is_expired && stale;
    if (entryStatusFilter === "active") return !entry.is_expired && !stale;
    return true;
  });

  return (
    <div className="space-y-6">
      {/* Header & Workspace Actions */}
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#E6EDF3] sm:text-3xl">
            Four-layer cache comparator
          </h1>
          <p className="mt-1.5 text-sm leading-relaxed text-[#9BA3AF]">
            Compare a Naive semantic cache against an Entity, Year, Action, Tenant, and KB-Version guarded cache alongside live latency waterfalls.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {state && (
            <span className="btn-nowrap rounded border border-[#30363D] bg-[#161B22] px-2.5 py-1.5 font-mono-num text-xs text-[#E6EDF3]">
              KB v{state.kb_version}
            </span>
          )}
          {state && (
            <span className="btn-nowrap rounded border border-[#30363D] bg-[#161B22] px-2.5 py-1.5 font-mono-num text-xs text-[#9BA3AF]">
              {state.active_entry_count} active / {state.entry_count} total
            </span>
          )}
          {state && state.embedding_cache_count !== null && (
            <span className="btn-nowrap rounded border border-[#30363D] bg-[#161B22] px-2.5 py-1.5 font-mono-num text-xs text-[#38BDF8]">
              L3 {state.embedding_cache_count} vecs
            </span>
          )}
          <button
            type="button"
            onClick={handleBumpKb}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#38BDF8]/50 bg-[#1F2937] px-3 py-1.5 text-xs font-medium text-[#38BDF8] transition-colors hover:bg-[#38BDF8]/15"
          >
            <RefreshCw className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Publish KB v{state ? state.kb_version + 1 : 2}</span>
          </button>
          <button
            type="button"
            onClick={handleReset}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#161B22] px-3 py-1.5 text-xs font-medium text-[#E6EDF3] transition-colors hover:bg-[#1F2937]"
          >
            <RotateCcw className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Reset</span>
          </button>
        </div>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-[#F85149]/50 bg-[#F85149]/10 px-3.5 py-2.5 text-sm text-[#F85149]"
        >
          {error}
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="rounded-md border border-[#22C55E]/40 bg-[#22C55E]/10 px-3.5 py-2.5 text-sm text-[#22C55E]"
        >
          {notice}
        </div>
      )}

      {/* Scenario Quick Triggers */}
      {scenarios.length > 0 && (
        <section aria-label="Adversarial and safe scenarios" className="flex flex-wrap gap-2">
          {scenarios.map((sc) => {
            const isTrap = sc.kind.startsWith("trap_");
            const active = query === sc.query && tenantId === sc.tenant_id;
            return (
              <button
                key={sc.id}
                type="button"
                onClick={() => handleScenarioClick(sc)}
                title={sc.description}
                className={`btn-nowrap cursor-pointer rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "border-[#38BDF8] bg-[#1F2937] text-[#E6EDF3]"
                    : isTrap
                      ? "border-[#30363D] bg-[#161B22] text-[#F85149] hover:border-[#F85149]/50"
                      : "border-[#30363D] bg-[#161B22] text-[#22C55E] hover:border-[#22C55E]/50"
                }`}
              >
                {sc.title}
              </button>
            );
          })}
        </section>
      )}

      {/* Query Control Panel */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void executeLookup();
        }}
        className="panel-surface rounded-lg p-4"
      >
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <label htmlFor="query-input" className="mb-1 block text-xs font-medium text-[#9BA3AF]">
              Incoming query
            </label>
            <input
              id="query-input"
              type="text"
              maxLength={500}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask about an order, refund policy year, invoice, or tenant rule"
              className="input-field w-full rounded-md px-3 py-2 text-sm"
            />
          </div>

          <div className="lg:col-span-2">
            <label htmlFor="tenant-select" className="mb-1 block text-xs font-medium text-[#9BA3AF]">
              Tenant
            </label>
            <select
              id="tenant-select"
              value={tenantId}
              onChange={(e) => setTenantId(e.target.value)}
              className="input-field w-full rounded-md px-2.5 py-2 text-sm"
            >
              {(state?.tenants ?? ["tenant_acme", "tenant_globex"]).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div className="lg:col-span-3">
            <label htmlFor="preset-select" className="mb-1 block text-xs font-medium text-[#9BA3AF]">
              Model preset
            </label>
            <select
              id="preset-select"
              value={presetId}
              onChange={(e) => setPresetId(e.target.value)}
              className="input-field w-full rounded-md px-2.5 py-2 text-sm"
            >
              {(
                state?.presets ?? [
                  { id: "sonnet-4", label: "Frontier Balanced (Sonnet-class)" },
                ]
              ).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-end lg:col-span-2">
            <button
              type="submit"
              disabled={loading || bootstrapping}
              className="btn-nowrap inline-flex w-full cursor-pointer items-center justify-center gap-1.5 rounded-md border border-[#22C55E]/60 bg-[#22C55E] px-4 py-2 text-sm font-semibold text-[#0D1117] transition-colors hover:bg-[#16A34A] disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Play className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{loading ? "Running..." : "Run Lookup"}</span>
            </button>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-[#21262D] pt-3 text-xs">
          <label className="flex items-center gap-2 text-[#9BA3AF]">
            <span>Naive threshold</span>
            <input
              type="range"
              min="0.70"
              max="0.99"
              step="0.01"
              value={naiveThreshold}
              onChange={(e) => setNaiveThreshold(Number(e.target.value))}
              className="w-24 accent-[#F85149]"
            />
            <span className="font-mono-num w-9 text-[#E6EDF3]">
              {naiveThreshold.toFixed(2)}
            </span>
          </label>

          <label className="flex items-center gap-2 text-[#9BA3AF]">
            <span>Guarded threshold</span>
            <input
              type="range"
              min="0.70"
              max="0.99"
              step="0.01"
              value={guardedThreshold}
              onChange={(e) => setGuardedThreshold(Number(e.target.value))}
              className="w-24 accent-[#22C55E]"
            />
            <span className="font-mono-num w-9 text-[#E6EDF3]">
              {guardedThreshold.toFixed(2)}
            </span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 text-[#9BA3AF]">
            <input
              type="checkbox"
              checked={prefixAligned}
              onChange={(e) => setPrefixAligned(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-[#30363D] accent-[#38BDF8]"
            />
            <span>L4 prefix aligned on fallback</span>
          </label>
        </div>
      </form>

      {/* Request Signature Strip */}
      {lookupResult && (
        <section
          aria-label="Extracted hard-slot signature"
          className="panel-surface flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg px-4 py-2.5 text-xs"
        >
          <span className="font-medium text-[#9BA3AF]">Request slots:</span>
          <span className="font-mono-num text-[#E6EDF3]">
            tenant={lookupResult.request_signature.tenant_id}
          </span>
          <span className="font-mono-num text-[#E6EDF3]">
            kb=v{lookupResult.request_signature.kb_version}
          </span>
          <span className="font-mono-num text-[#38BDF8]">
            entities=[{lookupResult.request_signature.entity_sig.join(", ") || "none"}]
          </span>
          <span className="font-mono-num text-[#E3B341]">
            temporal=[{lookupResult.request_signature.temporal_sig.join(", ") || "none"}]
          </span>
          <span className="font-mono-num text-[#22C55E]">
            action={lookupResult.request_signature.action_sig}
          </span>
          <span className="font-mono-num ml-auto text-[#7D8590]">
            sha256:{lookupResult.query_hash.slice(0, 12)}
          </span>
        </section>
      )}

      {/* Dual Comparison Cards */}
      {lookupResult?.no_cache && (
        <div
          role="note"
          className="rounded-md border border-[#E3B341]/45 bg-[#E3B341]/10 px-3.5 py-2 text-xs text-[#E3B341]"
        >
          Shared pre-cache security gate triggered ({lookupResult.no_cache_reason}). Both Naive and Guarded panels bypass read/write storage to avoid caching PII or live mutations.
        </div>
      )}
      {bootstrapping && !lookupResult ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="panel-surface h-64 animate-pulse rounded-lg" />
          <div className="panel-surface h-64 animate-pulse rounded-lg" />
        </div>
      ) : lookupResult ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <PoisonCompareCard
            title="Naive Semantic Cache"
            outcome={lookupResult.naive}
            baselineUsd100k={lookupResult.uncached_baseline_usd_100k}
          />
          <PoisonCompareCard
            title="Guarded 4-Layer Cache"
            outcome={lookupResult.guarded}
            baselineUsd100k={lookupResult.uncached_baseline_usd_100k}
          />
        </div>
      ) : null}

      {/* Stacked Latency Waterfall */}
      {lookupResult && activeOutcome && (
        <section className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-lg font-semibold text-[#E6EDF3]">
              Stage latency waterfall
            </h2>
            <div className="flex items-center gap-1 rounded-md border border-[#30363D] bg-[#161B22] p-0.5">
              <button
                type="button"
                onClick={() => setWaterfallMode("guarded")}
                className={`btn-nowrap cursor-pointer rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                  waterfallMode === "guarded"
                    ? "bg-[#1F2937] text-[#E6EDF3]"
                    : "text-[#9BA3AF] hover:text-[#E6EDF3]"
                }`}
              >
                Guarded path
              </button>
              <button
                type="button"
                onClick={() => setWaterfallMode("naive")}
                className={`btn-nowrap cursor-pointer rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                  waterfallMode === "naive"
                    ? "bg-[#1F2937] text-[#E6EDF3]"
                    : "text-[#9BA3AF] hover:text-[#E6EDF3]"
                }`}
              >
                Naive path
              </button>
            </div>
          </div>

          <WaterfallBar
            title={
              waterfallMode === "guarded"
                ? "Guarded lookup and fallback budget"
                : "Naive lookup and fallback budget"
            }
            stages={activeOutcome.waterfall}
            baselineMs={lookupResult.uncached_baseline_ms}
            measuredMs={activeOutcome.measured_latency_ms}
            modeledMs={activeOutcome.modeled_latency_ms}
            totalMs={activeOutcome.total_latency_ms}
          />
        </section>
      )}

      {/* Top Semantic Candidates */}
      {lookupResult && lookupResult.top_candidates.length > 0 && (
        <section className="panel-surface rounded-lg p-4">
          <h2 className="font-display mb-3 text-base font-semibold text-[#E6EDF3]">
            Top semantic candidates
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#21262D] text-[#9BA3AF]">
                  <th className="py-2 pr-3 font-medium">Cached query</th>
                  <th className="py-2 pr-3 font-medium">Tenant</th>
                  <th className="py-2 pr-3 font-medium">KB</th>
                  <th className="py-2 pr-3 font-medium text-right">Cosine</th>
                  <th className="py-2 font-medium">Guard evaluation</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#21262D]">
                {lookupResult.top_candidates.map((cand) => (
                  <tr key={cand.id}>
                    <td className="py-2 pr-3 text-[#E6EDF3]">{cand.query_raw}</td>
                    <td className="py-2 pr-3 font-mono-num text-[#9BA3AF]">{cand.tenant_id}</td>
                    <td className="py-2 pr-3 font-mono-num text-[#9BA3AF]">v{cand.kb_version}</td>
                    <td className="py-2 pr-3 text-right font-mono-num text-[#E6EDF3]">
                      {cand.cosine_similarity.toFixed(4)}
                    </td>
                    <td className="py-2">
                      {cand.mismatch_reasons.length === 0 ? (
                        <span className="btn-nowrap rounded border border-[#22C55E]/40 bg-[#22C55E]/10 px-2 py-0.5 font-mono-num text-[11px] text-[#22C55E]">
                          MATCH
                        </span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {cand.mismatch_reasons.map((m) => (
                            <span
                              key={m}
                              className="btn-nowrap rounded border border-[#F85149]/40 bg-[#F85149]/10 px-1.5 py-0.5 font-mono-num text-[10px] text-[#F85149]"
                            >
                              {m}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Cache Entries Inspector + Custom Entry Form */}
      <section className="panel-surface rounded-lg p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-display text-base font-semibold text-[#E6EDF3]">
              Stored cache entries ({filteredEntries.length}/{entries.length})
            </h2>
            <select
              aria-label="Filter entries by tenant"
              value={entryTenantFilter}
              onChange={(e) => setEntryTenantFilter(e.target.value)}
              className="input-field rounded px-2 py-1 text-xs"
            >
              <option value="all">All tenants</option>
              {(state?.tenants ?? ["tenant_acme", "tenant_globex"]).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter entries by status"
              value={entryStatusFilter}
              onChange={(e) =>
                setEntryStatusFilter(e.target.value as "all" | "active" | "stale" | "expired")
              }
              className="input-field rounded px-2 py-1 text-xs"
            >
              <option value="all">All states</option>
              <option value="active">Active</option>
              <option value="stale">Stale KB</option>
              <option value="expired">Expired</option>
            </select>
          </div>
          <button
            type="button"
            onClick={() => setShowAddForm((prev) => !prev)}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#1F2937] px-3 py-1.5 text-xs font-medium text-[#E6EDF3] hover:bg-[#374151]"
          >
            <Plus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{showAddForm ? "Close form" : "Add entry"}</span>
          </button>
        </div>

        {showAddForm && (
          <form
            onSubmit={handleCreateEntry}
            className="mb-4 grid grid-cols-1 gap-3 rounded-md border border-[#30363D] bg-[#0D1117] p-3 md:grid-cols-12"
          >
            <div className="md:col-span-5">
              <label htmlFor="new-entry-query" className="mb-1 block text-xs text-[#9BA3AF]">
                Query key
              </label>
              <input
                id="new-entry-query"
                required
                value={newQuery}
                onChange={(e) => setNewQuery(e.target.value)}
                placeholder="Webhook retry policy for EU clusters"
                className="input-field w-full rounded px-2.5 py-1.5 text-sm"
              />
            </div>
            <div className="md:col-span-3">
              <label htmlFor="new-entry-tenant" className="mb-1 block text-xs text-[#9BA3AF]">
                Tenant
              </label>
              <select
                id="new-entry-tenant"
                value={newTenant}
                onChange={(e) => setNewTenant(e.target.value)}
                className="input-field w-full rounded px-2.5 py-1.5 text-sm"
              >
                {(state?.tenants ?? ["tenant_acme", "tenant_globex"]).map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div className="md:col-span-2">
              <label htmlFor="new-entry-ttl" className="mb-1 block text-xs text-[#9BA3AF]">
                TTL (seconds)
              </label>
              <input
                id="new-entry-ttl"
                type="number"
                min={1}
                max={2592000}
                value={newTtl}
                onChange={(e) => setNewTtl(Number(e.target.value))}
                className="input-field font-mono-num w-full rounded px-2.5 py-1.5 text-sm"
              />
              <div className="mt-1 flex gap-1">
                {[10, 3600, 86400].map((sec) => (
                  <button
                    key={sec}
                    type="button"
                    onClick={() => setNewTtl(sec)}
                    className="btn-nowrap cursor-pointer rounded border border-[#30363D] bg-[#161B22] px-1.5 py-0.5 font-mono-num text-[10px] text-[#9BA3AF] hover:text-[#E6EDF3]"
                  >
                    {sec === 10 ? "10s" : sec === 3600 ? "1h" : "24h"}
                  </button>
                ))}
              </div>
            </div>
            <div className="md:col-span-10">
              <label htmlFor="new-entry-response" className="mb-1 block text-xs text-[#9BA3AF]">
                Cached response
              </label>
              <input
                id="new-entry-response"
                required
                value={newResponse}
                onChange={(e) => setNewResponse(e.target.value)}
                placeholder="Retries run with exponential backoff up to 6 attempts over 24 hours."
                className="input-field w-full rounded px-2.5 py-1.5 text-sm"
              />
            </div>
            <div className="flex items-end md:col-span-2">
              <button
                type="submit"
                disabled={savingEntry}
                className="btn-nowrap w-full cursor-pointer rounded border border-[#22C55E]/60 bg-[#22C55E] px-3 py-1.5 text-xs font-semibold text-[#0D1117] hover:bg-[#16A34A] disabled:opacity-60"
              >
                {savingEntry ? "Saving..." : "Save entry"}
              </button>
            </div>
          </form>
        )}

        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-xs">
            <thead>
              <tr className="border-b border-[#21262D] text-[#9BA3AF]">
                <th className="py-2 pr-3 font-medium">Query</th>
                <th className="py-2 pr-3 font-medium">Tenant</th>
                <th className="py-2 pr-3 font-medium">KB</th>
                <th className="py-2 pr-3 font-medium">Slots</th>
                <th className="py-2 pr-3 font-medium text-right">Hits</th>
                <th className="py-2 pr-3 font-medium">State</th>
                <th className="py-2 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#21262D]">
              {filteredEntries.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-4 text-center text-[#9BA3AF]">
                    No entries match the current tenant and state filters.
                  </td>
                </tr>
              ) : (
                filteredEntries.map((entry) => {
                const stale = state ? entry.kb_version !== state.kb_version : false;
                return (
                  <tr key={entry.id}>
                    <td className="py-2 pr-3 text-[#E6EDF3]">{entry.query_raw}</td>
                    <td className="py-2 pr-3 font-mono-num text-[#9BA3AF]">{entry.tenant_id}</td>
                    <td className="py-2 pr-3 font-mono-num text-[#9BA3AF]">v{entry.kb_version}</td>
                    <td className="py-2 pr-3 font-mono-num text-[11px] text-[#9BA3AF]">
                      {[...entry.entity_sig, ...entry.temporal_sig, entry.action_sig].join(" | ")}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono-num text-[#E6EDF3]">
                      {entry.hit_count}
                    </td>
                    <td className="py-2 pr-3">
                      {entry.is_expired ? (
                        <span className="btn-nowrap rounded border border-[#F85149]/40 px-1.5 py-0.5 text-[10px] text-[#F85149]">
                          Expired
                        </span>
                      ) : stale ? (
                        <span className="btn-nowrap rounded border border-[#E3B341]/40 px-1.5 py-0.5 text-[10px] text-[#E3B341]">
                          Stale KB
                        </span>
                      ) : (
                        <span className="btn-nowrap rounded border border-[#22C55E]/40 px-1.5 py-0.5 text-[10px] text-[#22C55E]">
                          Active
                        </span>
                      )}
                    </td>
                    <td className="py-2 text-right">
                      <button
                        type="button"
                        onClick={() => handleDeleteEntry(entry.id)}
                        aria-label={`Delete ${entry.query_raw} (${entry.tenant_id}, KB v${entry.kb_version})`}
                        className="btn-nowrap cursor-pointer rounded border border-transparent p-1 text-[#9BA3AF] hover:border-[#30363D] hover:text-[#F85149]"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                );
              })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
