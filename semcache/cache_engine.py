"""Sequential four-layer lookup engine and live Naive vs Guarded comparator."""

from __future__ import annotations

import time

from semcache.config import EMBEDDING_MODEL_ID, PricingPreset, get_preset
from semcache.embeddings import embed_text
from semcache.guards import (
    compare_signatures,
    compute_embedding_hash,
    compute_query_hash,
    detect_sensitive_no_cache,
    extract_signature,
    normalize_query,
)
from semcache.models import (
    CacheCandidateSummary,
    HardSlotSignature,
    LayerSummary,
    LookupResponse,
    ModeOutcome,
    WaterfallStage,
)
from semcache.storage import StorageBackend, StoredEntry


def _miss_cost_usd(preset: PricingPreset, prefix_aligned: bool, embed_hit: bool) -> float:
    cached_tokens = (
        preset.avg_cached_prefix_tokens
        if (prefix_aligned and preset.avg_cached_prefix_tokens >= preset.min_prefix_tokens)
        else 0
    )
    uncached_tokens = max(0, preset.avg_input_tokens - cached_tokens)
    input_cost = (
        uncached_tokens * preset.uncached_input_per_1m
        + cached_tokens * preset.cached_input_per_1m
    ) / 1_000_000.0
    output_cost = (preset.avg_output_tokens * preset.output_per_1m) / 1_000_000.0
    embed_cost = 0.0 if embed_hit else (32.0 * preset.embed_per_1m) / 1_000_000.0
    return input_cost + output_cost + embed_cost


def _uncached_baseline_ms(preset: PricingPreset) -> float:
    decode_ms = preset.avg_output_tokens * preset.tpot_ms_per_token
    return round(
        preset.rewrite_ms
        + preset.embed_miss_ms
        + preset.rerank_ms
        + preset.ttft_uncached_ms
        + decode_ms,
        2,
    )


def _to_candidate_summary(
    entry: StoredEntry,
    mismatches: list[str],
) -> CacheCandidateSummary:
    return CacheCandidateSummary(
        id=entry.id,
        tenant_id=entry.tenant_id,
        kb_version=entry.kb_version,
        query_raw=entry.query_raw,
        response_text=entry.response_text,
        cosine_similarity=round(entry.cosine_similarity, 4),
        entity_sig=entry.entity_sig,
        temporal_sig=entry.temporal_sig,
        action_sig=entry.action_sig,
        is_expired=entry.is_expired,
        mismatch_reasons=mismatches,
    )


