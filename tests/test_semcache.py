"""Comprehensive pytest suite for semcache guards, poisoning defense, sweep, prefix, and API."""

from __future__ import annotations

import asyncio
import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from semcache.config import DEFAULT_PRESET_ID
from semcache.embeddings import cosine_similarity, embed_text
from semcache.guards import (
    compare_signatures,
    detect_sensitive_no_cache,
    extract_action_signature,
    extract_numeric_entities,
    extract_signature,
    extract_temporal_tokens,
    normalize_query,
)
from semcache.models import PromptBlock
from semcache.prefix_auditor import audit_prefix_layout
from semcache.seed import get_prefix_presets
from semcache.storage import SQLiteStorage
from semcache.sweeper import run_threshold_sweep


def test_guard_signature_extractors() -> None:
    assert normalize_query("  Cancel Order #ORD-101?!  ") == "cancel order #ord-101"
    entities = extract_numeric_entities("Refund invoice INV-88 for #ORD-101 amount $1,250.50 (10%)")
    assert "INV-88" in entities
    assert "ORD-101" in entities
    assert "$1250.50" in entities
    assert "10%" in entities

    temps = extract_temporal_tokens("Compare 2024 Q1 vs 2026-03-15 policy")
    assert "YR:2024" in temps
    assert "YR:2026" in temps
    assert "Q:Q1" in temps
    assert "DATE:2026-03-15" in temps

    assert extract_action_signature("Enable MFA for billing") == "enable:pos"
    assert extract_action_signature("Disable MFA for billing") == "disable:pos"
    assert extract_action_signature("Do not cancel order #ORD-101") == "cancel:neg"
    # Regression checks for plain English false positives and local negation scoping
    assert extract_numeric_entities("In case of outage, what is the SLA?") == []
    assert extract_numeric_entities("Show user id for billing portal") == []
    assert extract_numeric_entities("Allow access on port 443") == ["PORT-443"]
    assert extract_numeric_entities("Cancel order #ORD-101, do not renew") == ["ORD-101"]
    assert extract_action_signature("Cancel order #ORD-101, do not renew") == "cancel:pos"
    assert extract_numeric_entities("Compare 5 seats pricing tier") == ["5-SEAT"]
    assert extract_numeric_entities("Compare 50 seats pricing tier") == ["50-SEAT"]


def test_sensitive_no_cache_detection() -> None:
    flagged, reason = detect_sensitive_no_cache("Email ops@acme.io and reset password")
    assert flagged is True
    assert reason in ("email_pii_detected", "transactional_mutation")

    flagged_key, key_reason = detect_sensitive_no_cache("Rotate sk-live-1234567890abcdef")
    assert flagged_key is True
    assert key_reason == "api_key_detected"

    flagged_ok, _ = detect_sensitive_no_cache("What is the 2026 enterprise refund window?")
    assert flagged_ok is False


def test_compare_signatures_detects_all_mismatch_classes() -> None:
    req = extract_signature("Cancel order #ORD-202 in 2026", "tenant_globex", 2)
    mismatches = compare_signatures(
        req_sig=req,
        entry_tenant_id="tenant_acme",
        entry_kb_version=1,
        entry_entity_sig=["ORD-101"],
        entry_temporal_sig=["YR:2024"],
        entry_action_sig="renew:pos",
        is_expired=True,
    )
    assert set(mismatches) == {
        "ttl_expired",
        "tenant_mismatch",
        "kb_version_mismatch",
        "entity_mismatch",
        "temporal_mismatch",
        "action_mismatch",
    }


def test_embedding_high_similarity_for_traps_and_paraphrases() -> None:
    sim_year = cosine_similarity(
        embed_text(normalize_query("What was the 2024 enterprise refund window?")),
        embed_text(normalize_query("What is the 2025 enterprise refund window?")),
    )
    assert sim_year >= 0.90

    sim_order = cosine_similarity(
        embed_text(normalize_query("Cancel order #ORD-101 status and rules")),
        embed_text(normalize_query("Cancel order #ORD-202 status and rules")),
    )
    assert sim_order >= 0.90

    sim_paraphrase = cosine_similarity(
        embed_text(normalize_query("When do standard account invoice payouts settle?")),
        embed_text(normalize_query("Standard account invoice payout settlement period")),
    )
    assert sim_paraphrase >= 0.85


