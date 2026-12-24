"""Dual-mode persistence layer: Supabase Postgres (pgvector HNSW) and SQLite WAL fallback."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import httpx

from semcache.config import EMBEDDING_MODEL_ID, Settings
from semcache.embeddings import cosine_similarity, format_pgvector, parse_pgvector
from semcache.seed import build_seeded_records


@dataclass(frozen=True)
class StoredEntry:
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
    created_at: str
    embedding: list[float] | None = None
    cosine_similarity: float = 0.0

    @property
    def is_expired(self) -> bool:
        try:
            exp = datetime.fromisoformat(self.ttl_expires_at.replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            return exp <= datetime.now(UTC)
        except ValueError:
            return True


def _parse_json_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except json.JSONDecodeError:
            return []
    return []


class StorageBackend(Protocol):
    backend_name: str

    async def ensure_workspace(self, workspace_id: str) -> int: ...

    async def get_kb_version(self, workspace_id: str) -> int: ...

    async def bump_kb_version(self, workspace_id: str) -> int: ...

    async def list_entries(
        self,
        workspace_id: str,
        tenant_id: str | None = None,
        kb_version: int | None = None,
    ) -> list[StoredEntry]: ...

    async def upsert_entry(self, workspace_id: str, record: dict[str, Any]) -> None: ...

    async def delete_entry(self, workspace_id: str, entry_id: str) -> int: ...

    async def exact_lookup(
        self,
        workspace_id: str,
        tenant_id: str,
        kb_version: int,
        query_hash: str,
    ) -> StoredEntry | None: ...

    async def search_semantic(
        self,
        workspace_id: str,
        query_vec: list[float],
        limit: int = 12,
    ) -> list[StoredEntry]: ...

    async def increment_hit(self, workspace_id: str, entry_id: str) -> None: ...

    async def get_embedding(
        self,
        workspace_id: str,
        model_id: str,
        text_hash: str,
    ) -> list[float] | None: ...

    async def put_embedding(
        self,
        workspace_id: str,
        model_id: str,
        text_hash: str,
        embedding: list[float],
    ) -> None: ...

    async def count_embeddings(self, workspace_id: str) -> int | None: ...

    async def save_run(self, workspace_id: str, run_payload: dict[str, Any]) -> None: ...

    async def list_runs(self, workspace_id: str, limit: int = 20) -> list[dict[str, Any]]: ...

    async def delete_run(self, workspace_id: str, run_id: str) -> int: ...

    async def reset_workspace(self, workspace_id: str) -> None: ...

    async def consume_rate_limit(
        self,
        bucket_key: str,
        limit: int,
        window_seconds: int,
    ) -> bool: ...


class SQLiteStorage:
    """Thread-safe local SQLite WAL storage with full functional parity to Supabase."""

    backend_name = "sqlite_wal"

    def __init__(self, db_path: str) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS semcache_workspaces (
                  id TEXT PRIMARY KEY,
                  created_at TEXT NOT NULL,
                  last_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS semcache_workspace_state (
                  workspace_id TEXT PRIMARY KEY REFERENCES semcache_workspaces(id) ON DELETE CASCADE,
                  kb_version INTEGER NOT NULL DEFAULT 1,
                  updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS semcache_entries (
                  id TEXT PRIMARY KEY,
                  workspace_id TEXT NOT NULL REFERENCES semcache_workspaces(id) ON DELETE CASCADE,
                  tenant_id TEXT NOT NULL,
                  kb_version INTEGER NOT NULL,
                  query_raw TEXT NOT NULL,
                  query_norm TEXT NOT NULL,
                  query_hash TEXT NOT NULL,
                  entity_sig TEXT NOT NULL,
                  temporal_sig TEXT NOT NULL,
                  action_sig TEXT NOT NULL,
                  response_text TEXT NOT NULL,
                  model_id TEXT NOT NULL,
                  embedding TEXT NOT NULL,
                  is_seeded INTEGER NOT NULL DEFAULT 0,
                  hit_count INTEGER NOT NULL DEFAULT 0,
                  ttl_expires_at TEXT NOT NULL,
                  created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sc_entries_exact
                  ON semcache_entries (workspace_id, tenant_id, kb_version, query_hash);
                CREATE TABLE IF NOT EXISTS semcache_embeddings (
                  workspace_id TEXT NOT NULL REFERENCES semcache_workspaces(id) ON DELETE CASCADE,
                  model_id TEXT NOT NULL,
                  text_hash TEXT NOT NULL,
                  embedding TEXT NOT NULL,
                  hit_count INTEGER NOT NULL DEFAULT 0,
                  created_at TEXT NOT NULL,
                  PRIMARY KEY (workspace_id, model_id, text_hash)
                );
                CREATE TABLE IF NOT EXISTS semcache_replay_runs (
                  run_id TEXT PRIMARY KEY,
                  workspace_id TEXT NOT NULL REFERENCES semcache_workspaces(id) ON DELETE CASCADE,
                  mode TEXT NOT NULL,
                  threshold REAL NOT NULL,
                  total_queries INTEGER NOT NULL,
                  exact_hits INTEGER NOT NULL,
                  semantic_true_hits INTEGER NOT NULL,
                  poison_hits INTEGER NOT NULL,
                  misses INTEGER NOT NULL,
                  savings_usd_100k REAL NOT NULL,
                  p50_ms REAL NOT NULL,
                  p95_ms REAL NOT NULL,
                  details TEXT NOT NULL,
                  created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS semcache_rate_limits (
                  bucket_key TEXT PRIMARY KEY,
                  request_count INTEGER NOT NULL,
                  window_reset_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                """
            )

    def _row_to_entry(self, row: sqlite3.Row, sim: float = 0.0, include_vec: bool = False) -> StoredEntry:
        vec = json.loads(row["embedding"]) if include_vec else None
        return StoredEntry(
            id=row["id"],
            tenant_id=row["tenant_id"],
            kb_version=int(row["kb_version"]),
            query_raw=row["query_raw"],
            query_norm=row["query_norm"],
            query_hash=row["query_hash"],
            entity_sig=_parse_json_list(row["entity_sig"]),
            temporal_sig=_parse_json_list(row["temporal_sig"]),
            action_sig=row["action_sig"],
            response_text=row["response_text"],
            model_id=row["model_id"],
            is_seeded=bool(row["is_seeded"]),
            hit_count=int(row["hit_count"]),
            ttl_expires_at=row["ttl_expires_at"],
            created_at=row["created_at"],
            embedding=vec,
            cosine_similarity=sim,
        )

    def _ensure_ws_sync(self, conn: sqlite3.Connection, workspace_id: str) -> int:
        now = datetime.now(UTC).isoformat()
        conn.execute(
            """
            INSERT INTO semcache_workspaces (id, created_at, last_seen_at)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at
            """,
            (workspace_id, now, now),
        )
        conn.execute(
            """
            INSERT INTO semcache_workspace_state (workspace_id, kb_version, updated_at)
            VALUES (?, 1, ?)
            ON CONFLICT(workspace_id) DO NOTHING
            """,
            (workspace_id, now),
        )
        row = conn.execute(
            "SELECT kb_version FROM semcache_workspace_state WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        return int(row["kb_version"]) if row else 1

    def _seed_if_empty_sync(self, conn: sqlite3.Connection, workspace_id: str) -> None:
        count_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM semcache_entries WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        if count_row and int(count_row["cnt"]) > 0:
            return
        now = datetime.now(UTC).isoformat()
        for rec in build_seeded_records(workspace_id):
            conn.execute(
                """
                INSERT INTO semcache_entries (
                  id, workspace_id, tenant_id, kb_version, query_raw, query_norm, query_hash,
                  entity_sig, temporal_sig, action_sig, response_text, model_id,
                  embedding, is_seeded, hit_count, ttl_expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    rec["id"],
                    workspace_id,
                    rec["tenant_id"],
                    rec["kb_version"],
                    rec["query_raw"],
                    rec["query_norm"],
                    rec["query_hash"],
                    json.dumps(rec["entity_sig"]),
                    json.dumps(rec["temporal_sig"]),
                    rec["action_sig"],
                    rec["response_text"],
                    rec["model_id"],
                    json.dumps(rec["embedding"]),
                    1,
                    rec["ttl_expires_at"],
                    now,
                ),
            )

    async def ensure_workspace(self, workspace_id: str) -> int:
        with self._lock, self._connect() as conn:
            kb_v = self._ensure_ws_sync(conn, workspace_id)
            self._seed_if_empty_sync(conn, workspace_id)
            return kb_v

    async def get_kb_version(self, workspace_id: str) -> int:
        return await self.ensure_workspace(workspace_id)

    async def bump_kb_version(self, workspace_id: str) -> int:
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            conn.execute(
                """
                UPDATE semcache_workspace_state
                SET kb_version = kb_version + 1, updated_at = ?
                WHERE workspace_id = ?
                """,
                (now, workspace_id),
            )
            row = conn.execute(
                "SELECT kb_version FROM semcache_workspace_state WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
            return int(row["kb_version"]) if row else 1

    async def list_entries(
        self,
        workspace_id: str,
        tenant_id: str | None = None,
        kb_version: int | None = None,
    ) -> list[StoredEntry]:
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            self._seed_if_empty_sync(conn, workspace_id)
            clauses = ["workspace_id = ?"]
            params: list[Any] = [workspace_id]
            if tenant_id:
                clauses.append("tenant_id = ?")
                params.append(tenant_id)
            if kb_version is not None:
                clauses.append("kb_version = ?")
                params.append(kb_version)
            sql = (
                "SELECT * FROM semcache_entries WHERE "
                + " AND ".join(clauses)
                + " ORDER BY is_seeded DESC, created_at DESC"
            )
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_entry(r) for r in rows]

    async def upsert_entry(self, workspace_id: str, record: dict[str, Any]) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            conn.execute(
                """
                INSERT INTO semcache_entries (
                  id, workspace_id, tenant_id, kb_version, query_raw, query_norm, query_hash,
                  entity_sig, temporal_sig, action_sig, response_text, model_id,
                  embedding, is_seeded, hit_count, ttl_expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  query_raw = excluded.query_raw,
                  query_norm = excluded.query_norm,
                  query_hash = excluded.query_hash,
                  entity_sig = excluded.entity_sig,
                  temporal_sig = excluded.temporal_sig,
                  action_sig = excluded.action_sig,
                  response_text = excluded.response_text,
                  model_id = excluded.model_id,
                  embedding = excluded.embedding,
                  ttl_expires_at = excluded.ttl_expires_at
                """,
                (
                    record["id"],
                    workspace_id,
                    record["tenant_id"],
                    int(record["kb_version"]),
                    record["query_raw"],
                    record["query_norm"],
                    record["query_hash"],
                    json.dumps(record["entity_sig"]),
                    json.dumps(record["temporal_sig"]),
                    record["action_sig"],
                    record["response_text"],
                    record.get("model_id", EMBEDDING_MODEL_ID),
                    json.dumps(record["embedding"]),
                    1 if record.get("is_seeded") else 0,
                    record["ttl_expires_at"],
                    now,
                ),
            )

    async def delete_entry(self, workspace_id: str, entry_id: str) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM semcache_entries WHERE workspace_id = ? AND id = ?",
                (workspace_id, entry_id),
            )
            return int(cur.rowcount)

    async def exact_lookup(
        self,
        workspace_id: str,
        tenant_id: str,
        kb_version: int,
        query_hash: str,
    ) -> StoredEntry | None:
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            self._seed_if_empty_sync(conn, workspace_id)
            rows = conn.execute(
                """
                SELECT * FROM semcache_entries
                WHERE workspace_id = ? AND tenant_id = ? AND kb_version = ? AND query_hash = ?
                ORDER BY created_at DESC
                """,
                (workspace_id, tenant_id, kb_version, query_hash),
            ).fetchall()
            for row in rows:
                entry = self._row_to_entry(row, sim=1.0)
                if not entry.is_expired:
                    conn.execute(
                        "UPDATE semcache_entries SET hit_count = hit_count + 1 WHERE id = ?",
                        (entry.id,),
                    )
                    return StoredEntry(**{**entry.__dict__, "hit_count": entry.hit_count + 1})
            return None

    async def search_semantic(
        self,
        workspace_id: str,
        query_vec: list[float],
        limit: int = 12,
    ) -> list[StoredEntry]:
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            self._seed_if_empty_sync(conn, workspace_id)
            rows = conn.execute(
                "SELECT * FROM semcache_entries WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchall()
        scored: list[StoredEntry] = []
        for row in rows:
            emb = json.loads(row["embedding"])
            sim = cosine_similarity(query_vec, emb)
            scored.append(self._row_to_entry(row, sim=sim))
        scored.sort(key=lambda item: item.cosine_similarity, reverse=True)
        return scored[: max(1, min(limit, 50))]

    async def increment_hit(self, workspace_id: str, entry_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE semcache_entries SET hit_count = hit_count + 1 WHERE workspace_id = ? AND id = ?",
                (workspace_id, entry_id),
            )

    async def get_embedding(
        self,
        workspace_id: str,
        model_id: str,
        text_hash: str,
    ) -> list[float] | None:
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            row = conn.execute(
                """
                SELECT embedding FROM semcache_embeddings
                WHERE workspace_id = ? AND model_id = ? AND text_hash = ?
                """,
                (workspace_id, model_id, text_hash),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                """
                UPDATE semcache_embeddings
                SET hit_count = hit_count + 1
                WHERE workspace_id = ? AND model_id = ? AND text_hash = ?
                """,
                (workspace_id, model_id, text_hash),
            )
            return [float(x) for x in json.loads(row["embedding"])]

    async def put_embedding(
        self,
        workspace_id: str,
        model_id: str,
        text_hash: str,
        embedding: list[float],
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            conn.execute(
                """
                INSERT INTO semcache_embeddings (workspace_id, model_id, text_hash, embedding, hit_count, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                ON CONFLICT(workspace_id, model_id, text_hash) DO NOTHING
                """,
                (workspace_id, model_id, text_hash, json.dumps(embedding), now),
            )

    async def count_embeddings(self, workspace_id: str) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM semcache_embeddings WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    async def save_run(self, workspace_id: str, run_payload: dict[str, Any]) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            self._ensure_ws_sync(conn, workspace_id)
            conn.execute(
                """
                INSERT INTO semcache_replay_runs (
                  run_id, workspace_id, mode, threshold, total_queries,
                  exact_hits, semantic_true_hits, poison_hits, misses,
                  savings_usd_100k, p50_ms, p95_ms, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_payload["run_id"],
                    workspace_id,
                    run_payload["mode"],
                    float(run_payload["threshold"]),
                    int(run_payload["total_queries"]),
                    int(run_payload["exact_hits"]),
                    int(run_payload["semantic_true_hits"]),
                    int(run_payload["poison_hits"]),
                    int(run_payload["misses"]),
                    float(run_payload["savings_usd_100k"]),
                    float(run_payload["p50_ms"]),
                    float(run_payload["p95_ms"]),
                    json.dumps(run_payload.get("details", {})),
                    now,
                ),
            )

    async def list_runs(self, workspace_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM semcache_replay_runs
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (workspace_id, max(1, min(limit, 50))),
            ).fetchall()
            return [dict(r) for r in rows]

    async def delete_run(self, workspace_id: str, run_id: str) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM semcache_replay_runs WHERE workspace_id = ? AND run_id = ?",
                (workspace_id, run_id),
            )
            return int(cur.rowcount)

    async def reset_workspace(self, workspace_id: str) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM semcache_entries WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM semcache_embeddings WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM semcache_replay_runs WHERE workspace_id = ?", (workspace_id,))
            self._ensure_ws_sync(conn, workspace_id)
            conn.execute(
                "UPDATE semcache_workspace_state SET kb_version = 1, updated_at = ? WHERE workspace_id = ?",
                (now, workspace_id),
            )
            self._seed_if_empty_sync(conn, workspace_id)

    async def consume_rate_limit(
        self,
        bucket_key: str,
        limit: int,
        window_seconds: int,
    ) -> bool:
        now = datetime.now(UTC)
        reset_at = now + timedelta(seconds=max(1, window_seconds))
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT request_count, window_reset_at FROM semcache_rate_limits WHERE bucket_key = ?",
                (bucket_key,),
            ).fetchone()
            if not row:
                conn.execute(
                    """
                    INSERT INTO semcache_rate_limits (bucket_key, request_count, window_reset_at, updated_at)
                    VALUES (?, 1, ?, ?)
                    """,
                    (bucket_key, reset_at.isoformat(), now.isoformat()),
                )
                return 1 <= limit
            existing_reset = datetime.fromisoformat(row["window_reset_at"])
            if existing_reset <= now:
                conn.execute(
                    """
                    UPDATE semcache_rate_limits
                    SET request_count = 1, window_reset_at = ?, updated_at = ?
                    WHERE bucket_key = ?
                    """,
                    (reset_at.isoformat(), now.isoformat(), bucket_key),
                )
                return 1 <= limit
            next_count = int(row["request_count"]) + 1
            conn.execute(
                """
                UPDATE semcache_rate_limits
                SET request_count = ?, updated_at = ?
                WHERE bucket_key = ?
                """,
                (next_count, now.isoformat(), bucket_key),
            )
            return next_count <= limit


class SupabaseStorage:
    """Supabase Postgres backend communicating via PostgREST SECURITY INVOKER RPCs."""

    backend_name = "supabase_pgvector"

    def __init__(self, supabase_url: str, anon_key: str) -> None:
        self._base_url = supabase_url.rstrip("/")
        self._headers = {
            "apikey": anon_key,
            "Authorization": f"Bearer {anon_key}",
            "Content-Type": "application/json",
        }

    async def _rpc(self, name: str, payload: dict[str, Any]) -> Any:
        url = f"{self._base_url}/rest/v1/rpc/{name}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, headers=self._headers, json=payload)
            resp.raise_for_status()
            if not resp.text.strip():
                return None
            return resp.json()

    def _dict_to_entry(self, row: dict[str, Any], sim: float = 0.0) -> StoredEntry:
        return StoredEntry(
            id=str(row["id"]),
            tenant_id=str(row["tenant_id"]),
            kb_version=int(row["kb_version"]),
            query_raw=str(row["query_raw"]),
            query_norm=str(row["query_norm"]),
            query_hash=str(row["query_hash"]),
            entity_sig=_parse_json_list(row.get("entity_sig")),
            temporal_sig=_parse_json_list(row.get("temporal_sig")),
            action_sig=str(row.get("action_sig", "general:pos")),
            response_text=str(row["response_text"]),
            model_id=str(row.get("model_id", EMBEDDING_MODEL_ID)),
            is_seeded=bool(row.get("is_seeded", False)),
            hit_count=int(row.get("hit_count", 0)),
            ttl_expires_at=str(row["ttl_expires_at"]),
            created_at=str(row["created_at"]),
            cosine_similarity=float(row.get("cosine_similarity", sim)),
        )

    async def _seed_if_empty(self, workspace_id: str) -> None:
        existing = await self._rpc(
            "semcache_list_entries",
            {"p_workspace_id": workspace_id, "p_tenant_id": None, "p_kb_version": None},
        )
        if isinstance(existing, list) and len(existing) > 0:
            return
        for rec in build_seeded_records(workspace_id):
            await self.upsert_entry(workspace_id, rec)

    async def ensure_workspace(self, workspace_id: str) -> int:
        res = await self._rpc("semcache_ensure_workspace", {"p_workspace_id": workspace_id})
        await self._seed_if_empty(workspace_id)
        return int(res or 1)

    async def get_kb_version(self, workspace_id: str) -> int:
        res = await self._rpc("semcache_ensure_workspace", {"p_workspace_id": workspace_id})
        return int(res or 1)

    async def bump_kb_version(self, workspace_id: str) -> int:
        res = await self._rpc("semcache_bump_kb_version", {"p_workspace_id": workspace_id})
        return int(res or 2)

    async def list_entries(
        self,
        workspace_id: str,
        tenant_id: str | None = None,
        kb_version: int | None = None,
    ) -> list[StoredEntry]:
        await self.ensure_workspace(workspace_id)
        rows = await self._rpc(
            "semcache_list_entries",
            {
                "p_workspace_id": workspace_id,
                "p_tenant_id": tenant_id,
                "p_kb_version": kb_version,
            },
        )
        if not isinstance(rows, list):
            return []
        return [self._dict_to_entry(r) for r in rows]

    async def upsert_entry(self, workspace_id: str, record: dict[str, Any]) -> None:
        await self._rpc(
            "semcache_upsert_entry",
            {
                "p_workspace_id": workspace_id,
                "p_id": record["id"],
                "p_tenant_id": record["tenant_id"],
                "p_kb_version": int(record["kb_version"]),
                "p_query_raw": record["query_raw"],
                "p_query_norm": record["query_norm"],
                "p_query_hash": record["query_hash"],
                "p_entity_sig": record["entity_sig"],
                "p_temporal_sig": record["temporal_sig"],
                "p_action_sig": record["action_sig"],
                "p_response_text": record["response_text"],
                "p_model_id": record.get("model_id", EMBEDDING_MODEL_ID),
                "p_embedding": format_pgvector(record["embedding"]),
                "p_is_seeded": bool(record.get("is_seeded", False)),
                "p_ttl_expires_at": record["ttl_expires_at"],
            },
        )

    async def delete_entry(self, workspace_id: str, entry_id: str) -> int:
        res = await self._rpc(
            "semcache_delete_entry",
            {"p_workspace_id": workspace_id, "p_entry_id": entry_id},
        )
        return int(res or 0)

    async def exact_lookup(
        self,
        workspace_id: str,
        tenant_id: str,
        kb_version: int,
        query_hash: str,
    ) -> StoredEntry | None:
        rows = await self._rpc(
            "semcache_exact_lookup",
            {
                "p_workspace_id": workspace_id,
                "p_tenant_id": tenant_id,
                "p_kb_version": kb_version,
                "p_query_hash": query_hash,
            },
        )
        if isinstance(rows, list) and len(rows) > 0:
            return self._dict_to_entry(rows[0], sim=1.0)
        return None

    async def search_semantic(
        self,
        workspace_id: str,
        query_vec: list[float],
        limit: int = 12,
    ) -> list[StoredEntry]:
        rows = await self._rpc(
            "semcache_search_semantic",
            {
                "p_workspace_id": workspace_id,
                "p_query_vec": format_pgvector(query_vec),
                "p_limit": max(1, min(limit, 50)),
            },
        )
        if not isinstance(rows, list):
            return []
        return [self._dict_to_entry(r) for r in rows]

    async def increment_hit(self, workspace_id: str, entry_id: str) -> None:
        await self._rpc(
            "semcache_increment_hit",
            {"p_workspace_id": workspace_id, "p_entry_id": entry_id},
        )

    async def get_embedding(
        self,
        workspace_id: str,
        model_id: str,
        text_hash: str,
    ) -> list[float] | None:
        raw = await self._rpc(
            "semcache_get_embedding",
            {
                "p_workspace_id": workspace_id,
                "p_model_id": model_id,
                "p_text_hash": text_hash,
            },
        )
        if isinstance(raw, str) and raw.strip():
            return parse_pgvector(raw)
        return None

    async def put_embedding(
        self,
        workspace_id: str,
        model_id: str,
        text_hash: str,
        embedding: list[float],
    ) -> None:
        await self._rpc(
            "semcache_put_embedding",
            {
                "p_workspace_id": workspace_id,
                "p_model_id": model_id,
                "p_text_hash": text_hash,
                "p_embedding": format_pgvector(embedding),
            },
        )

    async def count_embeddings(self, workspace_id: str) -> int | None:
        try:
            res = await self._rpc(
                "semcache_count_embeddings",
                {"p_workspace_id": workspace_id},
            )
            return int(res) if res is not None else None
        except httpx.HTTPError:
            return None

    async def save_run(self, workspace_id: str, run_payload: dict[str, Any]) -> None:
        await self._rpc(
            "semcache_save_run",
            {
                "p_workspace_id": workspace_id,
                "p_run_id": run_payload["run_id"],
                "p_mode": run_payload["mode"],
                "p_threshold": float(run_payload["threshold"]),
                "p_total_queries": int(run_payload["total_queries"]),
                "p_exact_hits": int(run_payload["exact_hits"]),
                "p_semantic_true_hits": int(run_payload["semantic_true_hits"]),
                "p_poison_hits": int(run_payload["poison_hits"]),
                "p_misses": int(run_payload["misses"]),
                "p_savings_usd_100k": float(run_payload["savings_usd_100k"]),
                "p_p50_ms": float(run_payload["p50_ms"]),
                "p_p95_ms": float(run_payload["p95_ms"]),
                "p_details": run_payload.get("details", {}),
            },
        )

    async def list_runs(self, workspace_id: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self._rpc(
            "semcache_list_runs",
            {"p_workspace_id": workspace_id, "p_limit": max(1, min(limit, 50))},
        )
        return rows if isinstance(rows, list) else []

    async def delete_run(self, workspace_id: str, run_id: str) -> int:
        res = await self._rpc(
            "semcache_delete_run",
            {"p_workspace_id": workspace_id, "p_run_id": run_id},
        )
        return int(res or 0)

    async def reset_workspace(self, workspace_id: str) -> None:
        await self._rpc("semcache_reset_workspace", {"p_workspace_id": workspace_id})
        await self._seed_if_empty(workspace_id)

    async def consume_rate_limit(
        self,
        bucket_key: str,
        limit: int,
        window_seconds: int,
    ) -> bool:
        res = await self._rpc(
            "semcache_consume_rate_limit",
            {
                "p_bucket_key": bucket_key,
                "p_limit": limit,
                "p_window_seconds": window_seconds,
            },
        )
        return bool(res)


def build_storage(settings: Settings) -> StorageBackend:
    if settings.use_supabase:
        return SupabaseStorage(settings.supabase_url, settings.supabase_anon_key)
    return SQLiteStorage(settings.sqlite_path)
