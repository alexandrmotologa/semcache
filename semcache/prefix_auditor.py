"""Prompt prefix cache byte-alignment auditor and reordering optimizer."""

from __future__ import annotations

import math
import re

from semcache.config import get_preset
from semcache.models import AuditedBlock, PrefixAuditResponse, PromptBlock

_TOKEN_CHUNK_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically from lexical and character density."""
    if not text.strip():
        return 0
    chunks = len(_TOKEN_CHUNK_RE.findall(text))
    by_chars = math.ceil(len(text) / 4.0)
    return max(1, round((chunks * 0.65) + (by_chars * 0.35)))


def _score_layout(
    blocks: list[PromptBlock],
    min_prefix_tokens: int,
) -> tuple[int, int, str | None, list[bool]]:
    prefix_tokens = 0
    first_dynamic: str | None = None
    in_prefix = True
    flags: list[bool] = []
    for block in blocks:
        tokens = estimate_tokens(block.text)
        if in_prefix and block.volatility == "static":
            prefix_tokens += tokens
            flags.append(True)
        else:
            if in_prefix and block.volatility == "dynamic":
                first_dynamic = block.label
                in_prefix = False
            flags.append(False)
    effective = prefix_tokens if prefix_tokens >= min_prefix_tokens else 0
    return prefix_tokens, effective, first_dynamic, flags


def audit_prefix_layout(
    blocks: list[PromptBlock],
    preset_id: str,
    requests_per_month: int,
) -> PrefixAuditResponse:
    """Audit current prompt block order against optimal static-first reordering."""
    preset = get_preset(preset_id)

    token_map = {b.id: estimate_tokens(b.text) for b in blocks}
    byte_map = {b.id: len(b.text.encode("utf-8")) for b in blocks}
    total_tokens = sum(token_map.values())
    total_bytes = sum(byte_map.values())

    cur_prefix, cur_effective, first_dyn_label, cur_flags = _score_layout(
        blocks,
        preset.min_prefix_tokens,
    )

    static_blocks = [b for b in blocks if b.volatility == "static"]
    dynamic_blocks = [b for b in blocks if b.volatility == "dynamic"]
    role_order = {"system": 0, "tool": 1, "context": 2, "user": 3}
    optimal_order = sorted(
        static_blocks,
        key=lambda b: role_order.get(b.role, 9),
    ) + dynamic_blocks
    warnings: list[str] = []
    if any(b.role == "user" for b in static_blocks):
        warnings.append(
            "One or more user-role blocks are marked static and moved ahead of dynamic messages. Confirm user text is truly invariant across requests."
        )
    if cur_prefix > 0 and cur_prefix < preset.min_prefix_tokens:
        warnings.append(
            f"Current static prefix ({cur_prefix:,} tokens) is below the {preset.provider} minimum threshold ({preset.min_prefix_tokens:,} tokens), so effective cached reads are 0."
        )
    opt_prefix, opt_effective, _, opt_flags = _score_layout(
        optimal_order,
        preset.min_prefix_tokens,
    )

    opt_flag_by_id = {b.id: flag for b, flag in zip(optimal_order, opt_flags, strict=True)}

    current_audited: list[AuditedBlock] = []
    for block, is_cur_cached in zip(blocks, cur_flags, strict=True):
        invalidated_by = None
        if not is_cur_cached and block.volatility == "static" and first_dyn_label:
            invalidated_by = first_dyn_label
        current_audited.append(
            AuditedBlock(
                id=block.id,
                role=block.role,
                label=block.label,
                volatility=block.volatility,
                tokens=token_map[block.id],
                bytes=byte_map[block.id],
                cacheable_in_current=is_cur_cached,
                cacheable_in_optimal=opt_flag_by_id.get(block.id, False),
                invalidated_by=invalidated_by,
            )
        )

    optimal_audited: list[AuditedBlock] = []
    cur_flag_by_id = {b.id: flag for b, flag in zip(blocks, cur_flags, strict=True)}
    for block, is_opt_cached in zip(optimal_order, opt_flags, strict=True):
        optimal_audited.append(
            AuditedBlock(
                id=block.id,
                role=block.role,
                label=block.label,
                volatility=block.volatility,
                tokens=token_map[block.id],
                bytes=byte_map[block.id],
                cacheable_in_current=cur_flag_by_id.get(block.id, False),
                cacheable_in_optimal=is_opt_cached,
                invalidated_by=None,
            )
        )

    def _cost_per_request(effective_cached: int) -> float:
        uncached = max(0, total_tokens - effective_cached)
        return (
            (uncached * preset.uncached_input_per_1m)
            + (effective_cached * preset.cached_input_per_1m)
        ) / 1_000_000.0

    cur_req = _cost_per_request(cur_effective)
    opt_req = _cost_per_request(opt_effective)
    savings_req = max(0.0, cur_req - opt_req)

    return PrefixAuditResponse(
        preset_id=preset.id,
        preset_label=preset.label,
        provider=preset.provider,
        min_prefix_tokens=preset.min_prefix_tokens,
        uncached_input_per_1m=preset.uncached_input_per_1m,
        cached_input_per_1m=preset.cached_input_per_1m,
        requests_per_month=requests_per_month,
        total_tokens=total_tokens,
        total_bytes=total_bytes,
        current_prefix_tokens=cur_prefix,
        current_effective_cached_tokens=cur_effective,
        current_prefix_pct=round((cur_prefix / total_tokens) * 100.0, 1) if total_tokens else 0.0,
        current_meets_minimum=cur_prefix >= preset.min_prefix_tokens,
        optimal_prefix_tokens=opt_prefix,
        optimal_effective_cached_tokens=opt_effective,
        optimal_prefix_pct=round((opt_prefix / total_tokens) * 100.0, 1) if total_tokens else 0.0,
        optimal_meets_minimum=opt_prefix >= preset.min_prefix_tokens,
        current_cost_per_1k=round(cur_req * 1_000.0, 4),
        optimal_cost_per_1k=round(opt_req * 1_000.0, 4),
        savings_per_100k=round(savings_req * 100_000.0, 2),
        savings_per_month=round(savings_req * requests_per_month, 2),
        first_dynamic_label=first_dyn_label,
        warnings=warnings,
        current_blocks=current_audited,
        optimal_blocks=optimal_audited,
    )
