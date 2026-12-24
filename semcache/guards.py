"""Deterministic hard-slot signature extractor and safety guardrails."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_WS_RE = re.compile(r"\s+")
_TRAILING_PUNCT_RE = re.compile(r"[?.!,;:]+$")

# Prefixed entity identifiers must include a separator or digit to avoid plain English false positives
# like "case of", "id for", "portal", "port", or "order".
_PREFIXED_ID_RE = re.compile(
    r"(?:#|\b)(?:ord|inv|sku|tkt|acct|usr|sub|po|req|case|id)"
    r"(?:[-_][a-z0-9]*\d[a-z0-9]*|\d[a-z0-9]*)\b",
    re.IGNORECASE,
)
_HASH_TOKEN_RE = re.compile(r"#[a-z0-9][a-z0-9\-_]{1,12}\b", re.IGNORECASE)
_MONEY_RE = re.compile(r"\$\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\$\d+(?:\.\d{1,2})?")
_PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?%")
_UNIT_NUMBER_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(seats?|users?|days?|hours?|mins?|minutes?|months?|years?|"
    r"gb|mb|tb|kb|requests?|calls?|tier|port)\b|\b(port)\s+(\d{1,5})\b",
    re.IGNORECASE,
)

# Temporal markers
_ISO_DATE_RE = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")
_YEAR_RE = re.compile(r"\b(20\d{2})\b")
_QUARTER_RE = re.compile(r"\b(q[1-4])\b", re.IGNORECASE)
_MONTH_YEAR_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(20\d{2})\b",
    re.IGNORECASE,
)

# Canonical action groups (opposing verbs map to distinct canonical actions)
_ACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cancel", re.compile(r"\b(cancel|abort|void|terminate|stop)\b", re.IGNORECASE)),
    ("renew", re.compile(r"\b(renew|extend|reactivate|resume)\b", re.IGNORECASE)),
    ("enable", re.compile(r"\b(enable|activate|turn on|allow|permit|grant)\b", re.IGNORECASE)),
    ("disable", re.compile(r"\b(disable|deactivate|turn off|block|deny|revoke)\b", re.IGNORECASE)),
    ("upgrade", re.compile(r"\b(upgrade|upsize|promote)\b", re.IGNORECASE)),
    ("downgrade", re.compile(r"\b(downgrade|downsize|demote)\b", re.IGNORECASE)),
    ("delete", re.compile(r"\b(delete|remove|purge|erase|drop)\b", re.IGNORECASE)),
    ("create", re.compile(r"\b(create|provision|issue|add)\b", re.IGNORECASE)),
    ("refund", re.compile(r"\b(refund|reimburse|money[- ]?back|return)\b", re.IGNORECASE)),
    ("status", re.compile(r"\b(status|state|track|tracking|progress)\b", re.IGNORECASE)),
    ("retention", re.compile(r"\b(retention|retain|keep|archive)\b", re.IGNORECASE)),
    ("limit", re.compile(r"\b(limit|limits|quota|cap)\b", re.IGNORECASE)),
    ("payout", re.compile(r"\b(payout|payouts|settle|settlement)\b", re.IGNORECASE)),
    ("sla", re.compile(r"\b(sla|uptime|availability)\b", re.IGNORECASE)),
)
_NEGATION_RE = re.compile(
    r"\b(not|never|without|exclude|except|cannot|can't|don't|no)\b",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z0-9']+", re.IGNORECASE)

# PII and transactional mutation detectors (never read/write cache)
_EMAIL_RE = re.compile(r"\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b", re.IGNORECASE)
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")
_API_KEY_RE = re.compile(r"\b(?:sk|pk|ghp|xoxb)-[a-zA-Z0-9_\-]{12,}\b")
_PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
_MUTATION_RE = re.compile(
    r"\b(wire transfer|charge card|charge my card|reset password|rotate api key|"
    r"delete account permanently|transfer funds|issue live refund now|approve payout now)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractedSignature:
    tenant_id: str
    kb_version: int
    entity_sig: list[str]
    temporal_sig: list[str]
    action_sig: str


def normalize_query(text: str) -> str:
    """Normalize query casing, spacing, and trailing punctuation for exact hashing."""
    collapsed = _WS_RE.sub(" ", text.strip().lower())
    return _TRAILING_PUNCT_RE.sub("", collapsed).strip()


def compute_query_hash(tenant_id: str, kb_version: int, query_norm: str) -> str:
    """Compute SHA-256 key for L1 Exact Query Cache."""
    payload = f"{tenant_id.strip().lower()}:{kb_version}:{query_norm}".encode()
    return hashlib.sha256(payload).hexdigest()


def compute_embedding_hash(model_id: str, text_norm: str) -> str:
    """Compute SHA-256 key for L3 Embedding Cache."""
    payload = f"{model_id}:{text_norm}".encode()
    return hashlib.sha256(payload).hexdigest()


def _canonical_unit(unit: str) -> str:
    u = unit.upper()
    if u.endswith("S") and u not in ("YEARS", "DAYS", "HOURS", "MONTHS", "MINUTES", "MINS", "SEATS", "USERS", "REQUESTS", "CALLS"):
        return u
    mapping = {
        "SEATS": "SEAT",
        "USERS": "USER",
        "DAYS": "DAY",
        "HOURS": "HOUR",
        "MINS": "MIN",
        "MINUTES": "MIN",
        "MONTHS": "MONTH",
        "YEARS": "YEAR",
        "REQUESTS": "REQ",
        "REQUEST": "REQ",
        "CALLS": "CALL",
    }
    return mapping.get(u, u)


def extract_numeric_entities(text: str) -> list[str]:
    """Extract normalized IDs, SKUs, dollar figures, percentages, and numeric quantities."""
    found: set[str] = set()
    for match in _PREFIXED_ID_RE.findall(text):
        cleaned = re.sub(r"[\s_#]+", "-", match.upper().strip()).strip("-")
        cleaned = re.sub(r"-+", "-", cleaned)
        found.add(cleaned)
    for match in _HASH_TOKEN_RE.findall(text):
        token = match.lstrip("#").upper()
        if not any(token in existing for existing in found):
            found.add(f"ID-{token}")
    for match in _MONEY_RE.findall(text):
        found.add(match.replace(",", "").upper())
    for match in _PERCENT_RE.findall(text):
        found.add(match.upper())
    for num, unit, port_kw, port_num in _UNIT_NUMBER_RE.findall(text):
        if port_kw and port_num:
            found.add(f"PORT-{port_num}")
        elif num and unit:
            found.add(f"{num}-{_canonical_unit(unit)}")
    return sorted(found)


def extract_temporal_tokens(text: str) -> list[str]:
    """Extract explicit ISO dates, years, quarters, and month-year markers."""
    found: set[str] = set()
    for iso in _ISO_DATE_RE.findall(text):
        found.add(f"DATE:{iso}")
    for month, year in _MONTH_YEAR_RE.findall(text):
        found.add(f"MY:{month[:3].upper()}-{year}")
    for year in _YEAR_RE.findall(text):
        found.add(f"YR:{year}")
    for quarter in _QUARTER_RE.findall(text):
        found.add(f"Q:{quarter.upper()}")
    return sorted(found)


def _is_negated_locally(text: str, start: int, end: int) -> bool:
    """Check whether a negation token modifies the matched action verb locally."""
    clause_before = text[:start]
    # Stop at the nearest clause boundary (comma, semicolon, period, or coordinating contrast)
    for sep in (",", ";", ".", " but ", " while "):
        pos = clause_before.lower().rfind(sep)
        if pos != -1:
            clause_before = clause_before[pos + len(sep) :]
    words_before = _WORD_RE.findall(clause_before)[-4:]
    if any(_NEGATION_RE.fullmatch(w) for w in words_before):
        return True
    # Also catch immediate trailing negation like "access without MFA"
    after_words = _WORD_RE.findall(text[end:])[:2]
    return any(w.lower() in ("without", "not", "never") for w in after_words)


def extract_action_signature(text: str) -> str:
    """Extract canonical action verb plus local negation polarity."""
    for action_name, pattern in _ACTION_PATTERNS:
        match = pattern.search(text)
        if match:
            polarity = "neg" if _is_negated_locally(text, match.start(), match.end()) else "pos"
            return f"{action_name}:{polarity}"
    polarity = "neg" if _NEGATION_RE.search(text) else "pos"
    return f"general:{polarity}"


def extract_signature(text: str, tenant_id: str, kb_version: int) -> ExtractedSignature:
    """Build complete hard-slot signature used by Guarded semantic lookup."""
    return ExtractedSignature(
        tenant_id=tenant_id.strip().lower(),
        kb_version=kb_version,
        entity_sig=extract_numeric_entities(text),
        temporal_sig=extract_temporal_tokens(text),
        action_sig=extract_action_signature(text),
    )


def detect_sensitive_no_cache(text: str) -> tuple[bool, str | None]:
    """Return (True, reason) when a query contains unredacted PII or write mutations."""
    if _API_KEY_RE.search(text):
        return True, "api_key_detected"
    if _CARD_RE.search(text):
        return True, "payment_card_detected"
    if _SSN_RE.search(text):
        return True, "national_id_detected"
    if _EMAIL_RE.search(text):
        return True, "email_pii_detected"
    if _PHONE_RE.search(text):
        return True, "phone_pii_detected"
    if _MUTATION_RE.search(text):
        return True, "transactional_mutation"
    return False, None


def compare_signatures(
    req_sig: ExtractedSignature,
    entry_tenant_id: str,
    entry_kb_version: int,
    entry_entity_sig: list[str],
    entry_temporal_sig: list[str],
    entry_action_sig: str,
    is_expired: bool,
) -> list[str]:
    """Return every hard-slot or validity mismatch between request and cached entry."""
    mismatches: list[str] = []
    if is_expired:
        mismatches.append("ttl_expired")
    if req_sig.tenant_id != entry_tenant_id.strip().lower():
        mismatches.append("tenant_mismatch")
    if req_sig.kb_version != entry_kb_version:
        mismatches.append("kb_version_mismatch")
    if sorted(req_sig.entity_sig) != sorted(entry_entity_sig):
        mismatches.append("entity_mismatch")
    if sorted(req_sig.temporal_sig) != sorted(entry_temporal_sig):
        mismatches.append("temporal_mismatch")
    if req_sig.action_sig != entry_action_sig:
        mismatches.append("action_mismatch")
    return mismatches
