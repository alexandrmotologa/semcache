"""Runtime configuration, bounds, threshold grids, and provider presets."""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass

EMBEDDING_DIM = 384
EMBEDDING_MODEL_ID = "semcache-det-384-v1"

MAX_QUERY_CHARS = 500
MAX_RESPONSE_CHARS = 2_000
MAX_TENANT_CHARS = 48
MAX_WORKSPACE_ENTRIES = 150
MAX_BATCH_QUERIES = 100
MAX_PREFIX_BLOCKS = 20
MAX_PREFIX_CHARS = 30_000
MAX_TTL_SECONDS = 86_400 * 30
DEFAULT_TTL_SECONDS = 3_600

MIN_THRESHOLD = 0.50
MAX_THRESHOLD = 0.99
DEFAULT_NAIVE_THRESHOLD = 0.90
DEFAULT_GUARDED_THRESHOLD = 0.92

SWEEP_THRESHOLDS: tuple[float, ...] = (
    0.80,
    0.84,
    0.88,
    0.90,
    0.92,
    0.94,
    0.95,
    0.96,
    0.97,
    0.98,
    0.99,
)

WORKSPACE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{8,64}$")
TENANT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{2,48}$")
DEFAULT_WORKSPACE_ID = "ws_default_local"
DEFAULT_TENANTS: tuple[str, ...] = ("tenant_acme", "tenant_globex")

MIN_RECOMMENDED_SEMANTIC_FLOOR = 0.88
RATE_LIMIT_MUTATIONS_PER_MIN = 60
RATE_LIMIT_LOOKUP_PER_MIN = 120
RATE_LIMIT_WINDOW_SECONDS = 60


@dataclass(frozen=True)
class PricingPreset:
    id: str
    label: str
    provider: str
    uncached_input_per_1m: float
    cached_input_per_1m: float
    output_per_1m: float
    embed_per_1m: float
    min_prefix_tokens: int
    rewrite_ms: float
    embed_miss_ms: float
    rerank_ms: float
    ttft_uncached_ms: float
    ttft_prefix_cached_ms: float
    tpot_ms_per_token: float
    avg_input_tokens: int
    avg_cached_prefix_tokens: int
    avg_output_tokens: int


PRICING_PRESETS: dict[str, PricingPreset] = {
    "sonnet-4": PricingPreset(
        id="sonnet-4",
        label="Frontier Balanced (Sonnet-class)",
        provider="Anthropic",
        uncached_input_per_1m=3.00,
        cached_input_per_1m=0.30,
        output_per_1m=15.00,
        embed_per_1m=0.02,
        min_prefix_tokens=1024,
        rewrite_ms=28.0,
        embed_miss_ms=24.0,
        rerank_ms=42.0,
        ttft_uncached_ms=680.0,
        ttft_prefix_cached_ms=290.0,
        tpot_ms_per_token=14.0,
        avg_input_tokens=4200,
        avg_cached_prefix_tokens=3400,
        avg_output_tokens=140,
    ),
    "gpt-4.1": PricingPreset(
        id="gpt-4.1",
        label="Enterprise General (GPT-4.1-class)",
        provider="OpenAI",
        uncached_input_per_1m=2.00,
        cached_input_per_1m=0.50,
        output_per_1m=8.00,
        embed_per_1m=0.02,
        min_prefix_tokens=1024,
        rewrite_ms=24.0,
        embed_miss_ms=22.0,
        rerank_ms=38.0,
        ttft_uncached_ms=540.0,
        ttft_prefix_cached_ms=260.0,
        tpot_ms_per_token=11.5,
        avg_input_tokens=4200,
        avg_cached_prefix_tokens=3400,
        avg_output_tokens=140,
    ),
    "deepseek-chat": PricingPreset(
        id="deepseek-chat",
        label="Value Reasoning (DeepSeek-class)",
        provider="DeepSeek",
        uncached_input_per_1m=0.27,
        cached_input_per_1m=0.07,
        output_per_1m=1.10,
        embed_per_1m=0.02,
        min_prefix_tokens=64,
        rewrite_ms=26.0,
        embed_miss_ms=25.0,
        rerank_ms=40.0,
        ttft_uncached_ms=790.0,
        ttft_prefix_cached_ms=350.0,
        tpot_ms_per_token=18.0,
        avg_input_tokens=4200,
        avg_cached_prefix_tokens=3400,
        avg_output_tokens=140,
    ),
    "flash-class": PricingPreset(
        id="flash-class",
        label="Low-Latency Fast (Flash-class)",
        provider="Google",
        uncached_input_per_1m=0.30,
        cached_input_per_1m=0.075,
        output_per_1m=2.50,
        embed_per_1m=0.01,
        min_prefix_tokens=1024,
        rewrite_ms=18.0,
        embed_miss_ms=16.0,
        rerank_ms=30.0,
        ttft_uncached_ms=320.0,
        ttft_prefix_cached_ms=165.0,
        tpot_ms_per_token=6.2,
        avg_input_tokens=4200,
        avg_cached_prefix_tokens=3400,
        avg_output_tokens=140,
    ),
}

DEFAULT_PRESET_ID = "sonnet-4"


@dataclass(frozen=True)
class Settings:
    env: str
    storage_mode: str
    sqlite_path: str
    supabase_url: str
    supabase_anon_key: str
    ip_salt: str
    allowed_origins: tuple[str, ...]
    trust_proxy_headers: bool = False

    @property
    def use_supabase(self) -> bool:
        return (
            self.storage_mode == "supabase"
            and bool(self.supabase_url)
            and bool(self.supabase_anon_key)
        )


def load_settings() -> Settings:
    env = os.getenv("SEMCACHE_ENV", "development").strip().lower()
    raw_mode = os.getenv("SEMCACHE_STORAGE_MODE", "").strip().lower()
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY", "").strip()

    if not raw_mode:
        raw_mode = "supabase" if (supabase_url and supabase_anon_key) else "sqlite"

    raw_origins = os.getenv(
        "SEMCACHE_ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    )
    allowed = tuple(o.strip() for o in raw_origins.split(",") if o.strip())

    sqlite_default = "/tmp/semcache.db" if os.getenv("VERCEL") == "1" else ".semcache/semcache.db"
    env_salt = os.getenv("SEMCACHE_IP_SALT", "").strip()
    ip_salt = env_salt or secrets.token_hex(16)
    trust_proxy_raw = os.getenv("SEMCACHE_TRUST_PROXY", "").strip().lower()
    trust_proxy = trust_proxy_raw in ("1", "true", "yes") or os.getenv("VERCEL") == "1"

    return Settings(
        env=env,
        storage_mode=raw_mode,
        sqlite_path=os.getenv("SEMCACHE_SQLITE_PATH", sqlite_default).strip(),
        supabase_url=supabase_url,
        supabase_anon_key=supabase_anon_key,
        ip_salt=ip_salt,
        allowed_origins=allowed,
        trust_proxy_headers=trust_proxy,
    )


def validate_workspace_id(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if candidate and WORKSPACE_ID_PATTERN.match(candidate):
        return candidate
    return DEFAULT_WORKSPACE_ID


def get_preset(preset_id: str | None) -> PricingPreset:
    if preset_id and preset_id in PRICING_PRESETS:
        return PRICING_PRESETS[preset_id]
    return PRICING_PRESETS[DEFAULT_PRESET_ID]
