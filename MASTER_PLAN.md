# `semcache`: Architecture, Engineering and Vercel Deployment Master Plan

> Four-Layer LLM Caching, Entity-Safe Semantic Cache Poisoning Defense, Prompt Prefix Cache Alignment, and End-to-End Latency (`TTFT` / `TPOT`) Budget Workbench built with Python 3.12, FastAPI, PostgreSQL (`pgvector`), and Next.js.
> Target Positioning: Senior AI Engineer, LLM Cost & Performance Architect, Applied AI Systems Developer.
> Ecosystem Synergy: Quantifies caching ROI and semantic cache false-positive failures in production RAG/chat systems with 0% overlap against production semantic proxies, prompt prefix wire proxies, KV-cache compressors, and spend meters.

---

## 1. Executive Summary and Strategic Positioning

### 1.1 Real-World Engineering Problem
Teams adding caching to LLM and RAG applications to cut cost and latency hit four concrete production traps:
1. **Broken Prompt Prefix Caching:** Placing a dynamic timestamp, random request ID, or user question before a 4,000-token system prompt and policy block silently invalidates provider prefix caching, costing 4x-10x more per input call.
2. **Naive Semantic Cache Poisoning (False Positives):** *"Cancel order #ORD-101"* and *"Cancel order #ORD-202"*, or *"2024 enterprise refund policy"* and *"2026 enterprise refund policy"*, have cosine similarity 0.92+. Returning the cached answer for the wrong entity, tenant, action, or year is a silent production bug.
3. **Cross-Tenant and Stale-KB Cache Leaks:** Omitting `tenant_id` or `kb_version` from the cache key serves Company A's cached answer to Company B, or serves outdated policies after a knowledge base update.
4. **Blind Latency Tuning:** Without stage-by-stage timing (`rewrite -> embed -> exact -> pgvector -> guard -> rerank -> LLM TTFT -> decode TPOT`), teams optimize the wrong bottleneck.

### 1.2 Ecosystem Positioning Across Related Public Repositories (0% Overlap)