def test_prefix_auditor_broken_vs_optimal() -> None:
    preset = get_prefix_presets()[0]
    blocks = [PromptBlock(**b) for b in preset["blocks"]]
    result = audit_prefix_layout(blocks, DEFAULT_PRESET_ID, requests_per_month=250_000)

    assert result.current_prefix_tokens == 0
    assert result.current_meets_minimum is False
    assert result.optimal_prefix_tokens > result.min_prefix_tokens
    assert result.optimal_meets_minimum is True
    assert result.savings_per_month > 0
    assert result.first_dynamic_label == "Current Timestamp & Trace ID"


def test_threshold_sweep_zero_poison_for_guarded(tmp_path: Path) -> None:
    db = SQLiteStorage(str(tmp_path / "sweep_test.db"))
    res = asyncio.run(
        run_threshold_sweep(
            storage=db,
            workspace_id="ws_pytest_sweep",
            preset_id=DEFAULT_PRESET_ID,
            prefix_aligned=True,
            save_run=True,
        )
    )
    assert len(res.naive_points) == 11
    assert len(res.guarded_points) == 11
    # Naive at 0.90 should suffer poison hits on our adversarial traps
    naive_90 = next(pt for pt in res.naive_points if pt.threshold == 0.90)
    assert naive_90.poison_hits > 0
    # Guarded should maintain 0.0% poison rate across every threshold
    assert all(pt.poison_rate_pct == 0.0 for pt in res.guarded_points)
    assert res.total_queries >= 25
    assert len(res.collisions) >= 10
    assert res.recommended_threshold >= 0.88
    assert res.saved is True
    assert res.run_id is not None

    # Unsaved preview returns saved=False and run_id=None
    preview = asyncio.run(
        run_threshold_sweep(
            storage=db,
            workspace_id="ws_pytest_sweep",
            preset_id=DEFAULT_PRESET_ID,
            prefix_aligned=True,
            save_run=False,
        )
    )
    assert preview.saved is False
    assert preview.run_id is None

    # Ensure tenant tie collision is flagged at 0.90 for Naive
    tenant_traps = [c for c in res.collisions if c.category == "trap_tenant"]
    assert any(c.naive_verdict_at_90 == "POISON_HIT" for c in tenant_traps)


def test_prefix_auditor_role_order_and_user_warning() -> None:
    blocks = [
        PromptBlock(id="u_static", role="user", label="Static User Intro", text="Always respond concisely.", volatility="static"),
        PromptBlock(id="dyn_ts", role="system", label="Timestamp", text="ts=2026-12-24", volatility="dynamic"),
        PromptBlock(id="sys_static", role="system", label="System Rules", text="Follow tenant isolation.", volatility="static"),
    ]
    res = audit_prefix_layout(blocks, DEFAULT_PRESET_ID, requests_per_month=100_000)
    assert res.optimal_blocks[0].id == "sys_static"
    assert res.optimal_blocks[1].id == "u_static"
    assert any("user-role" in w for w in res.warnings)


