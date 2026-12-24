"""FastAPI REST server for semcache."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from semcache.cache_engine import run_live_lookup
from semcache.config import (
    DEFAULT_TENANTS,
    EMBEDDING_MODEL_ID,
    MAX_WORKSPACE_ENTRIES,
    PRICING_PRESETS,
    RATE_LIMIT_LOOKUP_PER_MIN,
    RATE_LIMIT_MUTATIONS_PER_MIN,
    RATE_LIMIT_WINDOW_SECONDS,
    SWEEP_THRESHOLDS,
    TENANT_ID_PATTERN,
    WORKSPACE_ID_PATTERN,
    load_settings,
    validate_workspace_id,
)
from semcache.embeddings import embed_text
from semcache.guards import (
    compute_query_hash,
    detect_sensitive_no_cache,
    extract_signature,
    normalize_query,
)
from semcache.models import (
    CacheEntryItem,
    CreateEntryRequest,
    LookupRequest,
    LookupResponse,
    PrefixAuditRequest,
    PrefixAuditResponse,
    PrefixPresetItem,
    PresetSummary,
    SavedRunItem,
    ScenarioItem,
    SweepRequest,
    SweepResponse,
    WorkspaceStateResponse,
)
from semcache.prefix_auditor import audit_prefix_layout
from semcache.seed import SCENARIOS, get_prefix_presets
from semcache.storage import StorageBackend, StoredEntry, build_storage
from semcache.sweeper import run_threshold_sweep

settings = load_settings()
storage: StorageBackend = build_storage(settings)

app = FastAPI(
    title="semcache API",
    version="0.1.0",
    description="Four-layer LLM caching, entity-safe semantic poisoning defense, and latency budget workbench.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Workspace-Id"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def get_workspace_id(
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
) -> str:
    if x_workspace_id is not None and x_workspace_id.strip():
        candidate = x_workspace_id.strip()
        if not WORKSPACE_ID_PATTERN.match(candidate):
            raise HTTPException(
                status_code=400,
                detail="Invalid X-Workspace-Id header format.",
            )
        return candidate
    return validate_workspace_id(x_workspace_id)


def _client_bucket(request: Request, scope: str) -> str:
    raw_ip = request.client.host if request.client else "unknown"
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            raw_ip = forwarded.split(",")[0].strip()
    digest = hashlib.sha256(f"{settings.ip_salt}:{scope}:{raw_ip}".encode()).hexdigest()
    return f"{scope}:{digest[:24]}"


async def _enforce_rate_limit(
    request: Request,
    scope: str,
    limit: int = RATE_LIMIT_MUTATIONS_PER_MIN,
) -> None:
    bucket = _client_bucket(request, scope)
    allowed = await storage.consume_rate_limit(
        bucket,
        limit,
        RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Wait a moment before retrying.",
        )


def _entry_to_model(entry: StoredEntry) -> CacheEntryItem:
    return CacheEntryItem(
        id=entry.id,
        tenant_id=entry.tenant_id,
        kb_version=entry.kb_version,
        query_raw=entry.query_raw,
        query_norm=entry.query_norm,
        query_hash=entry.query_hash,
        entity_sig=entry.entity_sig,
        temporal_sig=entry.temporal_sig,
        action_sig=entry.action_sig,
        response_text=entry.response_text,
        model_id=entry.model_id,
        is_seeded=entry.is_seeded,
        hit_count=entry.hit_count,
        ttl_expires_at=entry.ttl_expires_at,
        is_expired=entry.is_expired,
        created_at=entry.created_at,
    )


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "semcache",
        "storage_backend": storage.backend_name,
        "embedding_model_id": EMBEDDING_MODEL_ID,
    }


@app.get("/api/state", response_model=WorkspaceStateResponse)
async def get_state(workspace_id: str = Depends(get_workspace_id)) -> WorkspaceStateResponse:
    kb_version = await storage.ensure_workspace(workspace_id)
    entries = await storage.list_entries(workspace_id)
    emb_count = await storage.count_embeddings(workspace_id)
    expired = sum(1 for e in entries if e.is_expired)
    active = sum(1 for e in entries if not e.is_expired and e.kb_version == kb_version)
    tenants = sorted({*DEFAULT_TENANTS, *(e.tenant_id for e in entries)})
    presets = [
        PresetSummary(
            id=p.id,
            label=p.label,
            provider=p.provider,
            uncached_input_per_1m=p.uncached_input_per_1m,
            cached_input_per_1m=p.cached_input_per_1m,
            output_per_1m=p.output_per_1m,
            min_prefix_tokens=p.min_prefix_tokens,
            ttft_uncached_ms=p.ttft_uncached_ms,
            ttft_prefix_cached_ms=p.ttft_prefix_cached_ms,
            tpot_ms_per_token=p.tpot_ms_per_token,
        )
        for p in PRICING_PRESETS.values()
    ]
    return WorkspaceStateResponse(
        workspace_id=workspace_id,
        kb_version=kb_version,
        storage_backend=storage.backend_name,
        embedding_model_id=EMBEDDING_MODEL_ID,
        entry_count=len(entries),
        active_entry_count=active,
        expired_entry_count=expired,
        embedding_cache_count=emb_count,
        tenants=tenants,
        presets=presets,
        sweep_thresholds=list(SWEEP_THRESHOLDS),
    )


@app.get("/api/scenarios", response_model=list[ScenarioItem])
async def list_scenarios() -> list[ScenarioItem]:
    return list(SCENARIOS)


@app.get("/api/entries", response_model=list[CacheEntryItem])
async def list_entries(
    tenant_id: str | None = Query(default=None),
    kb_version: int | None = Query(default=None, ge=1),
    workspace_id: str = Depends(get_workspace_id),
) -> list[CacheEntryItem]:
    entries = await storage.list_entries(workspace_id, tenant_id=tenant_id, kb_version=kb_version)
    return [_entry_to_model(e) for e in entries]


@app.post("/api/entries", response_model=CacheEntryItem, status_code=201)
async def create_entry(
    body: CreateEntryRequest,
    request: Request,
    workspace_id: str = Depends(get_workspace_id),
) -> CacheEntryItem:
    await _enforce_rate_limit(request, "entries")
    tenant_clean = body.tenant_id.strip().lower()
    if not TENANT_ID_PATTERN.match(tenant_clean):
        raise HTTPException(status_code=422, detail="Invalid tenant identifier format.")

    no_cache, reason = detect_sensitive_no_cache(body.query)
    if no_cache:
        raise HTTPException(
            status_code=422,
            detail=f"Refused to cache sensitive or mutating query ({reason}).",
        )

    existing = await storage.list_entries(workspace_id)
    if len(existing) >= MAX_WORKSPACE_ENTRIES:
        raise HTTPException(
            status_code=422,
            detail=f"Workspace cache limit reached ({MAX_WORKSPACE_ENTRIES} entries). Reset workspace to continue.",
        )

    kb_version = await storage.get_kb_version(workspace_id)
    norm = normalize_query(body.query)
    q_hash = compute_query_hash(tenant_clean, kb_version, norm)
    sig = extract_signature(body.query, tenant_clean, kb_version)
    vec = embed_text(norm)
    expires_at = (datetime.now(UTC) + timedelta(seconds=body.ttl_seconds)).isoformat()
    entry_id = f"custom_{uuid.uuid4().hex[:10]}"

    record = {
        "id": entry_id,
        "tenant_id": tenant_clean,
        "kb_version": kb_version,
        "query_raw": body.query.strip(),
        "query_norm": norm,
        "query_hash": q_hash,
        "entity_sig": sig.entity_sig,
        "temporal_sig": sig.temporal_sig,
        "action_sig": sig.action_sig,
        "response_text": body.response.strip(),
        "model_id": EMBEDDING_MODEL_ID,
        "embedding": vec,
        "is_seeded": False,
        "ttl_expires_at": expires_at,
    }
    await storage.upsert_entry(workspace_id, record)
    return CacheEntryItem(
        id=entry_id,
        tenant_id=tenant_clean,
        kb_version=kb_version,
        query_raw=record["query_raw"],
        query_norm=norm,
        query_hash=q_hash,
        entity_sig=sig.entity_sig,
        temporal_sig=sig.temporal_sig,
        action_sig=sig.action_sig,
        response_text=record["response_text"],
        model_id=EMBEDDING_MODEL_ID,
        is_seeded=False,
        hit_count=0,
        ttl_expires_at=expires_at,
        is_expired=False,
        created_at=datetime.now(UTC).isoformat(),
    )


@app.delete("/api/entries/{entry_id}")
async def delete_entry(
    entry_id: str,
    workspace_id: str = Depends(get_workspace_id),
) -> JSONResponse:
    deleted = await storage.delete_entry(workspace_id, entry_id)
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Cache entry not found.")
    return JSONResponse({"deleted": True, "id": entry_id})


@app.post("/api/lookup", response_model=LookupResponse)
async def lookup(
    body: LookupRequest,
    request: Request,
    workspace_id: str = Depends(get_workspace_id),
) -> LookupResponse:
    await _enforce_rate_limit(request, "lookup", limit=RATE_LIMIT_LOOKUP_PER_MIN)
    tenant_clean = body.tenant_id.strip().lower()
    if not TENANT_ID_PATTERN.match(tenant_clean):
        raise HTTPException(status_code=422, detail="Invalid tenant identifier format.")
    return await run_live_lookup(
        storage=storage,
        workspace_id=workspace_id,
        query_raw=body.query,
        tenant_id=tenant_clean,
        naive_threshold=body.naive_threshold,
        guarded_threshold=body.guarded_threshold,
        preset_id=body.preset_id,
        prefix_aligned=body.prefix_aligned,
    )


@app.post("/api/kb/bump")
async def bump_kb_version(
    request: Request,
    workspace_id: str = Depends(get_workspace_id),
) -> dict[str, int | str]:
    await _enforce_rate_limit(request, "kb_bump")
    new_version = await storage.bump_kb_version(workspace_id)
    return {
        "workspace_id": workspace_id,
        "kb_version": new_version,
        "status": "invalidated_previous_versions",
    }


@app.post("/api/workspace/reset")
async def reset_workspace(
    request: Request,
    workspace_id: str = Depends(get_workspace_id),
) -> dict[str, int | str]:
    await _enforce_rate_limit(request, "reset")
    await storage.reset_workspace(workspace_id)
    return {
        "workspace_id": workspace_id,
        "kb_version": 1,
        "status": "reset_complete",
    }


@app.post("/api/sweep", response_model=SweepResponse)
async def sweep(
    body: SweepRequest,
    request: Request,
    workspace_id: str = Depends(get_workspace_id),
) -> SweepResponse:
    await _enforce_rate_limit(request, "sweep")
    return await run_threshold_sweep(
        storage=storage,
        workspace_id=workspace_id,
        preset_id=body.preset_id,
        prefix_aligned=body.prefix_aligned,
        custom_queries=body.custom_queries,
        save_run=body.save_run,
    )


@app.get("/api/runs", response_model=list[SavedRunItem])
async def list_runs(
    limit: int = Query(default=20, ge=1, le=50),
    workspace_id: str = Depends(get_workspace_id),
) -> list[SavedRunItem]:
    rows = await storage.list_runs(workspace_id, limit=limit)
    return [
        SavedRunItem(
            run_id=str(r["run_id"]),
            mode=str(r["mode"]),
            threshold=float(r["threshold"]),
            total_queries=int(r["total_queries"]),
            exact_hits=int(r["exact_hits"]),
            semantic_true_hits=int(r["semantic_true_hits"]),
            poison_hits=int(r["poison_hits"]),
            misses=int(r["misses"]),
            savings_usd_100k=float(r["savings_usd_100k"]),
            p50_ms=float(r["p50_ms"]),
            p95_ms=float(r["p95_ms"]),
            created_at=str(r["created_at"]),
        )
        for r in rows
    ]


@app.delete("/api/runs/{run_id}")
async def delete_run(
    run_id: str,
    workspace_id: str = Depends(get_workspace_id),
) -> JSONResponse:
    deleted = await storage.delete_run(workspace_id, run_id)
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Run not found.")
    return JSONResponse({"deleted": True, "run_id": run_id})


@app.get("/api/prefix/presets", response_model=list[PrefixPresetItem])
async def prefix_presets() -> list[PrefixPresetItem]:
    return [PrefixPresetItem(**item) for item in get_prefix_presets()]


@app.post("/api/prefix/audit", response_model=PrefixAuditResponse)
async def prefix_audit(body: PrefixAuditRequest) -> PrefixAuditResponse:
    return audit_prefix_layout(
        blocks=body.blocks,
        preset_id=body.preset_id,
        requests_per_month=body.requests_per_month,
    )
