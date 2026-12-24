"""Pydantic v2 contracts for the semcache API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from semcache.config import (
    DEFAULT_GUARDED_THRESHOLD,
    DEFAULT_NAIVE_THRESHOLD,
    DEFAULT_PRESET_ID,
    DEFAULT_TTL_SECONDS,
    MAX_BATCH_QUERIES,
    MAX_PREFIX_BLOCKS,
    MAX_PREFIX_CHARS,
    MAX_QUERY_CHARS,
    MAX_RESPONSE_CHARS,
    MAX_TENANT_CHARS,
    MAX_THRESHOLD,
    MAX_TTL_SECONDS,
    MIN_THRESHOLD,
)


class HardSlotSignature(BaseModel):
    tenant_id: str
    kb_version: int
    entity_sig: list[str]
    temporal_sig: list[str]
    action_sig: str


class WaterfallStage(BaseModel):
    stage: str
    label: str
    duration_ms: float
    source: Literal["measured", "modeled"]
    status: Literal["hit", "miss", "blocked", "skipped", "active"]
    note: str


class LayerSummary(BaseModel):
    layer: Literal["L1_EXACT", "L2_SEMANTIC", "L3_EMBEDDING", "L4_PREFIX"]
    label: str
    status: Literal["hit", "miss", "blocked", "bypassed", "active"]
    detail: str


class CacheCandidateSummary(BaseModel):
    id: str
    tenant_id: str
    kb_version: int
    query_raw: str
    response_text: str
    cosine_similarity: float
    entity_sig: list[str]
    temporal_sig: list[str]
    action_sig: str
    is_expired: bool
    mismatch_reasons: list[str]


class ModeOutcome(BaseModel):
    mode: Literal["naive", "guarded"]
    verdict: Literal[
        "EXACT_HIT",
        "SEMANTIC_HIT",
        "POISON_HIT",
        "BLOCKED_MISS",
        "MISS",
        "NO_CACHE",
    ]
    hit: bool
    is_poisoned: bool
    threshold: float
    matched_entry: CacheCandidateSummary | None
    response_text: str
    mismatch_reasons: list[str]
    layers: list[LayerSummary]
    waterfall: list[WaterfallStage]
    total_latency_ms: float
    measured_latency_ms: float
    modeled_latency_ms: float
    cost_usd_per_query: float
    cost_usd_per_100k: float
    embedding_cache_hit: bool
    prefix_cache_active: bool


class LookupRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    tenant_id: str = Field(default="tenant_acme", min_length=2, max_length=MAX_TENANT_CHARS)
    naive_threshold: float = Field(
        default=DEFAULT_NAIVE_THRESHOLD,
        ge=MIN_THRESHOLD,
        le=MAX_THRESHOLD,
    )
    guarded_threshold: float = Field(
        default=DEFAULT_GUARDED_THRESHOLD,
        ge=MIN_THRESHOLD,
        le=MAX_THRESHOLD,
    )
    preset_id: str = Field(default=DEFAULT_PRESET_ID)
    prefix_aligned: bool = True


class LookupResponse(BaseModel):
    workspace_id: str
    active_kb_version: int
    query_raw: str
    query_norm: str
    query_hash: str
    embedding_hash: str
    no_cache: bool
    no_cache_reason: str | None
    request_signature: HardSlotSignature
    preset_id: str
    preset_label: str
    naive: ModeOutcome
    guarded: ModeOutcome
    top_candidates: list[CacheCandidateSummary]
    uncached_baseline_usd_100k: float
    uncached_baseline_ms: float


class CreateEntryRequest(BaseModel):
    tenant_id: str = Field(default="tenant_acme", min_length=2, max_length=MAX_TENANT_CHARS)
    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    response: str = Field(..., min_length=1, max_length=MAX_RESPONSE_CHARS)
    ttl_seconds: int = Field(default=DEFAULT_TTL_SECONDS, ge=1, le=MAX_TTL_SECONDS)


class CacheEntryItem(BaseModel):
    id: str
    tenant_id: str
    kb_version: int
    query_raw: str
    query_norm: str
    query_hash: str
    entity_sig: list[str]
    temporal_sig: list[str]
    action_sig: str
    response_text: str
    model_id: str
    is_seeded: bool
    hit_count: int
    ttl_expires_at: str
    is_expired: bool
    created_at: str


class CustomSweepQuery(BaseModel):
    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    tenant_id: str = Field(default="tenant_acme", min_length=2, max_length=MAX_TENANT_CHARS)
    category: Literal[
        "exact",
        "paraphrase",
        "trap_year",
        "trap_entity",
        "trap_tenant",
        "trap_action",
        "no_cache",
        "miss",
    ] = "paraphrase"
    expected_entry_id: str | None = None


class SweepRequest(BaseModel):
    preset_id: str = Field(default=DEFAULT_PRESET_ID)
    prefix_aligned: bool = True
    save_run: bool = True
    custom_queries: list[CustomSweepQuery] = Field(default_factory=list, max_length=MAX_BATCH_QUERIES)


class ThresholdMetrics(BaseModel):
    threshold: float
    exact_hits: int
    semantic_true_hits: int
    poison_hits: int
    blocked_by_guard: int
    misses: int
    no_cache_count: int
    true_hit_rate_pct: float
    poison_rate_pct: float
    net_spend_usd_100k: float
    savings_usd_100k: float
    p50_ms: float
    p95_ms: float


class CollisionCase(BaseModel):
    query: str
    tenant_id: str
    category: str
    matched_query: str
    matched_tenant_id: str
    cosine_similarity: float
    mismatch_reasons: list[str]
    naive_verdict_at_90: str
    guarded_verdict_at_92: str


class SweepResponse(BaseModel):
    run_id: str | None
    saved: bool
    workspace_id: str
    kb_version: int
    preset_id: str
    preset_label: str
    total_queries: int
    eligible_queries: int
    trap_queries: int
    no_cache_queries: int
    uncached_baseline_usd_100k: float
    recommended_threshold: float
    recommended_floor_note: str
    naive_points: list[ThresholdMetrics]
    guarded_points: list[ThresholdMetrics]
    collisions: list[CollisionCase]


class SavedRunItem(BaseModel):
    run_id: str
    mode: str
    threshold: float
    total_queries: int
    exact_hits: int
    semantic_true_hits: int
    poison_hits: int
    misses: int
    savings_usd_100k: float
    p50_ms: float
    p95_ms: float
    created_at: str


class PromptBlock(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    role: Literal["system", "tool", "context", "user"] = "system"
    label: str = Field(..., min_length=1, max_length=120)
    text: str = Field(..., min_length=1, max_length=MAX_PREFIX_CHARS)
    volatility: Literal["static", "dynamic"] = "static"


class PrefixAuditRequest(BaseModel):
    blocks: list[PromptBlock] = Field(..., min_length=1, max_length=MAX_PREFIX_BLOCKS)
    preset_id: str = Field(default=DEFAULT_PRESET_ID)
    requests_per_month: int = Field(default=250_000, ge=100, le=50_000_000)


class AuditedBlock(BaseModel):
    id: str
    role: str
    label: str
    volatility: str
    tokens: int
    bytes: int
    cacheable_in_current: bool
    cacheable_in_optimal: bool
    invalidated_by: str | None


class PrefixAuditResponse(BaseModel):
    preset_id: str
    preset_label: str
    provider: str
    min_prefix_tokens: int
    uncached_input_per_1m: float
    cached_input_per_1m: float
    requests_per_month: int
    total_tokens: int
    total_bytes: int
    current_prefix_tokens: int
    current_effective_cached_tokens: int
    current_prefix_pct: float
    current_meets_minimum: bool
    optimal_prefix_tokens: int
    optimal_effective_cached_tokens: int
    optimal_prefix_pct: float
    optimal_meets_minimum: bool
    current_cost_per_1k: float
    optimal_cost_per_1k: float
    savings_per_100k: float
    savings_per_month: float
    first_dynamic_label: str | None
    warnings: list[str]
    current_blocks: list[AuditedBlock]
    optimal_blocks: list[AuditedBlock]


class ScenarioItem(BaseModel):
    id: str
    title: str
    kind: Literal[
        "exact",
        "paraphrase",
        "trap_year",
        "trap_entity",
        "trap_tenant",
        "trap_action",
        "no_cache",
    ]
    tenant_id: str
    query: str
    description: str


class PresetSummary(BaseModel):
    id: str
    label: str
    provider: str
    uncached_input_per_1m: float
    cached_input_per_1m: float
    output_per_1m: float
    min_prefix_tokens: int
    ttft_uncached_ms: float
    ttft_prefix_cached_ms: float
    tpot_ms_per_token: float


class WorkspaceStateResponse(BaseModel):
    workspace_id: str
    kb_version: int
    storage_backend: str
    embedding_model_id: str
    entry_count: int
    active_entry_count: int
    expired_entry_count: int
    embedding_cache_count: int | None
    tenants: list[str]
    presets: list[PresetSummary]
    sweep_thresholds: list[float]


class PrefixPresetItem(BaseModel):
    id: str
    title: str
    description: str
    blocks: list[PromptBlock]