def test_api_end_to_end_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "api_test.db"
    monkeypatch.setenv("SEMCACHE_STORAGE_MODE", "sqlite")
    monkeypatch.setenv("SEMCACHE_SQLITE_PATH", str(db_path))

    import semcache.server as server_mod

    importlib.reload(server_mod)
    client = TestClient(server_mod.app)
    headers = {"X-Workspace-Id": "ws_api_test_01"}

    # Health & state
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["storage_backend"] == "sqlite_wal"

    # Malformed explicit X-Workspace-Id is rejected with HTTP 400
    r_bad_ws = client.get("/api/state", headers={"X-Workspace-Id": "bad!"})
    assert r_bad_ws.status_code == 400

    r_state = client.get("/api/state", headers=headers)
    assert r_state.status_code == 200
    assert r_state.json()["kb_version"] == 1
    assert r_state.json()["entry_count"] >= 10

    # Naive poison hit vs Guarded blocked miss
    r_lookup = client.post(
        "/api/lookup",
        headers=headers,
        json={
            "query": "Cancel order #ORD-202 status and rules",
            "tenant_id": "tenant_acme",
            "naive_threshold": 0.90,
            "guarded_threshold": 0.92,
            "preset_id": "sonnet-4",
            "prefix_aligned": True,
        },
    )
    assert r_lookup.status_code == 200
    payload = r_lookup.json()
    assert payload["naive"]["verdict"] == "POISON_HIT"
    assert payload["naive"]["is_poisoned"] is True
    assert payload["guarded"]["verdict"] == "BLOCKED_MISS"
    assert payload["guarded"]["is_poisoned"] is False
    assert "entity_mismatch" in payload["guarded"]["mismatch_reasons"]

    # L3 embedding cache hits on repeat call
    r_lookup_2 = client.post(
        "/api/lookup",
        headers=headers,
        json={
            "query": "Cancel order #ORD-202 status and rules",
            "tenant_id": "tenant_acme",
        },
    )
    assert r_lookup_2.status_code == 200
    assert r_lookup_2.json()["guarded"]["embedding_cache_hit"] is True

    # Sensitive no_cache query blocked from both lookup cache and write endpoint
    r_nc = client.post(
        "/api/lookup",
        headers=headers,
        json={"query": "Reset password for ops@acme.io and charge card now"},
    )
    assert r_nc.status_code == 200
    assert r_nc.json()["no_cache"] is True
    assert r_nc.json()["guarded"]["verdict"] == "NO_CACHE"

    r_refuse = client.post(
        "/api/entries",
        headers=headers,
        json={
            "tenant_id": "tenant_acme",
            "query": "Rotate api key sk-live-1234567890abcdef",
            "response": "Should be rejected",
        },
    )
    assert r_refuse.status_code == 422

    # Create and delete custom entry
    r_add = client.post(
        "/api/entries",
        headers=headers,
        json={
            "tenant_id": "tenant_acme",
            "query": "What is the webhook retry policy for EU clusters?",
            "response": "Retries run exponentially up to 6 attempts across 24 hours.",
            "ttl_seconds": 3600,
        },
    )
    assert r_add.status_code == 201
    created_id = r_add.json()["id"]

    r_del = client.delete(f"/api/entries/{created_id}", headers=headers)
    assert r_del.status_code == 200

    # KB version bump invalidates v1 exact hits
    r_bump = client.post("/api/kb/bump", headers=headers)
    assert r_bump.status_code == 200
    assert r_bump.json()["kb_version"] == 2

    r_stale = client.post(
        "/api/lookup",
        headers=headers,
        json={"query": "Enterprise API uptime SLA guarantee", "tenant_id": "tenant_acme"},
    )
    assert r_stale.status_code == 200
    assert r_stale.json()["guarded"]["verdict"] == "BLOCKED_MISS"
    assert "kb_version_mismatch" in r_stale.json()["guarded"]["mismatch_reasons"]

    # Sweep and runs list/delete
    r_sweep = client.post("/api/sweep", headers=headers, json={"save_run": True})
    assert r_sweep.status_code == 200
    run_id = r_sweep.json()["run_id"]

    r_runs = client.get("/api/runs", headers=headers)
    assert r_runs.status_code == 200
    assert any(r["run_id"] == run_id for r in r_runs.json())

    r_del_run = client.delete(f"/api/runs/{run_id}", headers=headers)
    assert r_del_run.status_code == 200

    # Reset brings KB back to v1
    r_reset = client.post("/api/workspace/reset", headers=headers)
    assert r_reset.status_code == 200
    assert r_reset.json()["kb_version"] == 1
