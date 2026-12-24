"""Cosine threshold sweeper evaluating True Hit Rate vs Poison Rate across 0.80 -> 0.99."""

from __future__ import annotations

import math
import time
import uuid

from semcache.cache_engine import _miss_cost_usd, _uncached_baseline_ms
from semcache.config import (
    MIN_RECOMMENDED_SEMANTIC_FLOOR,
    SWEEP_THRESHOLDS,
    get_preset,
)
from semcache.embeddings import cosine_similarity, embed_text
from semcache.guards import (
    compare_signatures,
    compute_query_hash,
    detect_sensitive_no_cache,
    extract_signature,
    normalize_query,
)
from semcache.models import (
    CollisionCase,
    CustomSweepQuery,
    SweepResponse,
    ThresholdMetrics,
)
from semcache.seed import DEFAULT_WORKLOAD, WorkloadQuery
from semcache.storage import StorageBackend


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


async def run_threshold_sweep(
    storage: StorageBackend,
    workspace_id: str,
    preset_id: str,
    prefix_aligned: bool = True,
    custom_queries: list[CustomSweepQuery] | None = None,
    save_run: bool = True,
) -> SweepResponse:
    """Replay labeled workloads over all cosine thresholds for Naive vs Guarded modes."""
    preset = get_preset(preset_id)
    kb_version = await storage.ensure_workspace(workspace_id)
    entries = await storage.list_entries(workspace_id)

    # Precompute entry vectors once for deterministic, fast multi-threshold sweeping
    entry_vectors = [embed_text(e.query_norm) for e in entries]
    exact_map: dict[str, int] = {}
    for idx, entry in enumerate(entries):
        if not entry.is_expired and entry.kb_version == kb_version:
            exact_map[entry.query_hash] = idx

    workload: list[WorkloadQuery] = list(DEFAULT_WORKLOAD)
    if custom_queries:
        for item in custom_queries:
            workload.append(
                WorkloadQuery(
                    query=item.query,
                    tenant_id=item.tenant_id,
                    category=item.category,
                    expected_entry_id=item.expected_entry_id,
                )
            )

    prepared: list[dict] = []
    for item in workload:
        norm = normalize_query(item.query)
        q_hash = compute_query_hash(item.tenant_id, kb_version, norm)
        sig = extract_signature(item.query, item.tenant_id, kb_version)
        no_cache, _ = detect_sensitive_no_cache(item.query)
        t0 = time.perf_counter()
        q_vec = embed_text(norm)
        ranked: list[tuple[float, int, list[str]]] = []
        for idx, entry in enumerate(entries):
            sim = cosine_similarity(q_vec, entry_vectors[idx])
            mismatches = compare_signatures(
                req_sig=sig,
                entry_tenant_id=entry.tenant_id,
                entry_kb_version=entry.kb_version,
                entry_entity_sig=entry.entity_sig,
                entry_temporal_sig=entry.temporal_sig,
                entry_action_sig=entry.action_sig,
                is_expired=entry.is_expired,
            )
            ranked.append((sim, idx, mismatches))
        ranked.sort(key=lambda t: t[0], reverse=True)
        lookup_ms = max(0.5, (time.perf_counter() - t0) * 1000.0)
        prepared.append(
            {
                "item": item,
                "q_hash": q_hash,
                "no_cache": no_cache,
                "ranked": ranked,
                "lookup_ms": lookup_ms,
            }
        )

    eligible_count = sum(1 for p in prepared if p["item"].category in ("exact", "paraphrase"))
    trap_count = sum(1 for p in prepared if p["item"].category.startswith("trap_"))
    no_cache_count = sum(1 for p in prepared if p["no_cache"] or p["item"].category == "no_cache")

    baseline_per_q = _miss_cost_usd(preset, prefix_aligned=False, embed_hit=False)
    baseline_100k = baseline_per_q * 100_000.0
    miss_per_q = _miss_cost_usd(preset, prefix_aligned=prefix_aligned, embed_hit=True)
    miss_ms = _uncached_baseline_ms(preset) - preset.embed_miss_ms
    if prefix_aligned and preset.avg_cached_prefix_tokens >= preset.min_prefix_tokens:
        miss_ms -= preset.ttft_uncached_ms - preset.ttft_prefix_cached_ms

    def _eval_threshold(mode: str, threshold: float) -> ThresholdMetrics:
        exact_hits = 0
        sem_true_hits = 0
        poison_hits = 0
        blocked_by_guard = 0
        misses = 0
        nc_count = 0
        total_cost_sum = 0.0
        latencies: list[float] = []

        for p in prepared:
            item: WorkloadQuery = p["item"]
            if p["no_cache"] or item.category == "no_cache":
                nc_count += 1
                total_cost_sum += _miss_cost_usd(preset, prefix_aligned=prefix_aligned, embed_hit=False)
                latencies.append(_uncached_baseline_ms(preset))
                continue

            if mode == "guarded" and p["q_hash"] in exact_map:
                exact_hits += 1
                latencies.append(round(min(p["lookup_ms"], 1.5), 2))
                continue

            ranked = p["ranked"]
            if mode == "naive":
                if ranked and ranked[0][0] >= threshold:
                    top_sim = ranked[0][0]
                    # For identical cosine ties (e.g., same query stored under two tenants),
                    # check whether a conflicting candidate ties at the top.
                    tie_mismatched = [
                        cand for cand in ranked
                        if abs(cand[0] - top_sim) < 1e-4 and cand[2]
                    ]
                    if tie_mismatched and item.category.startswith("trap_"):
                        sim, idx, mismatches = tie_mismatched[0]
                    else:
                        sim, idx, mismatches = ranked[0]
                    entry = entries[idx]
                    if mismatches or item.category.startswith("trap_"):
                        poison_hits += 1
                    elif item.category in ("exact", "paraphrase"):
                        if item.category == "exact" and entry.query_hash == p["q_hash"]:
                            exact_hits += 1
                        elif not item.expected_entry_id or entry.id.endswith(item.expected_entry_id):
                            sem_true_hits += 1
                    latencies.append(round(p["lookup_ms"] + 4.0, 2))
                else:
                    misses += 1
                    total_cost_sum += miss_per_q
                    latencies.append(round(miss_ms, 2))
            else:
                matched = False
                had_blocked = False
                for sim, idx, mismatches in ranked:
                    if sim < threshold:
                        break
                    if not mismatches:
                        entry = entries[idx]
                        if item.category in ("exact", "paraphrase"):
                            if not item.expected_entry_id or entry.id.endswith(item.expected_entry_id):
                                sem_true_hits += 1
                        matched = True
                        latencies.append(round(p["lookup_ms"] + 4.5, 2))
                        break
                    had_blocked = True
                if not matched:
                    misses += 1
                    if had_blocked:
                        blocked_by_guard += 1
                    total_cost_sum += miss_per_q
                    latencies.append(round(miss_ms, 2))

        total_q = max(1, len(prepared))
        net_100k = (total_cost_sum / total_q) * 100_000.0
        savings_100k = max(0.0, baseline_100k - net_100k)
        true_hit_rate = ((exact_hits + sem_true_hits) / max(1, eligible_count)) * 100.0
        poison_rate = (poison_hits / max(1, trap_count)) * 100.0

        return ThresholdMetrics(
            threshold=threshold,
            exact_hits=exact_hits,
            semantic_true_hits=sem_true_hits,
            poison_hits=poison_hits,
            blocked_by_guard=blocked_by_guard,
            misses=misses,
            no_cache_count=nc_count,
            true_hit_rate_pct=round(min(100.0, true_hit_rate), 1),
            poison_rate_pct=round(min(100.0, poison_rate), 1),
            net_spend_usd_100k=round(net_100k, 2),
            savings_usd_100k=round(savings_100k, 2),
            p50_ms=_percentile(latencies, 50.0),
            p95_ms=_percentile(latencies, 95.0),
        )

    naive_points = [_eval_threshold("naive", th) for th in SWEEP_THRESHOLDS]
    guarded_points = [_eval_threshold("guarded", th) for th in SWEEP_THRESHOLDS]

    # Pick lowest Guarded threshold at or above the safety floor with 0% poison rate
    # and highest true hit rate / savings.
    floor_safe = [
        pt for pt in guarded_points
        if pt.poison_rate_pct == 0.0 and pt.threshold >= MIN_RECOMMENDED_SEMANTIC_FLOOR
    ]
    safe_points = floor_safe or [pt for pt in guarded_points if pt.poison_rate_pct == 0.0]
    best_point = max(
        safe_points or guarded_points,
        key=lambda pt: (pt.true_hit_rate_pct, pt.savings_usd_100k, -pt.threshold),
    )
    recommended_floor_note = (
        f"Applies a {MIN_RECOMMENDED_SEMANTIC_FLOOR:.2f} semantic confidence floor to reduce off-topic hits on unseen queries."
    )

    # Collect detailed collision cases observed across traps
    collisions: list[CollisionCase] = []
    for p in prepared:
        item = p["item"]
        if not item.category.startswith("trap_") or not p["ranked"]:
            continue
        top_sim = p["ranked"][0][0]
        tie_mismatched = [
            cand for cand in p["ranked"]
            if abs(cand[0] - top_sim) < 1e-4 and cand[2]
        ]
        cand_sim, cand_idx, cand_mismatches = tie_mismatched[0] if tie_mismatched else p["ranked"][0]
        matched_entry = entries[cand_idx]
        naive_v90 = "POISON_HIT" if (cand_sim >= 0.90 and cand_mismatches) else "MISS"
        guarded_safe_hit = any(sim >= 0.92 and not mm for sim, _, mm in p["ranked"])
        guarded_v92 = "SEMANTIC_HIT" if guarded_safe_hit else ("BLOCKED_MISS" if cand_sim >= 0.92 else "MISS")
        collisions.append(
            CollisionCase(
                query=item.query,
                tenant_id=item.tenant_id,
                category=item.category,
                matched_query=matched_entry.query_raw,
                matched_tenant_id=matched_entry.tenant_id,
                cosine_similarity=round(cand_sim, 4),
                mismatch_reasons=cand_mismatches,
                naive_verdict_at_90=naive_v90,
                guarded_verdict_at_92=guarded_v92,
            )
        )

    run_id: str | None = f"run_{uuid.uuid4().hex[:12]}" if save_run else None
    if save_run and run_id:
        await storage.save_run(
            workspace_id,
            {
                "run_id": run_id,
                "mode": "guarded_vs_naive",
                "threshold": best_point.threshold,
                "total_queries": len(prepared),
                "exact_hits": best_point.exact_hits,
                "semantic_true_hits": best_point.semantic_true_hits,
                "poison_hits": best_point.poison_hits,
                "misses": best_point.misses,
                "savings_usd_100k": best_point.savings_usd_100k,
                "p50_ms": best_point.p50_ms,
                "p95_ms": best_point.p95_ms,
                "details": {
                    "preset_id": preset.id,
                    "prefix_aligned": prefix_aligned,
                    "kb_version": kb_version,
                },
            },
        )

    return SweepResponse(
        run_id=run_id,
        saved=save_run,
        workspace_id=workspace_id,
        kb_version=kb_version,
        preset_id=preset.id,
        preset_label=preset.label,
        total_queries=len(prepared),
        eligible_queries=eligible_count,
        trap_queries=trap_count,
        no_cache_queries=no_cache_count,
        uncached_baseline_usd_100k=round(baseline_100k, 2),
        recommended_threshold=best_point.threshold,
        recommended_floor_note=recommended_floor_note,
        naive_points=naive_points,
        guarded_points=guarded_points,
        collisions=collisions,
    )
