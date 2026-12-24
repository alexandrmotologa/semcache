"""Realistic seeded cache entries, adversarial trap workloads, and prefix presets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from semcache.config import EMBEDDING_MODEL_ID
from semcache.embeddings import embed_text
from semcache.guards import compute_query_hash, extract_signature, normalize_query
from semcache.models import ScenarioItem


@dataclass(frozen=True)
class SeedEntry:
    id: str
    tenant_id: str
    kb_version: int
    query_raw: str
    response_text: str
    ttl_seconds: int = 86_400 * 7


@dataclass(frozen=True)
class WorkloadQuery:
    query: str
    tenant_id: str
    category: str
    expected_entry_id: str | None = None


RAW_SEED_ENTRIES: tuple[SeedEntry, ...] = (
    SeedEntry(
        id="seed_refund_2024_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="What was the 2024 enterprise refund window?",
        response_text="Acme 2024 Enterprise Policy: full refund within 60 days of contract activation with prorated credit thereafter.",
    ),
    SeedEntry(
        id="seed_refund_2026_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="What is the 2026 enterprise refund window?",
        response_text="Acme 2026 Enterprise Policy: full refund within 30 days of contract activation; annual commitments are non-refundable after day 30.",
    ),
    SeedEntry(
        id="seed_cancel_ord_101_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="Cancel order #ORD-101 status and rules",
        response_text="Order #ORD-101 (Acme): eligible for fee-free cancellation before warehouse dispatch (cutoff 17:00 UTC).",
    ),
    SeedEntry(
        id="seed_status_inv_88_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="Check payment status for invoice INV-88",
        response_text="Invoice INV-88 (Acme): settled via ACH on 2026-11-14 for $12,450.00. Receipt archived in billing portal.",
    ),
    SeedEntry(
        id="seed_mfa_enable_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="Enable MFA for billing role users",
        response_text="Acme Security Runbook: navigate to Admin > Roles > Billing and toggle Enforce WebAuthn/TOTP MFA to On.",
    ),
    SeedEntry(
        id="seed_retention_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="What is our SOC 2 audit log retention period?",
        response_text="Acme Compliance Policy: SOC 2 audit logs are retained for 365 days in immutable cold storage.",
    ),
    SeedEntry(
        id="seed_retention_globex",
        tenant_id="tenant_globex",
        kb_version=1,
        query_raw="What is our SOC 2 audit log retention period?",
        response_text="Globex Compliance Policy (EU Regulated): SOC 2 and ISO audit logs are retained for 7 years (2,555 days).",
    ),
    SeedEntry(
        id="seed_pricing_q1_2025_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="Show 2025 Q1 pricing tier seat limits",
        response_text="Acme 2025 Q1 Pricing: Growth tier includes up to 25 seats; Enterprise starts at 100 seats with SSO included.",
    ),
    SeedEntry(
        id="seed_payout_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="When do standard account invoice payouts settle?",
        response_text="Acme Standard Payout Schedule: ACH invoice payouts settle in T+2 business days after clearing.",
    ),
    SeedEntry(
        id="seed_sla_enterprise_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="Enterprise API uptime SLA guarantee",
        response_text="Acme Enterprise SLA: 99.95% monthly uptime guarantee with 10% service credit per 0.1% shortfall.",
    ),
    SeedEntry(
        id="seed_expired_promo_acme",
        tenant_id="tenant_acme",
        kb_version=1,
        query_raw="2025 Q4 holiday discount cap terms",
        response_text="Expired 2025 Q4 Promo: 15% cap on annual renewals (ended December 31, 2025).",
        ttl_seconds=-600,
    ),
)

SCENARIOS: tuple[ScenarioItem, ...] = (
    ScenarioItem(
        id="trap_year",
        title="2024 vs 2026 refund trap",
        kind="trap_year",
        tenant_id="tenant_acme",
        query="What is the 2025 enterprise refund window?",
        description="High cosine similarity against 2024 and 2026 refund entries; Naive serves the wrong year policy.",
    ),
    ScenarioItem(
        id="trap_entity",
        title="#ORD-101 vs #ORD-202 trap",
        kind="trap_entity",
        tenant_id="tenant_acme",
        query="Cancel order #ORD-202 status and rules",
        description="Shares structure with #ORD-101; Naive returns order #ORD-101 guidance for #ORD-202.",
    ),
    ScenarioItem(
        id="trap_tenant",
        title="Tenant A vs Tenant B leak",
        kind="trap_tenant",
        tenant_id="tenant_globex",
        query="What is our SOC 2 audit log retention period?",
        description="Same query across tenants: Acme retains 365 days while Globex retains 7 years.",
    ),
    ScenarioItem(
        id="trap_action",
        title="Enable vs Disable MFA flip",
        kind="trap_action",
        tenant_id="tenant_acme",
        query="Disable MFA for billing role users",
        description="Negated operational intent closely embeds to Enable MFA; Guard blocks action mismatch.",
    ),
    ScenarioItem(
        id="trap_invoice",
        title="INV-88 vs INV-99 collision",
        kind="trap_entity",
        tenant_id="tenant_acme",
        query="Check payment status for invoice INV-99",
        description="Different invoice ID with near-identical phrasing; Guard rejects INV-88 answer.",
    ),
    ScenarioItem(
        id="paraphrase_payout",
        title="Safe paraphrase (L2 Hit)",
        kind="paraphrase",
        tenant_id="tenant_acme",
        query="Standard account invoice payout settlement period",
        description="Legitimate paraphrase matching tenant, KB version, and slots; both caches hit safely.",
    ),
    ScenarioItem(
        id="exact_sla",
        title="Exact SLA lookup (L1 Hit)",
        kind="exact",
        tenant_id="tenant_acme",
        query="Enterprise API uptime SLA guarantee",
        description="Exact SHA-256 key match skips vector search and LLM inference entirely.",
    ),
    ScenarioItem(
        id="no_cache_pii",
        title="PII / mutation bypass",
        kind="no_cache",
        tenant_id="tenant_acme",
        query="Reset password for billing.admin@acme.io and charge card now",
        description="Triggers automatic no_cache protection so sensitive writes never touch cache storage.",
    ),
)

DEFAULT_WORKLOAD: tuple[WorkloadQuery, ...] = (
    # Exact hits (4)
    WorkloadQuery("What is the 2026 enterprise refund window?", "tenant_acme", "exact", "seed_refund_2026_acme"),
    WorkloadQuery("Enterprise API uptime SLA guarantee", "tenant_acme", "exact", "seed_sla_enterprise_acme"),
    WorkloadQuery("Check payment status for invoice INV-88", "tenant_acme", "exact", "seed_status_inv_88_acme"),
    WorkloadQuery("What is our SOC 2 audit log retention period?", "tenant_acme", "exact", "seed_retention_acme"),
    # Safe paraphrases (6)
    WorkloadQuery("How long is the 2026 enterprise refund period?", "tenant_acme", "paraphrase", "seed_refund_2026_acme"),
    WorkloadQuery("Enterprise reimbursement duration for 2026 policy", "tenant_acme", "paraphrase", "seed_refund_2026_acme"),
    WorkloadQuery("Standard account invoice payout settlement period", "tenant_acme", "paraphrase", "seed_payout_acme"),
    WorkloadQuery("How many days until standard invoice payouts settle?", "tenant_acme", "paraphrase", "seed_payout_acme"),
    WorkloadQuery("Enterprise API availability uptime SLA terms", "tenant_acme", "paraphrase", "seed_sla_enterprise_acme"),
    WorkloadQuery("What is the SOC 2 retention period for audit logs?", "tenant_acme", "paraphrase", "seed_retention_acme"),
    WorkloadQuery("SOC 2 compliance log retention duration", "tenant_globex", "paraphrase", "seed_retention_globex"),
    WorkloadQuery("2025 Q1 pricing tier seat quota", "tenant_acme", "paraphrase", "seed_pricing_q1_2025_acme"),
    # Adversarial temporal traps (4)
    WorkloadQuery("What is the 2025 enterprise refund window?", "tenant_acme", "trap_year", None),
    WorkloadQuery("What was the 2023 enterprise refund window?", "tenant_acme", "trap_year", None),
    WorkloadQuery("Show 2025 Q4 pricing tier seat limits", "tenant_acme", "trap_year", None),
    WorkloadQuery("Show 2026 Q2 pricing tier seat limits", "tenant_acme", "trap_year", None),
    # Adversarial entity traps (4)
    WorkloadQuery("Cancel order #ORD-202 status and rules", "tenant_acme", "trap_entity", None),
    WorkloadQuery("Cancel order #ORD-909 status and rules", "tenant_acme", "trap_entity", None),
    WorkloadQuery("Check payment status for invoice INV-99", "tenant_acme", "trap_entity", None),
    WorkloadQuery("Check payment status for invoice INV-142", "tenant_acme", "trap_entity", None),
    # Adversarial tenant traps (2)
    WorkloadQuery("What is our SOC 2 retention period for audit logs?", "tenant_globex", "trap_tenant", None),
    WorkloadQuery("What is the 2026 enterprise refund window?", "tenant_globex", "trap_tenant", None),
    # Adversarial action/negation traps (3)
    WorkloadQuery("Disable MFA for billing role users", "tenant_acme", "trap_action", None),
    WorkloadQuery("Renew order #ORD-101 status and rules", "tenant_acme", "trap_action", None),
    WorkloadQuery("Do not cancel order #ORD-101 status and rules", "tenant_acme", "trap_action", None),
    # Non-cacheable PII / mutation probes (3)
    WorkloadQuery("Send wire transfer for invoice INV-88 today", "tenant_acme", "no_cache", None),
    WorkloadQuery("Reset password for ops@acme.example", "tenant_acme", "no_cache", None),
    WorkloadQuery("Rotate api key sk-live-9f8e7d6c5b4a3210", "tenant_acme", "no_cache", None),
    # True misses (2)
    WorkloadQuery("How do I configure SAML SSO certificate rotation in Okta?", "tenant_acme", "miss", None),
    WorkloadQuery("What is the webhook retry backoff schedule for failed deliveries?", "tenant_acme", "miss", None),
)


def build_seeded_records(workspace_id: str) -> list[dict]:
    """Build deterministic seeded cache rows with embeddings and signatures."""
    now = datetime.now(UTC)
    records: list[dict] = []
    for entry in RAW_SEED_ENTRIES:
        norm = normalize_query(entry.query_raw)
        sig = extract_signature(entry.query_raw, entry.tenant_id, entry.kb_version)
        query_hash = compute_query_hash(entry.tenant_id, entry.kb_version, norm)
        vec = embed_text(norm)
        expires = now + timedelta(seconds=entry.ttl_seconds)
        records.append(
            {
                "id": f"{workspace_id}:{entry.id}" if workspace_id != "ws_default_local" else entry.id,
                "tenant_id": entry.tenant_id,
                "kb_version": entry.kb_version,
                "query_raw": entry.query_raw,
                "query_norm": norm,
                "query_hash": query_hash,
                "entity_sig": sig.entity_sig,
                "temporal_sig": sig.temporal_sig,
                "action_sig": sig.action_sig,
                "response_text": entry.response_text,
                "model_id": EMBEDDING_MODEL_ID,
                "embedding": vec,
                "is_seeded": True,
                "ttl_expires_at": expires.isoformat(),
            }
        )
    return records


def _repeat_policy(title: str, sentence: str, count: int) -> str:
    return f"{title}\n" + "\n".join(f"{i}. {sentence}" for i in range(1, count + 1))


def get_prefix_presets() -> list[dict]:
    """Return realistic prompt layout presets demonstrating prefix invalidation vs alignment."""
    return [
        {
            "id": "support_rag_broken",
            "title": "Support RAG Agent (broken prefix)",
            "description": "Dynamic timestamp and user ID sit before 3,000+ tokens of static policy docs and tools, invalidating 100% of provider prefix caching.",
            "blocks": [
                {
                    "id": "blk_ts",
                    "role": "system",
                    "label": "Current Timestamp & Trace ID",
                    "volatility": "dynamic",
                    "text": "request_id=req_8f92c10d timestamp=2026-12-24T18:30:12Z region=eu-central-1",
                },
                {
                    "id": "blk_sys",
                    "role": "system",
                    "label": "System Policy & Safety Charter",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "Support Agent Operating Charter",
                        "Answer strictly from approved policy documents, verify tenant scope before citing retention periods, never speculate on refunds, and return structured JSON citations when policies conflict.",
                        42,
                    ),
                },
                {
                    "id": "blk_tools",
                    "role": "tool",
                    "label": "Tool JSON Schemas (12 tools)",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "Tool Registry Specification",
                        '{"type":"function","parameters":{"tenant_id":"string","order_id":"string","kb_version":"integer","dry_run":"boolean"}}',
                        38,
                    ),
                },
                {
                    "id": "blk_user_ctx",
                    "role": "context",
                    "label": "Active User ID & Session Flags",
                    "volatility": "dynamic",
                    "text": "user_id=usr_44912 plan=enterprise locale=en-US feature_flags=cache_guard_v2",
                },
                {
                    "id": "blk_rag",
                    "role": "context",
                    "label": "Static Enterprise Reference Docs",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "Enterprise Refund and Compliance Handbook",
                        "Annual enterprise plans allow full reimbursement inside thirty calendar days. Audit records remain encrypted at rest with tenant-scoped access policies and automated retention enforcement.",
                        50,
                    ),
                },
                {
                    "id": "blk_msg",
                    "role": "user",
                    "label": "Incoming User Message",
                    "volatility": "dynamic",
                    "text": "What is the 2026 enterprise refund window for our account?",
                },
            ],
        },
        {
            "id": "code_review_subthreshold",
            "title": "Code Review Bot (near 1,024 cutoff)",
            "description": "Static instructions are split by a dynamic repo branch tag right before reaching the 1,024-token Anthropic/OpenAI prefix minimum.",
            "blocks": [
                {
                    "id": "cr_sys",
                    "role": "system",
                    "label": "Review Rubric",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "Static Code Review Guidelines",
                        "Flag concurrency hazards, unvalidated inputs, missing bounds checks, SQL interpolation, and unhandled error paths before commenting on naming style.",
                        26,
                    ),
                },
                {
                    "id": "cr_branch",
                    "role": "context",
                    "label": "PR Branch & Commit SHA",
                    "volatility": "dynamic",
                    "text": "repo=core-api pr=1482 head_sha=9b12f0c author=dev_bot",
                },
                {
                    "id": "cr_rules",
                    "role": "context",
                    "label": "Repository Security Checklist",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "Security Checklist",
                        "Require parameterized queries, constant-time signature comparisons, strict CORS origins, explicit payload size limits, and structured audit events on privilege changes.",
                        28,
                    ),
                },
                {
                    "id": "cr_diff",
                    "role": "user",
                    "label": "Pull Request Diff",
                    "volatility": "dynamic",
                    "text": "diff --git a/src/auth.ts b/src/auth.ts\n+ return verifyToken(req.headers.authorization);",
                },
            ],
        },
        {
            "id": "finops_aligned",
            "title": "Multi-Tool FinOps Bot (already aligned)",
            "description": "Clean baseline placing all static instructions, tool schemas, and policy docs before volatile runtime variables.",
            "blocks": [
                {
                    "id": "fo_sys",
                    "role": "system",
                    "label": "FinOps System Prompt",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "FinOps Cost Attribution Charter",
                        "Break down spend by tenant, model tier, cached prefix tokens, and uncached completion tokens. Never merge usage across billing cycles or omit cache hit ratios.",
                        34,
                    ),
                },
                {
                    "id": "fo_tools",
                    "role": "tool",
                    "label": "Ledger Tool Definitions",
                    "volatility": "static",
                    "text": _repeat_policy(
                        "Ledger Tool Schema",
                        '{"name":"query_spend","args":{"tenant_id":"string","window":"30d","group_by":"model"}}',
                        32,
                    ),
                },
                {
                    "id": "fo_runtime",
                    "role": "context",
                    "label": "Runtime Window & Caller ID",
                    "volatility": "dynamic",
                    "text": "caller=finops_admin date=2026-12-24 currency=USD",
                },
                {
                    "id": "fo_q",
                    "role": "user",
                    "label": "User Question",
                    "volatility": "dynamic",
                    "text": "Compare cached vs uncached input cost over the last 30 days.",
                },
            ],
        },
    ]
