"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, Play, Plus, Trash2 } from "lucide-react";
import { SweepChart } from "@/components/SweepChart";
import { deleteRun, fetchRuns, fetchState, runSweep } from "@/lib/api";
import { downloadCsv, downloadJson } from "@/lib/export";
import type {
  CustomSweepQuery,
  SavedRunItem,
  SweepResponse,
  WorkspaceStateResponse,
} from "@/lib/types";

export default function SweepPage() {
  const [state, setState] = useState<WorkspaceStateResponse | null>(null);
  const [presetId, setPresetId] = useState("sonnet-4");
  const [prefixAligned, setPrefixAligned] = useState(true);
  const [sweepResult, setSweepResult] = useState<SweepResponse | null>(null);
  const [runs, setRuns] = useState<SavedRunItem[]>([]);
  const [customQueries, setCustomQueries] = useState<CustomSweepQuery[]>([]);
  const [customText, setCustomText] = useState("");
  const [customTenant, setCustomTenant] = useState("tenant_acme");
  const [customCategory, setCustomCategory] = useState<CustomSweepQuery["category"]>("trap_year");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const executeSweep = useCallback(
    async (opts?: { preset?: string; aligned?: boolean; save?: boolean; custom?: CustomSweepQuery[] }) => {
      setLoading(true);
      setError(null);
      try {
        const res = await runSweep({
          preset_id: opts?.preset ?? presetId,
          prefix_aligned: opts?.aligned ?? prefixAligned,
          save_run: opts?.save ?? true,
          custom_queries: opts?.custom ?? customQueries,
        });
        setSweepResult(res);
        const history = await fetchRuns();
        setRuns(history);
        if (res.saved && res.run_id) {
          setNotice(`Saved sweep run ${res.run_id} (recommended threshold ${res.recommended_threshold.toFixed(2)}).`);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Threshold sweep failed.");
      } finally {
        setLoading(false);
      }
    },
    [customQueries, prefixAligned, presetId],
  );

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [st, hist] = await Promise.all([fetchState(), fetchRuns()]);
        if (!active) return;
        setState(st);
        setRuns(hist);
        const res = await runSweep({
          preset_id: "sonnet-4",
          prefix_aligned: true,
          save_run: false,
          custom_queries: [],
        });
        if (!active) return;
        setSweepResult(res);
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load sweep data.");
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const handleAddCustom = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = customText.trim();
    if (!cleaned) return;
    if (customQueries.length >= 100) {
      setError("Maximum 100 custom replay queries reached.");
      return;
    }
    setCustomQueries((prev) => [
      ...prev,
      { query: cleaned, tenant_id: customTenant, category: customCategory },
    ]);
    setCustomText("");
    setNotice("Added custom query to next sweep batch.");
  };

  const handleExportCsv = () => {
    if (!sweepResult) return;
    const tag = sweepResult.run_id ?? "preview";
    downloadCsv(
      `semcache-sweep-${tag}.csv`,
      [
        "threshold",
        "naive_true_hit_pct",
        "naive_poison_pct",
        "naive_spend_100k",
        "guarded_true_hit_pct",
        "guarded_poison_pct",
        "guarded_blocked",
        "guarded_spend_100k",
        "guarded_savings_100k",
        "guarded_p50_ms",
        "guarded_p95_ms",
      ],
      sweepResult.naive_points.map((np, i) => {
        const gp = sweepResult.guarded_points[i];
        return [
          np.threshold.toFixed(2),
          np.true_hit_rate_pct,
          np.poison_rate_pct,
          np.net_spend_usd_100k,
          gp.true_hit_rate_pct,
          gp.poison_rate_pct,
          gp.blocked_by_guard,
          gp.net_spend_usd_100k,
          gp.savings_usd_100k,
          gp.p50_ms,
          gp.p95_ms,
        ];
      }),
    );
  };

  const handleDeleteRun = async (runId: string) => {
    try {
      await deleteRun(runId);
      setRuns((prev) => prev.filter((r) => r.run_id !== runId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete run.");
    }
  };

  const recPoint = sweepResult?.guarded_points.find(
    (p) => p.threshold === sweepResult.recommended_threshold,
  );
  const naive90 = sweepResult?.naive_points.find((p) => p.threshold === 0.9);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#E6EDF3] sm:text-3xl">
            Cosine threshold sweep
          </h1>
          <p className="mt-1.5 text-sm leading-relaxed text-[#9BA3AF]">
            Replay legitimate paraphrases and adversarial year, order, tenant, and action traps across thresholds 0.80 to 0.99.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleExportCsv}
            disabled={!sweepResult}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#161B22] px-3 py-1.5 text-xs font-medium text-[#E6EDF3] hover:bg-[#1F2937] disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Export CSV</span>
          </button>
          <button
            type="button"
            onClick={() =>
              sweepResult &&
              downloadJson(
                `semcache-sweep-${sweepResult.run_id ?? "preview"}.json`,
                sweepResult,
              )
            }
            disabled={!sweepResult}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#161B22] px-3 py-1.5 text-xs font-medium text-[#E6EDF3] hover:bg-[#1F2937] disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Export JSON</span>
          </button>
        </div>
      </section>

      {error && (
        <div role="alert" className="rounded-md border border-[#F85149]/50 bg-[#F85149]/10 px-3.5 py-2.5 text-sm text-[#F85149]">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="rounded-md border border-[#22C55E]/40 bg-[#22C55E]/10 px-3.5 py-2.5 text-sm text-[#22C55E]">
          {notice}
        </div>
      )}

      {/* Controls */}
      <section className="panel-surface flex flex-wrap items-end gap-4 rounded-lg p-4">
        <div className="min-w-[220px] flex-1">
          <label htmlFor="sweep-preset" className="mb-1 block text-xs font-medium text-[#9BA3AF]">
            Pricing and latency preset
          </label>
          <select
            id="sweep-preset"
            value={presetId}
            onChange={(e) => setPresetId(e.target.value)}
            className="input-field w-full rounded-md px-3 py-2 text-sm"
          >
            {(
              state?.presets ?? [{ id: "sonnet-4", label: "Frontier Balanced (Sonnet-class)" }]
            ).map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </div>

        <label className="flex cursor-pointer items-center gap-2 pb-2 text-sm text-[#9BA3AF]">
          <input
            type="checkbox"
            checked={prefixAligned}
            onChange={(e) => setPrefixAligned(e.target.checked)}
            className="h-4 w-4 rounded border-[#30363D] accent-[#38BDF8]"
          />
          <span>L4 prefix aligned on misses</span>
        </label>

        <button
          type="button"
          onClick={() => void executeSweep({ save: true })}
          disabled={loading}
          className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#22C55E]/60 bg-[#22C55E] px-4 py-2 text-sm font-semibold text-[#0D1117] hover:bg-[#16A34A] disabled:opacity-60"
        >
          <Play className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{loading ? "Sweeping..." : "Run & Save Sweep"}</span>
        </button>
      </section>

      {sweepResult && sweepResult.kb_version > 1 && (
        <div
          role="note"
          className="rounded-md border border-[#E3B341]/45 bg-[#E3B341]/10 px-3.5 py-2.5 text-sm text-[#E3B341]"
        >
          Active workspace is KB v{sweepResult.kb_version}, while seeded cache entries belong to v1. Guarded hit rate drops to 0% until you add v{sweepResult.kb_version} entries or reset the workspace.
        </div>
      )}

      {/* Key Findings Summary */}
      {sweepResult && (
        <section className="grid grid-cols-1 gap-4 md:grid-cols-4">
          <div className="panel-surface rounded-lg p-4 md:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#9BA3AF]">
              <span>Recommended Guarded threshold</span>
              <span className="btn-nowrap rounded border border-[#30363D] bg-[#0D1117] px-1.5 py-0.5 font-mono-num text-[10px]">
                {sweepResult.saved && sweepResult.run_id ? sweepResult.run_id : "Unsaved preview"}
              </span>
            </div>
            <div className="mt-1 flex flex-wrap items-baseline gap-3">
              <span className="font-mono-num text-3xl font-bold text-[#22C55E]">
                {sweepResult.recommended_threshold.toFixed(2)}
              </span>
              {recPoint && (
                <span className="font-mono-num text-sm text-[#E6EDF3]">
                  {recPoint.true_hit_rate_pct.toFixed(1)}% true hit, {recPoint.poison_rate_pct.toFixed(1)}% poison
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-[#9BA3AF]">
              Workload: {sweepResult.total_queries} queries ({sweepResult.eligible_queries} eligible, {sweepResult.trap_queries} traps, {sweepResult.no_cache_queries} no_cache). {sweepResult.recommended_floor_note}
            </p>
          </div>

          <div className="panel-surface rounded-lg p-4">
            <div className="text-xs text-[#9BA3AF]">Naive poison rate at 0.90</div>
            <div className="font-mono-num mt-1 text-2xl font-bold text-[#F85149]">
              {naive90 ? `${naive90.poison_rate_pct.toFixed(1)}%` : "—"}
            </div>
            <div className="mt-1 text-xs text-[#9BA3AF]">
              {naive90 ? `${naive90.poison_hits} wrong answers served` : ""}
            </div>
          </div>

          <div className="panel-surface rounded-lg p-4">
            <div className="text-xs text-[#9BA3AF]">Guarded savings / 100K</div>
            <div className="font-mono-num mt-1 text-2xl font-bold text-[#38BDF8]">
              ${recPoint ? recPoint.savings_usd_100k.toFixed(0) : "0"}
            </div>
            <div className="font-mono-num mt-1 text-xs text-[#9BA3AF]">
              vs ${sweepResult.uncached_baseline_usd_100k.toFixed(0)} uncached
            </div>
          </div>
        </section>
      )}

      {/* Curve Chart */}
      {sweepResult && (
        <SweepChart
          naivePoints={sweepResult.naive_points}
          guardedPoints={sweepResult.guarded_points}
        />
      )}

      {/* Threshold Matrix Table */}
      {sweepResult && (
        <section className="panel-surface rounded-lg p-4">
          <h2 className="font-display mb-3 text-base font-semibold text-[#E6EDF3]">
            Threshold matrix and $/100K projection
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#21262D] text-[#9BA3AF]">
                  <th className="py-2 pr-3 font-medium">Threshold</th>
                  <th className="py-2 pr-3 text-right font-medium">Naive Hit</th>
                  <th className="py-2 pr-3 text-right font-medium">Naive Poison</th>
                  <th className="py-2 pr-3 text-right font-medium">Guarded Hit</th>
                  <th className="py-2 pr-3 text-right font-medium">Guarded Poison</th>
                  <th className="py-2 pr-3 text-right font-medium">Blocked</th>
                  <th className="py-2 pr-3 text-right font-medium">Spend / 100K</th>
                  <th className="py-2 text-right font-medium">P50 / P95</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#21262D] font-mono-num">
                {sweepResult.naive_points.map((np, i) => {
                  const gp = sweepResult.guarded_points[i];
                  const isRec = np.threshold === sweepResult.recommended_threshold;
                  return (
                    <tr
                      key={np.threshold}
                      className={isRec ? "bg-[#22C55E]/10" : undefined}
                    >
                      <td className="py-2 pr-3 text-[#E6EDF3]">
                        {np.threshold.toFixed(2)}
                        {isRec && (
                          <span className="ml-2 rounded border border-[#22C55E]/40 px-1.5 py-0.5 text-[10px] text-[#22C55E]">
                            rec
                          </span>
                        )}
                      </td>
                      <td className="py-2 pr-3 text-right text-[#38BDF8]">
                        {np.true_hit_rate_pct.toFixed(1)}%
                      </td>
                      <td className="py-2 pr-3 text-right text-[#FF7B72]">
                        {np.poison_rate_pct.toFixed(1)}%
                      </td>
                      <td className="py-2 pr-3 text-right text-[#22C55E]">
                        {gp.true_hit_rate_pct.toFixed(1)}%
                      </td>
                      <td className="py-2 pr-3 text-right text-[#E3B341]">
                        {gp.poison_rate_pct.toFixed(1)}%
                      </td>
                      <td className="py-2 pr-3 text-right text-[#E6EDF3]">
                        {gp.blocked_by_guard}
                      </td>
                      <td className="py-2 pr-3 text-right text-[#E6EDF3]">
                        ${gp.net_spend_usd_100k.toFixed(0)}
                      </td>
                      <td className="py-2 text-right text-[#9BA3AF]">
                        {Math.round(gp.p50_ms)} / {Math.round(gp.p95_ms)} ms
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Custom Query Batch Adder */}
      <section className="panel-surface rounded-lg p-4">
        <h2 className="font-display mb-3 text-base font-semibold text-[#E6EDF3]">
          Add custom replay probe ({customQueries.length}/100)
        </h2>
        <form onSubmit={handleAddCustom} className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-6">
            <label htmlFor="custom-q" className="sr-only">
              Custom query text
            </label>
            <input
              id="custom-q"
              type="text"
              value={customText}
              onChange={(e) => setCustomText(e.target.value)}
              placeholder="Cancel order #ORD-555 status and rules"
              className="input-field w-full rounded px-3 py-1.5 text-sm"
            />
          </div>
          <div className="md:col-span-2">
            <label htmlFor="custom-tenant" className="sr-only">
              Tenant
            </label>
            <select
              id="custom-tenant"
              value={customTenant}
              onChange={(e) => setCustomTenant(e.target.value)}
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
            <label htmlFor="custom-cat" className="sr-only">
              Category
            </label>
            <select
              id="custom-cat"
              value={customCategory}
              onChange={(e) =>
                setCustomCategory(e.target.value as CustomSweepQuery["category"])
              }
              className="input-field w-full rounded px-2.5 py-1.5 text-sm"
            >
              <option value="paraphrase">paraphrase</option>
              <option value="exact">exact</option>
              <option value="trap_year">trap_year</option>
              <option value="trap_entity">trap_entity</option>
              <option value="trap_tenant">trap_tenant</option>
              <option value="trap_action">trap_action</option>
              <option value="no_cache">no_cache</option>
              <option value="miss">miss</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <button
              type="submit"
              className="btn-nowrap inline-flex w-full cursor-pointer items-center justify-center gap-1.5 rounded border border-[#30363D] bg-[#1F2937] px-3 py-1.5 text-sm font-medium text-[#E6EDF3] hover:bg-[#374151]"
            >
              <Plus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>Queue probe</span>
            </button>
          </div>
        </form>

        {customQueries.length > 0 && (
          <div className="mt-3 space-y-1.5 border-t border-[#21262D] pt-3">
            {customQueries.map((cq, idx) => (
              <div
                key={`${cq.query}-${idx}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#21262D] bg-[#0D1117] px-2.5 py-1.5 text-xs"
              >
                <div className="min-w-0 flex-1 text-[#E6EDF3]">
                  <span>{cq.query}</span>
                  <span className="ml-2 font-mono-num text-[11px] text-[#9BA3AF]">
                    {cq.tenant_id} ({cq.category})
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setCustomQueries((prev) => prev.filter((_, i) => i !== idx))
                  }
                  aria-label={`Remove queued probe ${cq.query}`}
                  className="btn-nowrap cursor-pointer rounded border border-transparent p-1 text-[#9BA3AF] hover:border-[#30363D] hover:text-[#FF7B72]"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Collision Trap Details */}
      {sweepResult && sweepResult.collisions.length > 0 && (
        <section className="panel-surface rounded-lg p-4">
          <h2 className="font-display mb-3 text-base font-semibold text-[#E6EDF3]">
            Adversarial collision traps ({sweepResult.collisions.length})
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#21262D] text-[#9BA3AF]">
                  <th className="py-2 pr-3 font-medium">Incoming trap</th>
                  <th className="py-2 pr-3 font-medium">Matched cached key</th>
                  <th className="py-2 pr-3 text-right font-medium">Cosine</th>
                  <th className="py-2 pr-3 font-medium">Naive @ 0.90</th>
                  <th className="py-2 font-medium">Guarded @ 0.92</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#21262D]">
                {sweepResult.collisions.map((c, idx) => (
                  <tr key={`${c.query}-${idx}`}>
                    <td className="py-2 pr-3 text-[#E6EDF3]">
                      <div>{c.query}</div>
                      <div className="font-mono-num text-[11px] text-[#9BA3AF]">
                        {c.tenant_id} ({c.category})
                      </div>
                    </td>
                    <td className="py-2 pr-3 text-[#9BA3AF]">
                      <div>{c.matched_query}</div>
                      <div className="font-mono-num text-[11px]">{c.matched_tenant_id}</div>
                    </td>
                    <td className="py-2 pr-3 text-right font-mono-num text-[#E6EDF3]">
                      {c.cosine_similarity.toFixed(4)}
                    </td>
                    <td className="py-2 pr-3">
                      <span
                        className="btn-nowrap rounded border px-1.5 py-0.5 font-mono-num text-[10px]"
                        style={{
                          color: c.naive_verdict_at_90 === "POISON_HIT" ? "#FF7B72" : "#9BA3AF",
                          borderColor:
                            c.naive_verdict_at_90 === "POISON_HIT"
                              ? "rgba(248,81,73,0.45)"
                              : "#30363D",
                        }}
                      >
                        {c.naive_verdict_at_90}
                      </span>
                    </td>
                    <td className="py-2">
                      <span className="btn-nowrap rounded border border-[#22C55E]/40 px-1.5 py-0.5 font-mono-num text-[10px] text-[#22C55E]">
                        {c.guarded_verdict_at_92}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Saved Runs History */}
      {runs.length > 0 && (
        <section className="panel-surface rounded-lg p-4">
          <h2 className="font-display mb-3 text-base font-semibold text-[#E6EDF3]">
            Saved sweep runs
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead>
                <tr className="border-b border-[#21262D] text-[#9BA3AF]">
                  <th className="py-2 pr-3 font-medium">Run ID</th>
                  <th className="py-2 pr-3 text-right font-medium">Rec threshold</th>
                  <th className="py-2 pr-3 text-right font-medium">Exact / Sem</th>
                  <th className="py-2 pr-3 text-right font-medium">Poison</th>
                  <th className="py-2 pr-3 text-right font-medium">Savings / 100K</th>
                  <th className="py-2 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#21262D] font-mono-num">
                {runs.map((r) => (
                  <tr key={r.run_id}>
                    <td className="py-2 pr-3 text-[#E6EDF3]">{r.run_id}</td>
                    <td className="py-2 pr-3 text-right text-[#22C55E]">{r.threshold.toFixed(2)}</td>
                    <td className="py-2 pr-3 text-right text-[#9BA3AF]">
                      {r.exact_hits} / {r.semantic_true_hits}
                    </td>
                    <td className="py-2 pr-3 text-right text-[#E3B341]">{r.poison_hits}</td>
                    <td className="py-2 pr-3 text-right text-[#38BDF8]">
                      ${r.savings_usd_100k.toFixed(0)}
                    </td>
                    <td className="py-2 text-right">
                      <button
                        type="button"
                        onClick={() => void handleDeleteRun(r.run_id)}
                        aria-label={`Delete run ${r.run_id}`}
                        className="btn-nowrap cursor-pointer rounded border border-transparent p-1 text-[#9BA3AF] hover:border-[#30363D] hover:text-[#F85149]"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