def _build_waterfall(
    *,
    preset: PricingPreset,
    prefix_aligned: bool,
    exact_hit: bool,
    semantic_hit: bool,
    embed_hit: bool,
    blocked_by_guard: bool,
    no_cache: bool,
    exact_ms: float,
    embed_ms: float,
    vector_ms: float,
    guard_ms: float,
) -> tuple[list[WaterfallStage], float, float, float]:
    prefix_active = (
        prefix_aligned and preset.avg_cached_prefix_tokens >= preset.min_prefix_tokens
    )
    decode_ms = round(preset.avg_output_tokens * preset.tpot_ms_per_token, 2)
    stages: list[WaterfallStage] = []

    if no_cache:
        stages.extend(
            [
                WaterfallStage(
                    stage="guard",
                    label="PII / Mutation Gate",
                    duration_ms=round(guard_ms, 3),
                    source="measured",
                    status="blocked",
                    note="Sensitive pattern detected; cache read and write bypassed.",
                ),
                WaterfallStage(
                    stage="rewrite",
                    label="Query Rewrite",
                    duration_ms=preset.rewrite_ms,
                    source="modeled",
                    status="active",
                    note="Provider preset latency for fresh request routing.",
                ),
                WaterfallStage(
                    stage="embed",
                    label="Embedding Compute",
                    duration_ms=preset.embed_miss_ms,
                    source="modeled",
                    status="active",
                    note="Not cached due to no_cache policy.",
                ),
                WaterfallStage(
                    stage="rerank",
                    label="Retrieval & Rerank",
                    duration_ms=preset.rerank_ms,
                    source="modeled",
                    status="active",
                    note="Fresh grounded retrieval pass.",
                ),
                WaterfallStage(
                    stage="ttft",
                    label="LLM TTFT",
                    duration_ms=preset.ttft_prefix_cached_ms if prefix_active else preset.ttft_uncached_ms,
                    source="modeled",
                    status="active",
                    note="Prefix cache applied." if prefix_active else "Full uncached prefill.",
                ),
                WaterfallStage(
                    stage="tpot",
                    label=f"Decode TPOT ({preset.avg_output_tokens} tok)",
                    duration_ms=decode_ms,
                    source="modeled",
                    status="active",
                    note=f"{preset.tpot_ms_per_token} ms/token preset.",
                ),
            ]
        )
    elif exact_hit:
        stages.extend(
            [
                WaterfallStage(
                    stage="exact",
                    label="L1 Exact SHA-256",
                    duration_ms=round(exact_ms, 3),
                    source="measured",
                    status="hit",
                    note="Tenant + KB-version + normalized query matched.",
                ),
                WaterfallStage(
                    stage="embed",
                    label="L3 Embedding",
                    duration_ms=0.0,
                    source="measured",
                    status="skipped",
                    note="Skipped after L1 exact hit.",
                ),
                WaterfallStage(
                    stage="vector",
                    label="L2 Vector Scan",
                    duration_ms=0.0,
                    source="measured",
                    status="skipped",
                    note="Skipped after L1 exact hit.",
                ),
                WaterfallStage(
                    stage="ttft",
                    label="LLM TTFT",
                    duration_ms=0.0,
                    source="modeled",
                    status="skipped",
                    note="Upstream LLM call avoided.",
                ),
                WaterfallStage(
                    stage="tpot",
                    label="Decode TPOT",
                    duration_ms=0.0,
                    source="modeled",
                    status="skipped",
                    note="Cached answer streamed directly.",
                ),
            ]
        )
    elif semantic_hit:
        stages.extend(
            [
                WaterfallStage(
                    stage="exact",
                    label="L1 Exact SHA-256",
                    duration_ms=round(exact_ms, 3),
                    source="measured",
                    status="miss",
                    note="No identical key match.",
                ),
                WaterfallStage(
                    stage="embed",
                    label="L3 Embedding Cache" if embed_hit else "L3 Embedding Compute",
                    duration_ms=round(embed_ms, 3),
                    source="measured",
                    status="hit" if embed_hit else "miss",
                    note="Vector reused from L3 cache." if embed_hit else "Computed and stored in L3 cache.",
                ),
                WaterfallStage(
                    stage="vector",
                    label="L2 Vector Search",
                    duration_ms=round(vector_ms, 3),
                    source="measured",
                    status="hit",
                    note="Cosine candidate met threshold.",
                ),
                WaterfallStage(
                    stage="guard",
                    label="Hard-Slot Guard",
                    duration_ms=round(guard_ms, 3),
                    source="measured",
                    status="hit",
                    note="Signature validated." if guard_ms > 0 else "Disabled in Naive mode.",
                ),
                WaterfallStage(
                    stage="ttft",
                    label="LLM TTFT",
                    duration_ms=0.0,
                    source="modeled",
                    status="skipped",
                    note="Upstream LLM call avoided.",
                ),
                WaterfallStage(
                    stage="tpot",
                    label="Decode TPOT",
                    duration_ms=0.0,
                    source="modeled",
                    status="skipped",
                    note="Cached answer returned directly.",
                ),
            ]
        )
    else:
        stages.extend(
            [
                WaterfallStage(
                    stage="exact",
                    label="L1 Exact SHA-256",
                    duration_ms=round(exact_ms, 3),
                    source="measured",
                    status="miss",
                    note="No identical key match.",
                ),
                WaterfallStage(
                    stage="embed",
                    label="L3 Embedding Cache" if embed_hit else "L3 Embedding Compute",
                    duration_ms=round(embed_ms, 3),
                    source="measured",
                    status="hit" if embed_hit else "miss",
                    note="Vector reused from L3 cache." if embed_hit else "Computed and stored in L3 cache.",
                ),
                WaterfallStage(
                    stage="vector",
                    label="L2 Vector Search",
                    duration_ms=round(vector_ms, 3),
                    source="measured",
                    status="blocked" if blocked_by_guard else "miss",
                    note="Candidate rejected by guard." if blocked_by_guard else "No entry above threshold.",
                ),
                WaterfallStage(
                    stage="guard",
                    label="Hard-Slot Guard",
                    duration_ms=round(guard_ms, 3),
                    source="measured",
                    status="blocked" if blocked_by_guard else "active",
                    note="Prevented cache poisoning." if blocked_by_guard else "Slots checked.",
                ),
                WaterfallStage(
                    stage="rewrite",
                    label="Query Rewrite",
                    duration_ms=preset.rewrite_ms,
                    source="modeled",
                    status="active",
                    note="Fallback RAG rewrite preset.",
                ),
                WaterfallStage(
                    stage="rerank",
                    label="Retrieval & Rerank",
                    duration_ms=preset.rerank_ms,
                    source="modeled",
                    status="active",
                    note="Fallback hybrid retrieval preset.",
                ),
                WaterfallStage(
                    stage="ttft",
                    label="LLM TTFT",
                    duration_ms=preset.ttft_prefix_cached_ms if prefix_active else preset.ttft_uncached_ms,
                    source="modeled",
                    status="active",
                    note="L4 prefix cache hit." if prefix_active else "Uncached prompt prefill.",
                ),
                WaterfallStage(
                    stage="tpot",
                    label=f"Decode TPOT ({preset.avg_output_tokens} tok)",
                    duration_ms=decode_ms,
                    source="modeled",
                    status="active",
                    note=f"{preset.tpot_ms_per_token} ms/token preset.",
                ),
            ]
        )

    measured_ms = round(sum(s.duration_ms for s in stages if s.source == "measured"), 3)
    modeled_ms = round(sum(s.duration_ms for s in stages if s.source == "modeled"), 2)
    total_ms = round(measured_ms + modeled_ms, 2)
    return stages, measured_ms, modeled_ms, total_ms


