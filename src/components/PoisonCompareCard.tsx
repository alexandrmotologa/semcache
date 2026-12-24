"use client";

import type { ModeOutcome } from "@/lib/types";

interface PoisonCompareCardProps {
  outcome: ModeOutcome;
  title: string;
  baselineUsd100k: number;
}

const VERDICT_META: Record<
  ModeOutcome["verdict"],
  { label: string; bg: string; text: string; border: string }
> = {
  EXACT_HIT: {
    label: "Exact Hit",
    bg: "rgba(34, 197, 94, 0.12)",
    text: "#22C55E",
    border: "rgba(34, 197, 94, 0.45)",
  },
  SEMANTIC_HIT: {
    label: "Semantic Hit",
    bg: "rgba(56, 189, 248, 0.12)",
    text: "#38BDF8",
    border: "rgba(56, 189, 248, 0.45)",
  },
  POISON_HIT: {
    label: "Poison Hit",
    bg: "rgba(248, 81, 73, 0.14)",
    text: "#FF7B72",
    border: "rgba(255, 123, 114, 0.55)",
  },
  BLOCKED_MISS: {
    label: "Blocked by Guard",
    bg: "rgba(34, 197, 94, 0.12)",
    text: "#22C55E",
    border: "rgba(34, 197, 94, 0.40)",
  },
  MISS: {
    label: "Cache Miss",
    bg: "rgba(227, 179, 65, 0.12)",
    text: "#E3B341",
    border: "rgba(227, 179, 65, 0.45)",
  },
  NO_CACHE: {
    label: "No-Cache Bypass",
    bg: "rgba(227, 179, 65, 0.12)",
    text: "#E3B341",
    border: "rgba(227, 179, 65, 0.45)",
  },
};

const MISMATCH_LABELS: Record<string, string> = {
  tenant_mismatch: "Tenant mismatch",
  kb_version_mismatch: "KB version stale",
  entity_mismatch: "Entity ID mismatch",
  temporal_mismatch: "Year/date mismatch",
  action_mismatch: "Action/polarity flip",
  ttl_expired: "TTL expired",
  api_key_detected: "API key detected",
  payment_card_detected: "Card number detected",
  national_id_detected: "National ID detected",
  email_pii_detected: "Email PII detected",
  phone_pii_detected: "Phone PII detected",
  transactional_mutation: "Mutating write query",
};

export function PoisonCompareCard({
  outcome,
  title,
  baselineUsd100k,
}: PoisonCompareCardProps) {
  const verdict = VERDICT_META[outcome.verdict];
  const savings100k = Math.max(0, baselineUsd100k - outcome.cost_usd_per_100k);

  return (
    <section
      aria-label={title}
      className="panel-surface flex h-full flex-col rounded-lg p-4 sm:p-5"
      style={{
        borderColor: outcome.is_poisoned ? "rgba(248, 81, 73, 0.65)" : "#30363D",
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#21262D] pb-3">
        <div>
          <h2 className="font-display text-base font-semibold text-[#E6EDF3]">
            {title}
          </h2>
          <p className="font-mono-num mt-0.5 text-xs text-[#9BA3AF]">
            Threshold {outcome.threshold.toFixed(2)}
          </p>
        </div>
        <span
          className="btn-nowrap rounded border px-2.5 py-1 font-mono-num text-xs font-semibold uppercase tracking-wide"
          style={{
            backgroundColor: verdict.bg,
            color: verdict.text,
            borderColor: verdict.border,
          }}
        >
          {verdict.label}
        </span>
      </div>

      {/* Key numeric readouts */}
      <div className="mt-3 grid grid-cols-3 gap-2">
        <div className="rounded border border-[#21262D] bg-[#0D1117] px-2.5 py-2">
          <div className="text-[11px] text-[#9BA3AF]">Cosine</div>
          <div className="font-mono-num mt-0.5 text-sm font-semibold text-[#E6EDF3]">
            {outcome.matched_entry
              ? outcome.matched_entry.cosine_similarity.toFixed(4)
              : "—"}
          </div>
        </div>
        <div className="rounded border border-[#21262D] bg-[#0D1117] px-2.5 py-2">
          <div className="text-[11px] text-[#9BA3AF]">Latency</div>
          <div className="font-mono-num mt-0.5 text-sm font-semibold text-[#E6EDF3]">
            {outcome.total_latency_ms < 100
              ? `${outcome.total_latency_ms.toFixed(1)} ms`
              : `${Math.round(outcome.total_latency_ms)} ms`}
          </div>
        </div>
        <div className="rounded border border-[#21262D] bg-[#0D1117] px-2.5 py-2">
          <div className="text-[11px] text-[#9BA3AF]">Save / 100K</div>
          <div className="font-mono-num mt-0.5 text-sm font-semibold text-[#22C55E]">
            ${savings100k.toFixed(0)}
          </div>
        </div>
      </div>

      {/* Response body */}
      <div className="mt-3 rounded border border-[#21262D] bg-[#0D1117] p-3">
        <div className="mb-1 text-[11px] font-medium text-[#9BA3AF]">
          {outcome.hit ? "Returned cached answer" : "Routing outcome"}
        </div>
        <p className="text-sm leading-relaxed text-[#E6EDF3]">
          {outcome.response_text}
        </p>
        {outcome.matched_entry && (
          <div className="mt-2 flex flex-wrap gap-2 border-t border-[#21262D] pt-2 font-mono-num text-[11px] text-[#9BA3AF]">
            <span>Key: {outcome.matched_entry.query_raw}</span>
            <span>Tenant: {outcome.matched_entry.tenant_id}</span>
            <span>KB v{outcome.matched_entry.kb_version}</span>
          </div>
        )}
      </div>

      {/* Mismatch reasons */}
      {outcome.mismatch_reasons.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5" role={outcome.is_poisoned ? "alert" : undefined}>
          {outcome.mismatch_reasons.map((code) => (
            <span
              key={code}
              className="btn-nowrap rounded border px-2 py-0.5 text-[11px] font-medium"
              style={{
                backgroundColor: outcome.is_poisoned
                  ? "rgba(248, 81, 73, 0.14)"
                  : "rgba(227, 179, 65, 0.12)",
                borderColor: outcome.is_poisoned
                  ? "rgba(248, 81, 73, 0.5)"
                  : "rgba(227, 179, 65, 0.45)",
                color: outcome.is_poisoned ? "#FF7B72" : "#E3B341",
              }}
            >
              {MISMATCH_LABELS[code] || code}
            </span>
          ))}
        </div>
      )}

      {/* 4-Layer status rows */}
      <div className="mt-auto pt-4">
        <div className="space-y-1.5">
          {outcome.layers.map((layer) => (
            <div
              key={layer.layer}
              className="flex items-start justify-between gap-2 rounded border border-[#21262D] bg-[#0D1117]/70 px-2.5 py-1.5 text-xs"
            >
              <div className="min-w-0">
                <span className="font-medium text-[#E6EDF3]">{layer.label}</span>
                <p className="mt-0.5 text-[11px] text-[#9BA3AF]">
                  {layer.detail}
                </p>
              </div>
              <span
                className="btn-nowrap rounded border border-[#30363D] px-1.5 py-0.5 font-mono-num text-[10px] uppercase"
                style={{
                  color:
                    layer.status === "hit"
                      ? "#22C55E"
                      : layer.status === "blocked"
                        ? "#F85149"
                        : layer.status === "active"
                          ? "#38BDF8"
                          : "#9BA3AF",
                }}
              >
                {layer.status}
              </span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
