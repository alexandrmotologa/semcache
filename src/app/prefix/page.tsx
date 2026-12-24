"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Copy, Plus, RotateCcw, Sparkles } from "lucide-react";
import { PrefixReorderer } from "@/components/PrefixReorderer";
import { auditPrefix, fetchPrefixPresets, fetchState } from "@/lib/api";
import type {
  PrefixAuditResponse,
  PrefixPresetItem,
  PromptBlock,
  WorkspaceStateResponse,
} from "@/lib/types";

export default function PrefixPage() {
  const [state, setState] = useState<WorkspaceStateResponse | null>(null);
  const [presets, setPresets] = useState<PrefixPresetItem[]>([]);
  const [selectedPresetId, setSelectedPresetId] = useState("");
  const [pricingPresetId, setPricingPresetId] = useState("sonnet-4");
  const [requestsPerMonth, setRequestsPerMonth] = useState(250000);
  const [blocks, setBlocks] = useState<PromptBlock[]>([]);
  const [audit, setAudit] = useState<PrefixAuditResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reqSeqRef = useRef(0);

  const runAudit = useCallback(
    async (targetBlocks: PromptBlock[], targetPricing: string, targetReqs: number) => {
      if (targetBlocks.length === 0) return;
      const seq = ++reqSeqRef.current;
      try {
        const res = await auditPrefix({
          blocks: targetBlocks,
          preset_id: targetPricing,
          requests_per_month: Math.max(100, targetReqs),
        });
        if (seq !== reqSeqRef.current) return;
        setAudit(res);
        setError(null);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setError(err instanceof Error ? err.message : "Prefix audit failed.");
      }
    },
    [],
  );

  const scheduleAudit = useCallback(
    (targetBlocks: PromptBlock[], targetPricing: string, targetReqs: number) => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(() => {
        void runAudit(targetBlocks, targetPricing, targetReqs);
      }, 200);
    },
    [runAudit],
  );

  useEffect(() => {
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [st, pr] = await Promise.all([fetchState(), fetchPrefixPresets()]);
        if (!active) return;
        setState(st);
        setPresets(pr);
        if (pr.length > 0) {
          setSelectedPresetId(pr[0].id);
          setBlocks(pr[0].blocks);
          await runAudit(pr[0].blocks, "sonnet-4", 250000);
        }
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load prefix presets.");
      }
    })();
    return () => {
      active = false;
    };
  }, [runAudit]);

  const handleLoadPreset = (preset: PrefixPresetItem) => {
    setSelectedPresetId(preset.id);
    setBlocks(preset.blocks);
    void runAudit(preset.blocks, pricingPresetId, requestsPerMonth);
  };

  const handleMove = (index: number, delta: -1 | 1) => {
    const nextIdx = index + delta;
    if (nextIdx < 0 || nextIdx >= blocks.length) return;
    const copy = [...blocks];
    const [item] = copy.splice(index, 1);
    copy.splice(nextIdx, 0, item);
    setBlocks(copy);
    void runAudit(copy, pricingPresetId, requestsPerMonth);
  };

  const handleToggleVolatility = (index: number) => {
    const copy = blocks.map((b, i) =>
      i === index
        ? { ...b, volatility: b.volatility === "static" ? "dynamic" : "static" }
        : b,
    ) as PromptBlock[];
    setBlocks(copy);
    void runAudit(copy, pricingPresetId, requestsPerMonth);
  };

  const handleUpdateText = (index: number, text: string) => {
    const copy = blocks.map((b, i) => (i === index ? { ...b, text } : b));
    setBlocks(copy);
    scheduleAudit(copy, pricingPresetId, requestsPerMonth);
  };

  const handleUpdateLabel = (index: number, label: string) => {
    const copy = blocks.map((b, i) => (i === index ? { ...b, label } : b));
    setBlocks(copy);
    scheduleAudit(copy, pricingPresetId, requestsPerMonth);
  };

  const handleRemove = (index: number) => {
    if (blocks.length <= 1) return;
    const copy = blocks.filter((_, i) => i !== index);
    setBlocks(copy);
    void runAudit(copy, pricingPresetId, requestsPerMonth);
  };

  const handleAddBlock = () => {
    if (blocks.length >= 20) {
      setError("Maximum 20 prompt blocks allowed.");
      return;
    }
    const next: PromptBlock = {
      id: `blk_${Date.now().toString(36)}`,
      role: "context",
      label: `Custom Block ${blocks.length + 1}`,
      volatility: "static",
      text: "Static policy clause kept invariant across calls to maximize prefix cache reuse.",
    };
    const copy = [...blocks, next];
    setBlocks(copy);
    void runAudit(copy, pricingPresetId, requestsPerMonth);
  };

  const handleAutoOptimize = () => {
    const staticBlocks = blocks.filter((b) => b.volatility === "static");
    const dynamicBlocks = blocks.filter((b) => b.volatility === "dynamic");
    const roleOrder: Record<PromptBlock["role"], number> = {
      system: 0,
      tool: 1,
      context: 2,
      user: 3,
    };
    staticBlocks.sort((a, b) => roleOrder[a.role] - roleOrder[b.role]);
    const reordered = [...staticBlocks, ...dynamicBlocks];
    setBlocks(reordered);
    setNotice("Reordered static blocks ahead of dynamic blocks (preserving role order).");
    void runAudit(reordered, pricingPresetId, requestsPerMonth);
  };

  const handleResetPreset = () => {
    const current = presets.find((p) => p.id === selectedPresetId);
    if (!current) return;
    setBlocks(current.blocks);
    setNotice("Restored preset layout.");
    void runAudit(current.blocks, pricingPresetId, requestsPerMonth);
  };

  const handleCopyOptimalJson = async () => {
    if (!audit) return;
    const byId = new Map(blocks.map((b) => [b.id, b]));
    const ordered = audit.optimal_blocks
      .map((ab) => byId.get(ab.id))
      .filter((item): item is PromptBlock => Boolean(item));
    try {
      await navigator.clipboard.writeText(JSON.stringify(ordered, null, 2));
      setNotice("Copied optimal static-first prompt JSON to clipboard.");
    } catch {
      setError("Clipboard permission denied. Select and copy manually.");
    }
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#E6EDF3] sm:text-3xl">
            Prompt prefix cache auditor
          </h1>
          <p className="mt-1.5 text-sm leading-relaxed text-[#9BA3AF]">
            Reorder static instructions, tool schemas, and dynamic runtime variables to prevent silent prefix invalidation and clear provider minimum token cutoffs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleResetPreset}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#161B22] px-3 py-2 text-xs font-medium text-[#E6EDF3] hover:bg-[#1F2937]"
          >
            <RotateCcw className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Reset preset</span>
          </button>
          <button
            type="button"
            onClick={() => void handleCopyOptimalJson()}
            disabled={!audit}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#161B22] px-3 py-2 text-xs font-medium text-[#E6EDF3] hover:bg-[#1F2937] disabled:opacity-50"
          >
            <Copy className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Copy optimal JSON</span>
          </button>
          <button
            type="button"
            onClick={handleAutoOptimize}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#38BDF8]/60 bg-[#38BDF8] px-4 py-2 text-sm font-semibold text-[#0D1117] hover:bg-[#0EA5E9]"
          >
            <Sparkles className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Move static first</span>
          </button>
        </div>
      </section>

      {error && (
        <div role="alert" className="rounded-md border border-[#F85149]/50 bg-[#F85149]/10 px-3.5 py-2.5 text-sm text-[#FF7B72]">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="rounded-md border border-[#22C55E]/40 bg-[#22C55E]/10 px-3.5 py-2.5 text-sm text-[#22C55E]">
          {notice}
        </div>
      )}
      {audit && audit.warnings.length > 0 && (
        <div role="note" className="space-y-1 rounded-md border border-[#E3B341]/45 bg-[#E3B341]/10 px-3.5 py-2.5 text-xs text-[#E3B341]">
          {audit.warnings.map((w) => (
            <p key={w}>{w}</p>
          ))}
        </div>
      )}

      {/* Presets & Pricing Controls */}
      <section className="panel-surface flex flex-wrap items-end justify-between gap-4 rounded-lg p-4">
        <div className="flex flex-wrap gap-2">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => handleLoadPreset(p)}
              className={`btn-nowrap cursor-pointer rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
                selectedPresetId === p.id
                  ? "border-[#38BDF8] bg-[#1F2937] text-[#E6EDF3]"
                  : "border-[#30363D] bg-[#0D1117] text-[#9BA3AF] hover:text-[#E6EDF3]"
              }`}
            >
              {p.title}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="prefix-pricing" className="mb-1 block text-xs text-[#9BA3AF]">
              Provider preset
            </label>
            <select
              id="prefix-pricing"
              value={pricingPresetId}
              onChange={(e) => {
                setPricingPresetId(e.target.value);
                void runAudit(blocks, e.target.value, requestsPerMonth);
              }}
              className="input-field rounded-md px-2.5 py-1.5 text-sm"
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
          <div>
            <label htmlFor="prefix-rpm" className="mb-1 block text-xs text-[#9BA3AF]">
              Requests / month
            </label>
            <input
              id="prefix-rpm"
              type="number"
              min={100}
              max={50000000}
              step={10000}
              value={requestsPerMonth}
              onChange={(e) => {
                const val = Number(e.target.value);
                setRequestsPerMonth(val);
                scheduleAudit(blocks, pricingPresetId, val);
              }}
              className="input-field font-mono-num w-32 rounded-md px-2.5 py-1.5 text-sm"
            />
          </div>
        </div>
      </section>

      {/* Side-by-side Prefix Coverage Bars */}
      {audit && (
        <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="panel-surface rounded-lg p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <h2 className="font-display text-sm font-semibold text-[#E6EDF3]">
                Current layout
              </h2>
              <span
                className="font-mono-num text-xs"
                style={{ color: audit.current_meets_minimum ? "#38BDF8" : "#FF7B72" }}
              >
                {audit.current_prefix_pct.toFixed(1)}% prefix ({audit.current_effective_cached_tokens.toLocaleString()} eff. tok)
              </span>
            </div>
            <div className="relative mt-2.5 flex h-6 w-full overflow-hidden rounded border border-[#30363D] bg-[#0D1117]">
              {audit.current_blocks.map((b) => (
                <div
                  key={b.id}
                  title={`${b.label}: ${b.tokens} tokens (${b.cacheable_in_current ? "cached" : "uncached"})`}
                  style={{
                    width: `${(b.tokens / Math.max(1, audit.total_tokens)) * 100}%`,
                    backgroundColor: b.cacheable_in_current
                      ? "#38BDF8"
                      : b.volatility === "dynamic"
                        ? "#E3B341"
                        : "#30363D",
                  }}
                  className="h-full border-r border-[#0D1117]/70 last:border-r-0"
                />
              ))}
              {audit.total_tokens > audit.min_prefix_tokens && (
                <div
                  aria-hidden="true"
                  title={`Provider minimum cutoff: ${audit.min_prefix_tokens.toLocaleString()} tokens`}
                  style={{ left: `${(audit.min_prefix_tokens / audit.total_tokens) * 100}%` }}
                  className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-[#E6EDF3]"
                />
              )}
            </div>
            <p className="mt-2 font-mono-num text-xs text-[#9BA3AF]">
              Input cost: ${audit.current_cost_per_1k.toFixed(3)} / 1K req | {audit.total_bytes.toLocaleString()} bytes total
            </p>
          </div>

          <div className="panel-surface rounded-lg p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <h2 className="font-display text-sm font-semibold text-[#E6EDF3]">
                Optimal static-first layout
              </h2>
              <span className="font-mono-num text-xs text-[#22C55E]">
                {audit.optimal_prefix_pct.toFixed(1)}% prefix ({audit.optimal_effective_cached_tokens.toLocaleString()} eff. tok)
              </span>
            </div>
            <div className="relative mt-2.5 flex h-6 w-full overflow-hidden rounded border border-[#30363D] bg-[#0D1117]">
              {audit.optimal_blocks.map((b) => (
                <div
                  key={b.id}
                  title={`${b.label}: ${b.tokens} tokens (${b.cacheable_in_optimal ? "cached" : "uncached"})`}
                  style={{
                    width: `${(b.tokens / Math.max(1, audit.total_tokens)) * 100}%`,
                    backgroundColor: b.cacheable_in_optimal ? "#22C55E" : "#E3B341",
                  }}
                  className="h-full border-r border-[#0D1117]/70 last:border-r-0"
                />
              ))}
              {audit.total_tokens > audit.min_prefix_tokens && (
                <div
                  aria-hidden="true"
                  title={`Provider minimum cutoff: ${audit.min_prefix_tokens.toLocaleString()} tokens`}
                  style={{ left: `${(audit.min_prefix_tokens / audit.total_tokens) * 100}%` }}
                  className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-[#E6EDF3]"
                />
              )}
            </div>
            <p className="mt-2 font-mono-num text-xs text-[#E6EDF3]">
              Potential savings:{" "}
              <span className="text-[#22C55E]">
                ${audit.savings_per_month.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}/mo
              </span>{" "}
              (${audit.savings_per_100k.toFixed(0)} / 100K) | Min cutoff {audit.min_prefix_tokens.toLocaleString()} tok
            </p>
          </div>
        </section>
      )}

      {/* Block Editor */}
      <section className="panel-surface rounded-lg p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-display text-base font-semibold text-[#E6EDF3]">
            Prompt assembly blocks ({blocks.length})
          </h2>
          <button
            type="button"
            onClick={handleAddBlock}
            className="btn-nowrap inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[#30363D] bg-[#1F2937] px-3 py-1.5 text-xs font-medium text-[#E6EDF3] hover:bg-[#374151]"
          >
            <Plus className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Add block</span>
          </button>
        </div>

        <PrefixReorderer
          blocks={blocks}
          auditedBlocks={audit?.current_blocks ?? []}
          minPrefixTokens={audit?.min_prefix_tokens ?? 1024}
          onMove={handleMove}
          onToggleVolatility={handleToggleVolatility}
          onUpdateText={handleUpdateText}
          onUpdateLabel={handleUpdateLabel}
          onRemove={handleRemove}
        />
      </section>
    </div>
  );
}