async def run_live_lookup(
    storage: StorageBackend,
    workspace_id: str,
    query_raw: str,
    tenant_id: str,
    naive_threshold: float,
    guarded_threshold: float,
    preset_id: str,
    prefix_aligned: bool = True,
) -> LookupResponse:
    """Execute side-by-side Naive vs Guarded 4-layer lookup with measured/modeled timings."""
    preset = get_preset(preset_id)
    active_kb_version = await storage.ensure_workspace(workspace_id)
    query_norm = normalize_query(query_raw)
    query_hash = compute_query_hash(tenant_id, active_kb_version, query_norm)
    emb_hash = compute_embedding_hash(EMBEDDING_MODEL_ID, query_norm)
    req_sig = extract_signature(query_raw, tenant_id, active_kb_version)

    t0 = time.perf_counter()
    no_cache, no_cache_reason = detect_sensitive_no_cache(query_raw)
    guard_detect_ms = (time.perf_counter() - t0) * 1000.0

    baseline_cost_usd = _miss_cost_usd(preset, prefix_aligned=False, embed_hit=False)
    baseline_ms = _uncached_baseline_ms(preset)
    prefix_active = (
        prefix_aligned and preset.avg_cached_prefix_tokens >= preset.min_prefix_tokens
    )

    if no_cache:
        wf, m_ms, mod_ms, tot_ms = _build_waterfall(
            preset=preset,
            prefix_aligned=prefix_aligned,
            exact_hit=False,
            semantic_hit=False,
            embed_hit=False,
            blocked_by_guard=False,
            no_cache=True,
            exact_ms=0.0,
            embed_ms=0.0,
            vector_ms=0.0,
            guard_ms=guard_detect_ms,
        )
        miss_cost = _miss_cost_usd(preset, prefix_aligned=prefix_aligned, embed_hit=False)
        bypass_layers = [
            LayerSummary(layer="L1_EXACT", label="L1 Exact Query", status="bypassed", detail="Blocked by no_cache rule."),
            LayerSummary(layer="L3_EMBEDDING", label="L3 Embedding", status="bypassed", detail="Not cached to avoid persisting PII."),
            LayerSummary(layer="L2_SEMANTIC", label="L2 Semantic", status="bypassed", detail="Skipped for sensitive or mutating request."),
            LayerSummary(
                layer="L4_PREFIX",
                label="L4 Prefix Cache",
                status="active" if prefix_active else "miss",
                detail="Static prefix reused upstream." if prefix_active else "Dynamic prefix blocks cache.",
            ),
        ]
        outcome_base = ModeOutcome(
            mode="guarded",
            verdict="NO_CACHE",
            hit=False,
            is_poisoned=False,
            threshold=guarded_threshold,
            matched_entry=None,
            response_text="Shared pre-cache security gate bypassed both Naive and Guarded paths for sensitive PII or live mutations. Routed straight to upstream model.",
            mismatch_reasons=[no_cache_reason] if no_cache_reason else ["no_cache"],
            layers=bypass_layers,
            waterfall=wf,
            total_latency_ms=tot_ms,
            measured_latency_ms=m_ms,
            modeled_latency_ms=mod_ms,
            cost_usd_per_query=round(miss_cost, 6),
            cost_usd_per_100k=round(miss_cost * 100_000.0, 2),
            embedding_cache_hit=False,
            prefix_cache_active=prefix_active,
        )
        return LookupResponse(
            workspace_id=workspace_id,
            active_kb_version=active_kb_version,
            query_raw=query_raw,
            query_norm=query_norm,
            query_hash=query_hash,
            embedding_hash=emb_hash,
            no_cache=True,
            no_cache_reason=no_cache_reason,
            request_signature=HardSlotSignature(
                tenant_id=req_sig.tenant_id,
                kb_version=req_sig.kb_version,
                entity_sig=req_sig.entity_sig,
                temporal_sig=req_sig.temporal_sig,
                action_sig=req_sig.action_sig,
            ),
            preset_id=preset.id,
            preset_label=preset.label,
            naive=outcome_base.model_copy(update={"mode": "naive", "threshold": naive_threshold}),
            guarded=outcome_base,
            top_candidates=[],
            uncached_baseline_usd_100k=round(baseline_cost_usd * 100_000.0, 2),
            uncached_baseline_ms=baseline_ms,
        )

    # L1 Exact lookup (Guarded path short-circuits L3 and L2 on an exact hit)
    t_exact = time.perf_counter()
    exact_entry = await storage.exact_lookup(workspace_id, tenant_id.strip().lower(), active_kb_version, query_hash)
    exact_ms = (time.perf_counter() - t_exact) * 1000.0

    # L3 Embedding cache lookup / compute.
    # When Guarded hits L1 exactly, we compute the vector in memory for the Naive side-by-side
    # panel without persisting a redundant L3 entry.
    t_emb = time.perf_counter()
    if exact_entry is not None:
        embed_hit = False
        query_vec = embed_text(query_norm)
    else:
        cached_vec = await storage.get_embedding(workspace_id, EMBEDDING_MODEL_ID, emb_hash)
        if cached_vec is not None:
            embed_hit = True
            query_vec = cached_vec
        else:
            embed_hit = False
            query_vec = embed_text(query_norm)
            await storage.put_embedding(workspace_id, EMBEDDING_MODEL_ID, emb_hash, query_vec)
    embed_ms = (time.perf_counter() - t_emb) * 1000.0

    # L2 Semantic vector scan
    t_vec = time.perf_counter()
    candidates = await storage.search_semantic(workspace_id, query_vec, limit=12)
    vector_ms = (time.perf_counter() - t_vec) * 1000.0

    # Evaluate hard-slot signatures on every candidate
    t_guard = time.perf_counter()
    evaluated: list[tuple[StoredEntry, list[str]]] = []
    for entry in candidates:
        mismatches = compare_signatures(
            req_sig=req_sig,
            entry_tenant_id=entry.tenant_id,
            entry_kb_version=entry.kb_version,
            entry_entity_sig=entry.entity_sig,
            entry_temporal_sig=entry.temporal_sig,
            entry_action_sig=entry.action_sig,
            is_expired=entry.is_expired,
        )
        evaluated.append((entry, mismatches))
    guard_ms = guard_detect_ms + (time.perf_counter() - t_guard) * 1000.0

    top_candidate_summaries = [
        _to_candidate_summary(entry, mismatches) for entry, mismatches in evaluated[:6]
    ]

    # --- Naive Mode evaluation ---
    # Naive ignores tenant_id, kb_version, entity_sig, temporal_sig, action_sig, and TTL expiry.
    # On exact cosine ties (e.g. identical text across two tenants), surface the cross-tenant
    # collision candidate so the risk is not masked by arbitrary tie ordering.
    naive_best = evaluated[0] if evaluated else None
    if evaluated:
        top_sim = evaluated[0][0].cosine_similarity
        tie_mismatched = [
            pair
            for pair in evaluated
            if abs(pair[0].cosine_similarity - top_sim) < 1e-4 and pair[1]
        ]
        if tie_mismatched and exact_entry is None:
            naive_best = tie_mismatched[0]
    naive_hit = False
    naive_poisoned = False
    naive_verdict = "MISS"
    naive_match_summary: CacheCandidateSummary | None = None
    naive_mismatches: list[str] = []
    naive_response = "Cache miss. Routed to upstream LLM with fresh retrieval."

    if naive_best and naive_best[0].cosine_similarity >= naive_threshold:
        n_entry, n_mismatches = naive_best
        naive_hit = True
        naive_match_summary = _to_candidate_summary(n_entry, n_mismatches)
        naive_mismatches = n_mismatches
        naive_response = n_entry.response_text
        if n_mismatches:
            naive_poisoned = True
            naive_verdict = "POISON_HIT"
        elif exact_entry is not None and n_entry.id == exact_entry.id:
            naive_verdict = "EXACT_HIT"
        else:
            naive_verdict = "SEMANTIC_HIT"

    n_wf, n_m_ms, n_mod_ms, n_tot_ms = _build_waterfall(
        preset=preset,
        prefix_aligned=prefix_aligned,
        exact_hit=(naive_verdict == "EXACT_HIT"),
        semantic_hit=(naive_verdict in ("SEMANTIC_HIT", "POISON_HIT")),
        embed_hit=embed_hit,
        blocked_by_guard=False,
        no_cache=False,
        exact_ms=exact_ms,
        embed_ms=embed_ms,
        vector_ms=vector_ms,
        guard_ms=0.0,
    )
    naive_cost = 0.0 if naive_hit else _miss_cost_usd(preset, prefix_aligned, embed_hit)
    naive_layers = [
        LayerSummary(
            layer="L1_EXACT",
            label="L1 Exact Query",
            status="hit" if naive_verdict == "EXACT_HIT" else "miss",
            detail="Key matched." if naive_verdict == "EXACT_HIT" else "No exact key match.",
        ),
        LayerSummary(
            layer="L3_EMBEDDING",
            label="L3 Embedding",
            status="bypassed" if naive_verdict == "EXACT_HIT" else ("hit" if embed_hit else "miss"),
            detail="Skipped." if naive_verdict == "EXACT_HIT" else ("Vector reused." if embed_hit else "Vector computed."),
        ),
        LayerSummary(
            layer="L2_SEMANTIC",
            label="L2 Semantic (Naive)",
            status="hit" if naive_verdict in ("SEMANTIC_HIT", "POISON_HIT") else "miss",
            detail=(
                f"Served wrong entry ({', '.join(naive_mismatches)})"
                if naive_poisoned
                else (
                    f"Matched at cosine {naive_match_summary.cosine_similarity:.3f}"
                    if naive_match_summary
                    else f"Below threshold {naive_threshold:.2f}"
                )
            ),
        ),
        LayerSummary(
            layer="L4_PREFIX",
            label="L4 Prefix Cache",
            status="bypassed" if naive_hit else ("active" if prefix_active else "miss"),
            detail="Not needed on cache hit." if naive_hit else ("Static prefix active." if prefix_active else "Prefix invalidated."),
        ),
    ]

    naive_outcome = ModeOutcome(
        mode="naive",
        verdict=naive_verdict,
        hit=naive_hit,
        is_poisoned=naive_poisoned,
        threshold=naive_threshold,
        matched_entry=naive_match_summary,
        response_text=naive_response,
        mismatch_reasons=naive_mismatches,
        layers=naive_layers,
        waterfall=n_wf,
        total_latency_ms=n_tot_ms,
        measured_latency_ms=n_m_ms,
        modeled_latency_ms=n_mod_ms,
        cost_usd_per_query=round(naive_cost, 6),
        cost_usd_per_100k=round(naive_cost * 100_000.0, 2),
        embedding_cache_hit=embed_hit,
        prefix_cache_active=prefix_active and not naive_hit,
    )

    # --- Guarded Mode evaluation ---
    guarded_hit = False
    guarded_verdict = "MISS"
    guarded_match_summary: CacheCandidateSummary | None = None
    guarded_mismatches: list[str] = []
    guarded_blocked = False
    guarded_response = "Cache miss. Guard routed safely to upstream LLM with fresh retrieval."

    if exact_entry is not None:
        guarded_hit = True
        guarded_verdict = "EXACT_HIT"
        guarded_match_summary = _to_candidate_summary(
            StoredEntry(**{**exact_entry.__dict__, "cosine_similarity": 1.0}),
            [],
        )
        guarded_response = exact_entry.response_text
    else:
        for entry, mismatches in evaluated:
            if entry.cosine_similarity < guarded_threshold:
                break
            if not mismatches:
                guarded_hit = True
                guarded_verdict = "SEMANTIC_HIT"
                guarded_match_summary = _to_candidate_summary(entry, [])
                guarded_response = entry.response_text
                await storage.increment_hit(workspace_id, entry.id)
                break
            guarded_blocked = True
            if not guarded_mismatches:
                guarded_mismatches = mismatches
        if not guarded_hit and guarded_blocked:
            guarded_verdict = "BLOCKED_MISS"

    g_wf, g_m_ms, g_mod_ms, g_tot_ms = _build_waterfall(
        preset=preset,
        prefix_aligned=prefix_aligned,
        exact_hit=(guarded_verdict == "EXACT_HIT"),
        semantic_hit=(guarded_verdict == "SEMANTIC_HIT"),
        embed_hit=embed_hit,
        blocked_by_guard=guarded_blocked and not guarded_hit,
        no_cache=False,
        exact_ms=exact_ms,
        embed_ms=embed_ms,
        vector_ms=vector_ms,
        guard_ms=guard_ms,
    )
    guarded_cost = 0.0 if guarded_hit else _miss_cost_usd(preset, prefix_aligned, embed_hit)
    guarded_layers = [
        LayerSummary(
            layer="L1_EXACT",
            label="L1 Exact Query",
            status="hit" if guarded_verdict == "EXACT_HIT" else "miss",
            detail="Tenant + KB-version SHA-256 matched." if guarded_verdict == "EXACT_HIT" else "No exact key match.",
        ),
        LayerSummary(
            layer="L3_EMBEDDING",
            label="L3 Embedding",
            status="bypassed" if guarded_verdict == "EXACT_HIT" else ("hit" if embed_hit else "miss"),
            detail="Skipped." if guarded_verdict == "EXACT_HIT" else ("Vector reused." if embed_hit else "Vector computed."),
        ),
        LayerSummary(
            layer="L2_SEMANTIC",
            label="L2 Semantic (Guarded)",
            status="hit" if guarded_verdict == "SEMANTIC_HIT" else ("blocked" if guarded_verdict == "BLOCKED_MISS" else "miss"),
            detail=(
                f"Safe match at cosine {guarded_match_summary.cosine_similarity:.3f}"
                if guarded_verdict == "SEMANTIC_HIT" and guarded_match_summary
                else (
                    f"Blocked unsafe candidate ({', '.join(guarded_mismatches)})"
                    if guarded_verdict == "BLOCKED_MISS"
                    else f"No safe match >= {guarded_threshold:.2f}"
                )
            ),
        ),
        LayerSummary(
            layer="L4_PREFIX",
            label="L4 Prefix Cache",
            status="bypassed" if guarded_hit else ("active" if prefix_active else "miss"),
            detail="Not needed on cache hit." if guarded_hit else ("Static prefix active on fallback." if prefix_active else "Prefix invalidated."),
        ),
    ]

    guarded_outcome = ModeOutcome(
        mode="guarded",
        verdict=guarded_verdict,
        hit=guarded_hit,
        is_poisoned=False,
        threshold=guarded_threshold,
        matched_entry=guarded_match_summary,
        response_text=guarded_response,
        mismatch_reasons=guarded_mismatches,
        layers=guarded_layers,
        waterfall=g_wf,
        total_latency_ms=g_tot_ms,
        measured_latency_ms=g_m_ms,
        modeled_latency_ms=g_mod_ms,
        cost_usd_per_query=round(guarded_cost, 6),
        cost_usd_per_100k=round(guarded_cost * 100_000.0, 2),
        embedding_cache_hit=embed_hit,
        prefix_cache_active=prefix_active and not guarded_hit,
    )

    return LookupResponse(
        workspace_id=workspace_id,
        active_kb_version=active_kb_version,
        query_raw=query_raw,
        query_norm=query_norm,
        query_hash=query_hash,
        embedding_hash=emb_hash,
        no_cache=False,
        no_cache_reason=None,
        request_signature=HardSlotSignature(
            tenant_id=req_sig.tenant_id,
            kb_version=req_sig.kb_version,
            entity_sig=req_sig.entity_sig,
            temporal_sig=req_sig.temporal_sig,
            action_sig=req_sig.action_sig,
        ),
        preset_id=preset.id,
        preset_label=preset.label,
        naive=naive_outcome,
        guarded=guarded_outcome,
        top_candidates=top_candidate_summaries,
        uncached_baseline_usd_100k=round(baseline_cost_usd * 100_000.0, 2),
        uncached_baseline_ms=baseline_ms,
    )
