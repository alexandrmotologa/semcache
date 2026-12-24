<p align="center">
  <img src="docs/images/logo.png?raw=true" alt="semcache Logo" width="130" style="border-radius: 24px;" />
</p>

<h1 align="center">semcache</h1>

<p align="center">
  <strong>Four-layer LLM caching lab, entity-safe semantic poisoning defense, prompt prefix alignment auditor, and TTFT/TPOT latency budget workbench.</strong>
</p>

<p align="center">
  <a href="https://semcache-five.vercel.app"><img src="https://img.shields.io/badge/live_demo-vercel-22C55E" alt="Live Demo on Vercel" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT" /></a>
  <img src="https://img.shields.io/badge/python-3.12-3776AB" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/fastapi-0.115+-009688" alt="FastAPI" />
  <img src="https://img.shields.io/badge/nextjs-15-000000" alt="Next.js 15" />
  <img src="https://img.shields.io/badge/pgvector-HNSW-336791" alt="pgvector HNSW" />
</p>

<p align="center">
  <img src="docs/images/semcache_demo.gif" alt="semcache interactive walkthrough" width="900" />
</p>

`semcache` evaluates four caching layers used in production LLM and RAG systems (`L1 Exact`, `L2 Entity-Safe Semantic`, `L3 Embedding Cache`, and `L4 Prefix/Prompt Cache`). It runs live side-by-side comparisons between a **Naive Semantic Cache** and a **Guarded 4-Layer Cache** to surface false-positive poison hits across order IDs, years, tenants, KB versions, numeric quantities, and negated actions.

**Live demo:** https://semcache-five.vercel.app

## Why teams hit silent cache bugs

1. **Broken prompt prefix caching:** Putting a timestamp, request ID, or user question ahead of a large static system prompt invalidates provider prefix cache reads.
2. **Semantic cache poisoning:** Queries like *"What was the 2024 enterprise refund window?"* and *"What is the 2026 enterprise refund window?"*, or *"Cancel order #ORD-101"* and *"Cancel order #ORD-202"*, share high cosine similarity (`0.92+`). Returning a cached answer for the wrong entity or year is a silent production error.
3. **Cross-tenant and stale KB leaks:** Missing `tenant_id` or `kb_version` keys serve another tenant's data or outdated policies after knowledge base updates.
4. **Opaque latency budgets:** Without separating `rewrite`, `embed`, `exact`, `vector`, `guard`, `rerank`, `TTFT`, and decode `TPOT`, optimization effort targets the wrong stage.

## Screenshots

### Live Naive vs Guarded Comparator
Side-by-side poisoning defense showing `POISON HIT` (`Entity ID mismatch`) in Naive mode against `BLOCKED BY GUARD` in Guarded mode, plus extracted hard-slot signatures and stage latency breakdown.

<p align="center">
  <img src="docs/images/semcache_comparator_desktop.png" alt="semcache live comparator desktop" width="900" />
</p>

### Cosine Threshold Sweep (`0.80` to `0.99`)
True Hit Rate vs Poison Rate curve across labeled paraphrases and adversarial year, order, tenant, and action traps, with projected `$/100K` spend and a `0.88` semantic safety floor.

<p align="center">
  <img src="docs/images/semcache_sweep_desktop.png" alt="semcache cosine threshold sweep" width="900" />
</p>

### Prompt Prefix Cache Auditor
Reorders static system instructions, tool schemas, and reference docs ahead of dynamic runtime blocks while showing provider minimum prefix cutoffs and monthly input savings.

<p align="center">
  <img src="docs/images/semcache_prefix_desktop.png" alt="semcache prompt prefix auditor" width="900" />
</p>

### Mobile Responsive Layout (`375px`)
Zero horizontal overflow and single-line controls across narrow mobile viewports.

<p align="center">
  <img src="docs/images/semcache_comparator_mobile.png" alt="semcache mobile comparator" width="320" />
</p>

## Ecosystem positioning

`semcache` is a dedicated evaluation and safety workbench with zero functional overlap against neighboring public tools:

