"""Fail-closed deterministic PII masker before any frontier LLM call.

Inspired by production Indian accounting privacy patterns: PANs, GSTINs,
phone numbers, labelled bank accounts, and known party names are replaced with typed
placeholders before any cloud generative call, then deterministically unmasked
locally.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", re.IGNORECASE)
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?:\+91[\-\s]?|(?<!\d))[6-9]\d{4}[ -]?\d{5}(?!\d)")
BANK_RE = re.compile(r"\b(?:a/c|account|acct)\s*(?:no\.?|number)?\s*[:#-]?\s*\d(?:[ -]?\d){7,19}\b", re.I)
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")


@dataclass
class MaskResult:
    masked_text: str
    mapping: dict[str, str] = field(default_factory=dict)
    redacted_count: int = 0
    passed_fail_closed_check: bool = True


def mask_sensitive_text(text: str, known_names: list[str] | None = None) -> MaskResult:
    mapping: dict[str, str] = {}
    counters = {"BANK": 0, "IFSC": 0, "GSTIN": 0, "PAN": 0, "PHONE": 0, "EMAIL": 0, "PARTY": 0}
    masked = text

    def _sub(pattern: re.Pattern[str], tag: str, s: str) -> str:
        def repl(m: re.Match[str]) -> str:
            val = m.group(0)
            for k, v in mapping.items():
                if v == val:
                    return k
            counters[tag] += 1
            token = f"<{tag}_{counters[tag]}>"
            mapping[token] = val
            return token

        return pattern.sub(repl, s)

    masked = _sub(GSTIN_RE, "GSTIN", masked)
    masked = _sub(PAN_RE, "PAN", masked)
    masked = _sub(BANK_RE, "BANK", masked)
    masked = _sub(IFSC_RE, "IFSC", masked)
    masked = _sub(PHONE_RE, "PHONE", masked)
    masked = _sub(EMAIL_RE, "EMAIL", masked)

    if known_names:
        for name in sorted(set(known_names), key=len, reverse=True):
            cleaned = name.strip()
            if len(cleaned) < 4:
                continue
            pat = re.compile(re.escape(cleaned), re.IGNORECASE)
            if pat.search(masked):
                counters["PARTY"] += 1
                token = f"<PARTY_{counters['PARTY']}>"
                mapping[token] = cleaned
                masked = pat.sub(token, masked)

    # Fail-closed check: no raw PAN, GSTIN, phone, or email may survive
    leaked = any(
        rx.search(masked) for rx in (GSTIN_RE, PAN_RE, PHONE_RE, EMAIL_RE, BANK_RE, IFSC_RE)
    )
    return MaskResult(
        masked_text=masked,
        mapping=mapping,
        redacted_count=len(mapping),
        passed_fail_closed_check=not leaked,
    )


def unmask_text(text: str, mapping: dict[str, str]) -> str:
    out = text
    for token, original in mapping.items():
        out = out.replace(token, original)
    return out
