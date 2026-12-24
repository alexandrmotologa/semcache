"use client";

import type { AuditedBlock, PromptBlock } from "@/lib/types";
import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";

interface PrefixReordererProps {
  blocks: PromptBlock[];
  auditedBlocks: AuditedBlock[];
  minPrefixTokens: number;
  onMove: (index: number, delta: -1 | 1) => void;
  onToggleVolatility: (index: number) => void;
  onUpdateText: (index: number, text: string) => void;
  onUpdateLabel: (index: number, label: string) => void;
  onRemove: (index: number) => void;
}

export function PrefixReorderer({
  blocks,
  auditedBlocks,
  minPrefixTokens,
  onMove,
  onToggleVolatility,
  onUpdateText,
  onUpdateLabel,
  onRemove,
}: PrefixReordererProps) {
  const auditById = new Map(auditedBlocks.map((b) => [b.id, b]));

  return (
    <div className="space-y-2.5">
      {blocks.map((block, index) => {
        const audited = auditById.get(block.id);
        const isCached = audited?.cacheable_in_current ?? false;
        const invalidatedBy = audited?.invalidated_by;
        const tokens = audited?.tokens ?? 0;

        return (
          <div
            key={block.id}
            className="rounded-lg border border-[#30363D] bg-[#0D1117] p-3"
          >
            <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
              <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  <span className="font-mono-num shrink-0 text-[11px] text-[#7D8590]">
                    #{index + 1}
                  </span>
                  <input
                    type="text"
                    value={block.label}
                    aria-label={`Label for block ${index + 1}`}
                    onChange={(e) => onUpdateLabel(index, e.target.value)}
                    className="input-field min-w-0 flex-1 rounded px-2 py-1 text-sm font-medium"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="btn-nowrap rounded border border-[#30363D] bg-[#161B22] px-2 py-0.5 font-mono-num text-[11px] text-[#9BA3AF]">
                    {tokens.toLocaleString()} tok
                  </span>
                  {isCached ? (
                    <span className="btn-nowrap rounded border border-[#38BDF8]/45 bg-[#38BDF8]/10 px-2 py-0.5 font-mono-num text-[11px] text-[#38BDF8]">
                      Prefix Cached
                    </span>
                  ) : block.volatility === "static" && invalidatedBy ? (
                    <span className="rounded border border-[#FF7B72]/45 bg-[#F85149]/10 px-2 py-0.5 text-[11px] text-[#FF7B72]">
                      Invalidated by {invalidatedBy}
                    </span>
                  ) : null}
                </div>
              </div>

              <div className="flex shrink-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => onToggleVolatility(index)}
                  className={`btn-nowrap cursor-pointer rounded border px-2 py-1 text-xs font-medium transition-colors ${
                    block.volatility === "static"
                      ? "border-[#22C55E]/45 bg-[#22C55E]/10 text-[#22C55E] hover:bg-[#22C55E]/20"
                      : "border-[#E3B341]/45 bg-[#E3B341]/10 text-[#E3B341] hover:bg-[#E3B341]/20"
                  }`}
                >
                  {block.volatility === "static" ? "Static" : "Dynamic"}
                  <span className="sr-only"> toggle for {block.label}</span>
                </button>
                <button
                  type="button"
                  onClick={() => onMove(index, -1)}
                  disabled={index === 0}
                  aria-label={`Move ${block.label} up`}
                  className="btn-nowrap cursor-pointer rounded border border-[#30363D] bg-[#161B22] p-1.5 text-[#E6EDF3] hover:bg-[#1F2937] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => onMove(index, 1)}
                  disabled={index === blocks.length - 1}
                  aria-label={`Move ${block.label} down`}
                  className="btn-nowrap cursor-pointer rounded border border-[#30363D] bg-[#161B22] p-1.5 text-[#E6EDF3] hover:bg-[#1F2937] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => onRemove(index)}
                  disabled={blocks.length <= 1}
                  aria-label={`Remove ${block.label}`}
                  className="btn-nowrap cursor-pointer rounded border border-[#30363D] bg-[#161B22] p-1.5 text-[#9BA3AF] hover:border-[#F85149]/50 hover:text-[#F85149] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>

            <textarea
              value={block.text}
              rows={2}
              aria-label={`Text content for ${block.label}`}
              onChange={(e) => onUpdateText(index, e.target.value)}
              className="input-field mt-2 w-full rounded px-2.5 py-1.5 font-mono-num text-xs leading-relaxed text-[#E6EDF3]"
            />
          </div>
        );
      })}
      <p className="text-xs text-[#9BA3AF]">
        Provider minimum cacheable prefix: <span className="font-mono-num text-[#E6EDF3]">{minPrefixTokens.toLocaleString()}</span> tokens.
      </p>
    </div>
  );
}