| Repository | Primary role | Boundary vs `semcache` |
| --- | --- | --- |
| [vectorgate](https://github.com/alexandrmotologa/vectorgate) | Production semantic caching reverse proxy for OpenAI, Anthropic, and Gemini (`ONNX`, `usearch`) | Proxies live traffic; does not provide a Naive vs Guarded poisoning lab, hard-slot entity guards, cosine sweeps, or TTFT/TPOT waterfalls |
| [prefixguard](https://github.com/alexandrmotologa/prefixguard) | Go wire-speed prompt cache optimizer and reverse proxy | Prevents live prefix invalidation on upstream APIs; does not evaluate semantic answer caches or poisoning defense thresholds |
| [contextforge](https://github.com/alexandrmotologa/contextforge) | Long-context compression and KV-cache proxy for local LLMs | Compresses prompt windows for local inference; not a multi-tenant response cache safety lab |
| [llmmeter](https://github.com/alexandrmotologa/llmmeter) | Go LLM reverse proxy for multi-tenant cost attribution and chargeback | Tracks billing and margins; does not run threshold sweeps or cache lookup strategies |
| [evalarena](https://github.com/alexandrmotologa/evalarena) | Blind pairwise LLM preference tournament and Pareto benchmark | Evaluates model quality across families; does not test cache invalidation or poisoning |
| [reranklab](https://github.com/alexandrmotologa/reranklab) | Contextual retrieval, hybrid RRF, and two-stage reranking bench | Evaluates retrieval metrics (`Recall@K`, `MRR`, `NDCG@K`); does not cache generated answers |
| [tenantrag](https://github.com/alexandrmotologa/tenantrag) | Multi-tenant RAG gateway with Postgres RLS leak verification | Enforces retrieval isolation; does not compare semantic answer cache layers |
| [temporag](https://github.com/alexandrmotologa/temporag) | Bi-temporal versioned RAG with `daterange` GiST and `pgvector` | Versions source documents; does not guard semantic response caches across years |

## Core features

- **Live Naive vs Guarded comparator (`/`):** Submit any query or trigger seeded adversarial trap pairs (`2024 vs 2026`, `#ORD-101 vs #ORD-202`, `Tenant A vs Tenant B`, `Enable vs Disable MFA`, `PII / Mutation no_cache`). Displays exact mismatch reasons, hard-slot signatures, `L3` embedding cache counts, tenant/status filters, and quick TTL presets (`10s`, `1h`, `24h`).
- **Four-layer lookup waterfall:** Tracks `L1 Exact` (SHA-256), `L3 Embedding Cache` (SHA-256 to 384-dim vector), `L2 Entity-Safe Semantic` (`pgvector` HNSW cosine search plus hard-slot equality), and `L4 Prefix/Prompt Cache`, separating server-measured lookup timings from modeled provider `TTFT`/`TPOT` presets.
- **Instant KB invalidation:** Bump `kb_version` (`v1 -> v2 -> ...`) to verify zero-downtime invalidation without deleting historical rows.
- **Cosine threshold sweep (`/sweep`):** Replays labeled paraphrases, adversarial trap pairs, and `no_cache` probes across thresholds `0.80` to `0.99`, plotting True Hit Rate vs Poison Rate, projected spend per 100K queries, queued custom probes, collision details (including exact cross-tenant cosine ties), and CSV/JSON export with formula neutralization.
- **Prompt prefix alignment auditor (`/prefix`):** Reorder static and dynamic prompt blocks respecting role order (`system`, `tool`, `context`, `user`), inspect provider minimum prefix cutoffs (`1,024` tokens Anthropic/OpenAI, `64` tokens DeepSeek), copy optimal prompt JSON, and view monthly input cost deltas.
- **Hardened security defaults:** Shared pre-cache `no_cache` gate for PII/mutating prompts, per-IP hashed rate limiting on both lookup and mutation routes, strict `X-Workspace-Id` validation (`HTTP 400` on malformed explicit header), and deterministic zero-key operation (`semcache-det-384-v1`).
- **Dual persistence:** Runs against Supabase Postgres with `pgvector` HNSW and strict workspace-scoped RLS (`docs/supabase_schema.sql`), or falls back automatically to local SQLite WAL.

## Quickstart (local)

### 1. Backend (Python 3.12 + FastAPI)

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
uvicorn semcache.server:app --reload --port 8000
```

### 2. Frontend (Next.js 15 + React 19)

```bash
npm install
npm run dev
```

Open `http://localhost:3000`. Next.js rewrites `/api/*` requests to `http://127.0.0.1:8000/api/*` in local development.

## Environment variables

Copy `.env.example` to `.env.local` if you want to connect Supabase Postgres or adjust CORS/rate-limit settings. Leave `SUPABASE_URL` and `SUPABASE_ANON_KEY` empty to run locally with SQLite WAL at `.semcache/semcache.db`. Set a stable random `SEMCACHE_IP_SALT` in production serverless deployments so rate-limit buckets persist across cold starts.

## Testing and verification

```bash
pytest -q
ruff check .
npm run typecheck
npm run lint
npm run build
```

## Documentation

- [Architecture overview](docs/ARCHITECTURE.md)
- [Cache poisoning and prefix math](docs/CACHE_POISONING_AND_PREFIX_MATH.md)
- [Supabase pgvector schema](docs/supabase_schema.sql)
- [Master plan](MASTER_PLAN.md)

## License

MIT. See [LICENSE](LICENSE).
