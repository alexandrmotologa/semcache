# Architecture

`semcache` separates its UI telemetry bench (Next.js App Router) from its four-layer cache engine (Python 3.12 FastAPI) and supports dual persistence through PostgreSQL (`pgvector`) or SQLite WAL.

## Component Boundaries

1. **Next.js Telemetry Console (`src/`)**
   - `/` runs live side-by-side Naive vs Guarded lookups, displays the stage-by-stage latency waterfall (`TTFT` / `TPOT`), lets users add cache entries, bump `kb_version`, and reset workspace state.
   - `/sweep` executes cosine threshold sweeps from `0.80` to `0.99` across labeled paraphrase and adversarial workloads, visualizes True Hit Rate vs Poison Rate, projects spend per 100K queries, and exports CSV/JSON reports.
   - `/prefix` audits prompt block layouts, separates static from dynamic blocks, computes optimal prefix reordering against provider minimum token thresholds, and reports monthly input spend deltas.

2. **FastAPI Caching Engine (`semcache/`)**
   - `config.py`: bounded limits, threshold grid, pricing and latency modeling presets.
   - `embeddings.py`: deterministic 384-dimensional L2-normalized vectors (`semcache-det-384-v1`) using weighted lexical tokens, semantic concept buckets, and character n-gram hashing so near-duplicate entities and years naturally land in high cosine similarity bands (`0.91` to `0.98`).
   - `guards.py`: extracts `numeric_entities`, `temporal_tokens`, `action_sig`, and `no_cache` safety flags (unredacted PII or transactional mutations).
   - `cache_engine.py`: orchestrates the four-layer lookup gate (`L1 Exact`, `L3 Embedding Cache`, `L2 Entity-Safe Semantic`, `L4 Prefix Estimate`) and produces paired Naive vs Guarded outcomes with explicit `measured` vs `modeled` latency provenance.
   - `prefix_auditor.py`: measures cacheable prefix tokens before the first dynamic block, computes stable reordered layouts, checks provider minimum token cutoffs, and calculates input cost deltas.
   - `sweeper.py`: evaluates every threshold in `[0.80, 0.84, 0.88, 0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98, 0.99]` for both Naive and Guarded strategies and selects the optimal operating point.
   - `storage.py`: implements `StorageBackend` with `SupabaseStorage` (PostgREST `SECURITY INVOKER` RPCs using `anon` key and workspace scoping) and `SQLiteStorage` (WAL mode, thread-safe local fallback).
   - `server.py`: validates inputs with Pydantic v2, applies CORS and security headers, enforces per-IP hashed rate limiting on state-changing routes, and mounts `/api/*`.

3. **Vercel Entrypoint (`api/index.py`)**
   - Wraps the FastAPI ASGI app with a rewrite path restoration middleware so `/api/:path*` routes resolve cleanly in serverless deployments.

## Lookup Sequence

1. Normalize the query and inspect `detect_sensitive_no_cache`. If triggered, bypass both reads and writes and return `no_cache`.
2. Check **L1 Exact Query Cache** using `SHA-256(tenant_id + ":" + kb_version + ":" + query_norm)` while enforcing `ttl_expires_at > now`.
3. Check **L3 Embedding Cache** using `SHA-256(model_id + ":" + query_norm)`. On a miss, compute the 384-dim vector and persist it.
4. Run **L2 Semantic Lookup** (`pgvector` HNSW cosine distance on Postgres or exact cosine scan on SQLite):
   - **Naive mode** picks the top cosine match above threshold regardless of tenant, `kb_version`, entity ID, year, or action verb, exposing false-positive poison hits.
   - **Guarded mode** requires `tenant_id`, `kb_version`, `entity_sig`, `temporal_sig`, `action_sig`, TTL validity, and `cosine_sim >= threshold`.
5. Compute **L4 Prefix Cache** overlap for the selected prompt preset and build the stage-by-stage latency waterfall and modeled per-query cost breakdown.