| Companion Project | Primary Responsibility | Clear Boundary vs `semcache` |
| --- | --- | --- |
| [vectorgate](https://github.com/alexandrmotologa/vectorgate) | High-throughput OpenAI/Anthropic/Gemini semantic caching reverse proxy (Python, ONNX Runtime, `usearch`, PII masking, reverse semantic invalidation) | Drop-in production proxy for live API forwarding; does not provide a 4-layer Naive vs Guarded poisoning lab, deterministic entity/year/action hard-slot guards, cosine threshold sweeps (0.80 to 0.99), or TTFT/TPOT latency waterfalls |
| [prefixguard](https://github.com/alexandrmotologa/prefixguard) | Wire-speed prompt cache optimizer and reverse proxy in Go + React 19 (volatile variable extraction, tool schema canonicalization, 1,024-token boundary padding, keep-alive warmer) | Production wire proxy focused on prefix mutation prevention for Anthropic/DeepSeek/OpenAI; does not perform semantic answer caching, poisoning defense testing, embedding cache reuse, or threshold precision/recall sweeps |
| [contextforge](https://github.com/alexandrmotologa/contextforge) | Long-context compression and KV-cache optimization proxy for local LLMs (AST parsing, extractive summarization) | Compresses input context windows for local inference; not a multi-tenant semantic cache poisoning lab or 4-layer cache hit workbench |
| [llmmeter](https://github.com/alexandrmotologa/llmmeter) | Go LLM reverse proxy for multi-tenant cost attribution, chargeback, and margin analysis | Billing and FinOps accounting proxy; does not execute cache lookup strategies, prefix block reordering audits, or threshold collision sweeps |
| [evalarena](https://github.com/alexandrmotologa/evalarena) | Blind pairwise LLM preference tournament and Bradley-Terry ELO benchmarking platform with Pareto efficiency analysis | Ranks model quality across families; does not analyze cache poisoning thresholds, KB version invalidation, or TTFT/TPOT cache waterfalls |
| [reranklab](https://github.com/alexandrmotologa/reranklab) | Contextual retrieval, hybrid RRF fusion, and two-stage reranking benchmark workbench (`Recall@K`, `MRR`, `NDCG@K`) | Measures document retrieval quality before generation; does not cache final LLM responses or defend semantic caches against entity/temporal collisions |
| [tenantrag](https://github.com/alexandrmotologa/tenantrag) | Multi-tenant RAG gateway with PostgreSQL RLS and pre-filter vs post-filter leak verification | Isolates retrieval chunks inside Postgres; does not audit LLM response caching layers or prompt prefix byte alignment |
| [temporag](https://github.com/alexandrmotologa/temporag) | Bi-temporal versioned RAG on PostgreSQL `daterange` (GiST) and `pgvector` with as-of time-travel queries | Versions source documents by validity windows; does not model semantic cache key poisoning across years or run cosine threshold sweeps |
| `semcache` (this project) | **4-Layer LLM Cache & Latency Budget Lab** contrasting Naive Semantic Cache vs Entity/Year/Action/Tenant/KB-Version Guarded Cache, auditing Prompt Prefix block alignment, sweeping cosine thresholds (0.80 to 0.99) for True Hit Rate vs Poison Rate, and decomposing TTFT/TPOT waterfalls | Dedicated evaluation, safety verification, and cost/latency modeling workbench for LLM caching architectures |

### 1.3 Portfolio and GitHub Positioning
- **GitHub Metadata Coupling (14 Topics across 4 Dimensions):**
  - *Primary Domain*: `semantic-cache`, `llm-performance`, `prompt-caching`, `applied-ai`
  - *Protocols / Formats*: `pgvector`, `postgresql`, `sha256`, `json-schema`
  - *Engineering Patterns*: `cache-invalidation`, `latency-budget`, `cost-optimization`, `precision-recall`
  - *Stack / Category*: `fastapi`, `nextjs`
- **90-Second Demo Hook:** Run a realistic traffic replay containing near-identical adversarial pairs (*"What was the 2024 enterprise refund window?"* vs *"What is the 2026 enterprise refund window?"*, *"Cancel order #ORD-101"* vs *"Cancel order #ORD-202"*, Tenant A vs Tenant B, `"Enable MFA"` vs `"Disable MFA"`). Watch **Naive Semantic Cache (threshold = 0.90)** report a high hit rate while silently serving wrong answers (`POISON HIT`), then flip on **Entity + Temporal + Action + Tenant + KB-Version Guard (threshold = 0.95)** to drop false positives to `0.0%` while preserving real savings, bump `kb_version` to confirm instant zero-downtime invalidation, and inspect the **Prefix Cache Alignment Diff** + **Stage Latency Waterfall (TTFT vs TPOT)**.

---

## 2. System Architecture

```text
+-----------------------------------------------------------------------+
|     Next.js Telemetry & Latency Lab Console (src/app/)                |
|   Live Comparator + 4-Layer Waterfall + Sweep Curve + Prefix Auditor  |
+-----------------------------------------------------------------------+
                                   |
                         REST JSON (/api/*)
                                   v
+-----------------------------------------------------------------------+
|       Python 3.12 FastAPI 4-Layer Caching Engine (semcache/)          |
|                                                                       |
|  +-----------------------------------------------------------------+  |
|  |                 Sequential 4-Layer Lookup Gate                  |  |
|  |  L1: Exact Query Cache    (SHA256(tenant+kb_ver+norm_query))    |  |
|  |  L3: Embedding Cache      (SHA256(model_ver+norm_query) -> vec) |  |
|  |  L2: Entity-Safe Semantic (pgvector + entity/year/action match) |  |
|  |  L4: Prefix/Prompt Cache  (static prefix tokens vs threshold)   |  |
|  +-----------------------------------------------------------------+  |
|                     |                              |                  |
|                     v                              v                  |
|  +-------------------------------+  +------------------------------+  |
|  | Adversarial Collision Sweeper |  | Latency & Cost Model Engine  |  |
|  | - Sweeps cosine 0.80 -> 0.99  |  | - Tracks rewrite, embed, DB, |  |
|  | - Counts True Hits, Poison    |  |   guard, rerank, TTFT & TPOT |  |
|  |   Hits, and Missed Savings    |  | - Computes $/100K queries    |  |
|  +-------------------------------+  +------------------------------+  |
+-----------------------------------------------------------------------+
                                   |
                                   v
+-----------------------------------------------------------------------+
|   Supabase Postgres (semcache_* w/ pgvector HNSW & TTL invalidation)  |
|   + SQLite WAL local fallback when offline                            |
+-----------------------------------------------------------------------+
```

---

## 3. Mathematical, Algorithmic and Cache Safety Specifications

### 3.1 Cache Key Isolation and Entity-Guard Signature
Every cached answer record extracts deterministic **hard-slot signatures** that must match identically on semantic lookup when Guard Mode is enabled:
- `tenant_id` (strict workspace/company isolation)
- `kb_version` (integer incremented on knowledge base update for instant invalidation)
- `numeric_entities` (extracted order IDs `#ORD-101`, invoice numbers `INV-88`, ticket IDs, SKUs, dollar amounts, percentages)
- `temporal_tokens` (explicit years `2020..2035`, quarters `Q1..Q4`, ISO dates `YYYY-MM-DD`, month-year expressions)
- `action_sig` (canonical action/polarity buckets such as `cancel` vs `renew`, `refund` vs `status`, `enable` vs `disable`, `allow` vs `deny`, `upgrade` vs `downgrade`, plus negation polarity)

In **Naive Mode**, semantic lookup checks only `cosine_sim(q_vec, entry_vec) >= threshold` (exposing cross-entity, cross-year, cross-action, stale-KB, and cross-tenant poisoning hits).
In **Guarded Mode**, a semantic hit requires:
`not ttl_expired AND tenant_id == req.tenant_id AND kb_version == req.kb_version AND entities_equal AND temporal_equal AND action_equal AND cosine_sim >= threshold`.

### 3.2 Prompt Prefix Cache Byte-Alignment Auditor
Given a structured prompt assembly (`blocks: [{id, role, label, text, volatility: "static" | "dynamic"}]`):
- Computes **actual cacheable prefix token count** before the first dynamic block vs **optimal reordered layout** (all static instructions, tools, and reference docs moved ahead of volatile timestamps, user IDs, and user messages, preserving relative order inside each group).
- Applies provider minimum cacheable prefix thresholds (for example, `1,024` tokens for Anthropic and OpenAI presets, `64` tokens for DeepSeek). If a prefix falls below the provider minimum, effective cached read tokens drop to `0`.
- Outputs exact input cost delta per 1K queries, per 100K queries, and per month at configurable pricing presets (for example, `$3.00/1M` uncached input vs `$0.30/1M` cached prefix read).

### 3.3 Cosine Threshold Sweep (`Precision` vs `Hit Rate`)
Replays a labeled workload (exact hits, legitimate paraphrases, adversarial entity/year/action/tenant trap pairs, and sensitive `no_cache` probes) across `threshold in [0.80, 0.84, 0.88, 0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98, 0.99]`:
- **True Hit Rate:** percentage of cache-eligible legitimate queries served accurately from L1 or L2 cache.
- **False Positive / Poison Rate:** percentage of adversarial trap queries incorrectly served a wrong cached entry.
- **Blocked by Guard:** count of semantically similar candidates caught and rejected by hard-slot signature checks.
- **Net Projected Spend per 100K Queries:** combining L1/L2/L3/L4 savings against an uncached baseline under the selected provider pricing preset.

### 3.4 Storage Schema (`semcache_*`)
- `semcache_workspaces` (`id`, `created_at`, `last_seen_at`)
- `semcache_workspace_state` (`workspace_id`, `kb_version`, `updated_at`)
- `semcache_entries` (`id`, `workspace_id`, `tenant_id`, `kb_version`, `query_raw`, `query_norm`, `query_hash`, `entity_sig jsonb`, `temporal_sig jsonb`, `action_sig`, `response_text`, `model_id`, `embedding extensions.vector(384)`, `is_seeded`, `hit_count`, `ttl_expires_at`, `created_at`)
- `semcache_embeddings` (`workspace_id`, `model_id`, `text_hash`, `embedding extensions.vector(384)`, `hit_count`, `created_at`, `PRIMARY KEY (workspace_id, model_id, text_hash)`)
- `semcache_replay_runs` (`run_id`, `workspace_id`, `mode`, `threshold`, `total_queries`, `exact_hits`, `semantic_true_hits`, `poison_hits`, `misses`, `savings_usd_100k`, `p50_ms`, `p95_ms`, `details jsonb`, `created_at`)
- `semcache_rate_limits` (`bucket_key`, `request_count`, `window_reset_at`, `updated_at`)
- Row-Level Security enabled on every table with `SECURITY INVOKER` RPC functions binding `app.workspace_id`.

### 3.5 Edge Cases and Security Guardrails
1. **TTL Expiry and Instant `kb_version` Bump:** Expired entries (`ttl_expires_at < NOW()`) or old `kb_version` rows are never returned in Guarded Mode. Clicking **Publish KB v(N+1)** increments `kb_version` and proves zero-downtime invalidation without dropping rows.
2. **Input Bounds and Deterministic Parity:** Query text capped at `500` chars; response text capped at `2,000` chars; custom replay batch capped at `100` queries; prompt blocks capped at `20` blocks and `30,000` total chars; per-workspace custom entry cap enforced (`150` entries). Works 100% deterministically with zero external paid LLM dependency.
3. **Never Cache Sensitive Mutations or PII:** Queries matching transactional write patterns (e.g., wire transfer, charge card, reset password, rotate API key, delete account) or unredacted PII patterns (email, phone, credit card digit groups, SSN, API key prefixes) are marked `no_cache` automatically and bypassed by both read and write cache paths.
4. **Honest Telemetry Labeling:** Every stage in the latency waterfall explicitly marks whether the timing is `measured` (real server execution time for exact hash lookup, embedding computation/cache lookup, vector scan, and guard evaluation) or `modeled` (parameterized provider latency preset for rewrite, rerank, TTFT, and decode TPOT).
5. **Zero Unescaped Cross-Workspace Data Exposure:** All reads, writes, KB bumps, and resets are scoped strictly to validated workspace IDs (`^[a-zA-Z0-9_-]{8,64}$`). Rate limiting uses hashed client IP buckets.
6. **CSV Formula Neutralization:** Exported CSV rows prefix cells starting with `=`, `+`, `-`, `@`, tab, or CR with a single quote to prevent spreadsheet formula injection.

---

## 4. Core Workflows and UI Routes

1. **`/` (4-Layer Cache Lookup and Live Poisoning Comparator):**
   - Side-by-side live lookup: test any query or pick an adversarial trap scenario (`2024 vs 2026`, `#ORD-101 vs #ORD-202`, `Tenant A vs Tenant B`, `Enable vs Disable MFA`, `PII / Mutation no_cache`) comparing **Naive Semantic Cache** (flags `POISON HIT` in crimson with cosine score and mismatch reason) vs **Guarded 4-Layer Cache** (rejects mismatch safely and routes cleanly).
   - Stage-by-stage **Latency Waterfall Bar** (`Exact -> Embed -> Vector -> Guard -> Rerank -> TTFT -> TPOT`).
   - Controls for tenant, cosine threshold, TTL, **Publish KB v(N+1)**, add custom cache entry, and workspace reset.
2. **`/sweep` (Threshold Sweep and Cost/100K Projection):**
   - Interactive replay over seeded and custom labeled pairs plotting **True Hit Rate** vs **Poison Rate** across `0.80 -> 0.99`, plus `$/100K queries` cost projection, saved run history, collision table, and CSV/JSON export.
3. **`/prefix` (Prompt Prefix Cache Alignment Auditor):**
   - Reorder prompt blocks (`System Rules`, `Tool Schemas`, `RAG Policy Docs`, `Current Timestamp`, `User ID`, `User Message`), toggle static/dynamic volatility, edit content, switch provider presets, and watch cacheable prefix tokens jump above the provider minimum threshold with side-by-side diff and monthly spend delta.

---

## 5. UX, Visual Design Identity and Technical Stack

### 5.1 Distinct Visual Identity (Dark Precision Timing Telemetry)
- **Palette:** Midnight Ink (`#0D1117`), Panel Surface (`#161B22`), Elevated Control (`#1F2937`), Crisp Border (`#30363D`), Light Ink (`#E6EDF3`), Muted Steel (`#8B949E`), Cache Hit Mint (`#22C55E`), Prefix Sky (`#38BDF8`), Poison Alert Crimson (`#F85149`), Miss Amber (`#E3B341`).
- **Typography:** `Inter` for clean UI labels and descriptions, `Space Grotesk` for KPI readouts and headings, `JetBrains Mono` (`tabular-nums`) for cosine scores, byte/token counts, `ms` timings, and `$/100K` projections.
- **Anti-Slop Floor:** Zero gradient text, zero decorative badges, `white-space: nowrap; flex-shrink: 0` on all buttons/tabs/pills, WCAG 2.1 AA contrast, keyboard-accessible controls, zero horizontal overflow from `320px` to `1920px`.
- **Distinct Home (`/`) Layout:** Stacked horizontal latency waterfall paired with a Naive vs Guarded dual-result split.

### 5.2 Stack and Vercel Deployment
- **Frontend:** Next.js 15+ (App Router), React 19, TypeScript, Tailwind CSS v4 (`src/`).
- **Backend:** Python 3.12 FastAPI + Pydantic v2 + Supabase Postgres (`pgvector`) via PostgREST RPC + SQLite WAL fallback (`semcache/`, `api/index.py`).
- **Vercel Hybrid Routing:** `vercel.json` + `next.config.ts` dev rewrite.
- **Localization:** English-only clean engineering interface with clear human labels.

---

## 6. Directory Structure

```text
semcache/
├── api/
│   └── index.py                             # Vercel Python FastAPI ASGI entrypoint
├── semcache/
│   ├── __init__.py
│   ├── config.py                            # Threshold defaults, pricing/latency presets, bounds
│   ├── embeddings.py                        # Deterministic 384-dim semantic embeddings
│   ├── guards.py                            # Entity, temporal, action, PII, and tenant signature extractor
│   ├── models.py                            # Pydantic v2 request/response contracts
│   ├── cache_engine.py                      # 4-layer lookup (Exact, Semantic, Embed, Prefix)
│   ├── prefix_auditor.py                    # Longest common static prefix + optimal reorder calculator
│   ├── sweeper.py                           # Threshold sweep runner (True Hit vs Poison Rate)
│   ├── storage.py                           # Supabase Postgres (pgvector) + SQLite WAL fallback
│   ├── seed.py                              # Labeled paraphrase + adversarial collision workloads
│   └── server.py                            # FastAPI REST endpoints & middleware
├── src/
│   ├── app/                                 # /, /sweep, /prefix + globals.css + layout.tsx
│   ├── components/                          # WaterfallBar, PoisonCompareCard, SweepChart, PrefixReorderer, NavBar
│   └── lib/                                 # Typed API client, CSV/JSON export helpers
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CACHE_POISONING_AND_PREFIX_MATH.md
│   ├── supabase_schema.sql
│   └── images/
├── tests/                                   # pytest suite (guards, poisoning, sweep, prefix, API)
├── pyproject.toml
├── requirements.txt
├── package.json
├── next.config.ts
├── vercel.json
├── .env.example
├── LICENSE
├── README.md
└── MASTER_PLAN.md
```

---

## 7. Implementation and Verification Roadmap

1. **Phase 1: Ecosystem Audit, Docs and Public GitHub Repo**
   - Confirm 0% overlap against companion public repositories, create public GitHub repo (`About` + 14 topics across 4 dimensions), add `LICENSE`, `.env.example`, `docs/`, and initial `README.md`.
2. **Phase 2: Supabase `pgvector` Schema and SQLite Parity**
   - Author and apply `docs/supabase_schema.sql` (`semcache_*` tables, HNSW index, RLS, `SECURITY INVOKER` RPCs) plus SQLite WAL local parity.
3. **Phase 3: Python 4-Layer Cache Engine (`semcache/`, `api/`, `tests/`)**
   - Implement entity/temporal/action/PII guards, 4-layer lookup, prefix alignment auditor, threshold sweeper, KB-version invalidation, FastAPI endpoints, and full `pytest` + `ruff` suite.
4. **Phase 4: Next.js Telemetry Lab UI (`src/`)**
   - Build `/`, `/sweep`, `/prefix` with dual Naive vs Guarded comparison, latency waterfall, threshold sweep curve, interactive prefix block reorderer, and CSV/JSON exports.
5. **Phase 5: Automated QA, Vercel Live Deployment and Responsive/A11y Audit**
   - Verify `pytest`, `ruff`, `tsc --noEmit`, `eslint .`, `next build`, deploy to Vercel, test live endpoints and Postgres persistence, and run 6-viewport Playwright + accessibility checks.
6. **Phase 6 (Deferred to Final Stage): Branding, Screenshots and Demo GIF**
   - Logo, portfolio screenshots, and `docs/images/semcache_demo.gif` deferred until the final stage.
