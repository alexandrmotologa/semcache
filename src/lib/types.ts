export interface HardSlotSignature {
  tenant_id: string;
  kb_version: number;
  entity_sig: string[];
  temporal_sig: string[];
  action_sig: string;
}

export interface WaterfallStage {
  stage: string;
  label: string;
  duration_ms: number;
  source: "measured" | "modeled";
  status: "hit" | "miss" | "blocked" | "skipped" | "active";
  note: string;
}

export interface LayerSummary {
  layer: "L1_EXACT" | "L2_SEMANTIC" | "L3_EMBEDDING" | "L4_PREFIX";
  label: string;
  status: "hit" | "miss" | "blocked" | "bypassed" | "active";
  detail: string;
}

export interface CacheCandidateSummary {
  id: string;
  tenant_id: string;
  kb_version: number;
  query_raw: string;
  response_text: string;
  cosine_similarity: number;
  entity_sig: string[];
  temporal_sig: string[];
  action_sig: string;
  is_expired: boolean;
  mismatch_reasons: string[];
}

export interface ModeOutcome {
  mode: "naive" | "guarded";
  verdict:
    | "EXACT_HIT"
    | "SEMANTIC_HIT"
    | "POISON_HIT"
    | "BLOCKED_MISS"
    | "MISS"
    | "NO_CACHE";
  hit: boolean;
  is_poisoned: boolean;
  threshold: number;
  matched_entry: CacheCandidateSummary | null;
  response_text: string;
  mismatch_reasons: string[];
  layers: LayerSummary[];
  waterfall: WaterfallStage[];
  total_latency_ms: number;
  measured_latency_ms: number;
  modeled_latency_ms: number;
  cost_usd_per_query: number;
  cost_usd_per_100k: number;
  embedding_cache_hit: boolean;
  prefix_cache_active: boolean;
}

export interface LookupResponse {
  workspace_id: string;
  active_kb_version: number;
  query_raw: string;
  query_norm: string;
  query_hash: string;
  embedding_hash: string;
  no_cache: boolean;
  no_cache_reason: string | null;
  request_signature: HardSlotSignature;
  preset_id: string;
  preset_label: string;
  naive: ModeOutcome;
  guarded: ModeOutcome;
  top_candidates: CacheCandidateSummary[];
  uncached_baseline_usd_100k: number;
  uncached_baseline_ms: number;
}

export interface CacheEntryItem {
  id: string;
  tenant_id: string;
  kb_version: number;
  query_raw: string;
  query_norm: string;
  query_hash: string;
  entity_sig: string[];
  temporal_sig: string[];
  action_sig: string;
  response_text: string;
  model_id: string;
  is_seeded: boolean;
  hit_count: number;
  ttl_expires_at: string;
  is_expired: boolean;
  created_at: string;
}

export interface ScenarioItem {
  id: string;
  title: string;
  kind:
    | "exact"
    | "paraphrase"
    | "trap_year"
    | "trap_entity"
    | "trap_tenant"
    | "trap_action"
    | "no_cache";
  tenant_id: string;
  query: string;
  description: string;
}

export interface PresetSummary {
  id: string;
  label: string;
  provider: string;
  uncached_input_per_1m: number;
  cached_input_per_1m: number;
  output_per_1m: number;
  min_prefix_tokens: number;
  ttft_uncached_ms: number;
  ttft_prefix_cached_ms: number;
  tpot_ms_per_token: number;
}

export interface WorkspaceStateResponse {
  workspace_id: string;
  kb_version: number;
  storage_backend: string;
  embedding_model_id: string;
  entry_count: number;
  active_entry_count: number;
  expired_entry_count: number;
  embedding_cache_count: number | null;
  tenants: string[];
  presets: PresetSummary[];
  sweep_thresholds: number[];
}

export interface ThresholdMetrics {
  threshold: number;
  exact_hits: number;
  semantic_true_hits: number;
  poison_hits: number;
  blocked_by_guard: number;
  misses: number;
  no_cache_count: number;
  true_hit_rate_pct: number;
  poison_rate_pct: number;
  net_spend_usd_100k: number;
  savings_usd_100k: number;
  p50_ms: number;
  p95_ms: number;
}

export interface CollisionCase {
  query: string;
  tenant_id: string;
  category: string;
  matched_query: string;
  matched_tenant_id: string;
  cosine_similarity: number;
  mismatch_reasons: string[];
  naive_verdict_at_90: string;
  guarded_verdict_at_92: string;
}

export interface SweepResponse {
  run_id: string | null;
  saved: boolean;
  workspace_id: string;
  kb_version: number;
  preset_id: string;
  preset_label: string;
  total_queries: number;
  eligible_queries: number;
  trap_queries: number;
  no_cache_queries: number;
  uncached_baseline_usd_100k: number;
  recommended_threshold: number;
  recommended_floor_note: string;
  naive_points: ThresholdMetrics[];
  guarded_points: ThresholdMetrics[];
  collisions: CollisionCase[];
}

export interface SavedRunItem {
  run_id: string;
  mode: string;
  threshold: number;
  total_queries: number;
  exact_hits: number;
  semantic_true_hits: number;
  poison_hits: number;
  misses: number;
  savings_usd_100k: number;
  p50_ms: number;
  p95_ms: number;
  created_at: string;
}

export interface CustomSweepQuery {
  query: string;
  tenant_id: string;
  category:
    | "exact"
    | "paraphrase"
    | "trap_year"
    | "trap_entity"
    | "trap_tenant"
    | "trap_action"
    | "no_cache"
    | "miss";
}

export interface PromptBlock {
  id: string;
  role: "system" | "tool" | "context" | "user";
  label: string;
  text: string;
  volatility: "static" | "dynamic";
}

export interface PrefixPresetItem {
  id: string;
  title: string;
  description: string;
  blocks: PromptBlock[];
}

export interface AuditedBlock {
  id: string;
  role: string;
  label: string;
  volatility: string;
  tokens: number;
  bytes: number;
  cacheable_in_current: boolean;
  cacheable_in_optimal: boolean;
  invalidated_by: string | null;
}

export interface PrefixAuditResponse {
  preset_id: string;
  preset_label: string;
  provider: string;
  min_prefix_tokens: number;
  uncached_input_per_1m: number;
  cached_input_per_1m: number;
  requests_per_month: number;
  total_tokens: number;
  total_bytes: number;
  current_prefix_tokens: number;
  current_effective_cached_tokens: number;
  current_prefix_pct: number;
  current_meets_minimum: boolean;
  optimal_prefix_tokens: number;
  optimal_effective_cached_tokens: number;
  optimal_prefix_pct: number;
  optimal_meets_minimum: boolean;
  current_cost_per_1k: number;
  optimal_cost_per_1k: number;
  savings_per_100k: number;
  savings_per_month: number;
  first_dynamic_label: string | null;
  warnings: string[];
  current_blocks: AuditedBlock[];
  optimal_blocks: AuditedBlock[];
}
