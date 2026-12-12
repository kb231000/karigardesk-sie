"""Local, voucher-backed correction history. Never reuse an old amount as a new bill."""

from __future__ import annotations

import hashlib
import sqlite3
import unicodedata
from contextlib import closing
from typing import TYPE_CHECKING

from .models import (
    ExtractedSettlement,
    JobWorkChallan,
    ResolutionResult,
    SettlementProposal,
)

if TYPE_CHECKING:
    from .engine import JobWorkLedgerDB


FIELDS = {
    "finished_qty": "finished quantity",
    "finished_weight_kg": "finished weight",
    "scrap_weight_kg": "scrap weight",
    "labour_rate_per_unit": "labour rate",
    "claimed_labour_total": "bill total",
    "gst_rate": "GST rate",
    "return_scope": "return scope",
}


def _key(value: str | None) -> str | None:
    # Keep Indic vowel marks and digits. Do not duplicate raw names or OCR in the table.
    text = unicodedata.normalize("NFKC", value or "").casefold()
    compact = "".join(c for c in text if unicodedata.category(c)[0] in "LMN")
    if len(compact) < 3 or compact in {
        "unknown",
        "none",
        "null",
        "missing",
        "notprovided",
    }:
        return None
    return hashlib.sha256(compact.encode()).hexdigest()


def _value(value) -> str:
    if value is None:
        return "missing"
    return str(float(value)) if isinstance(value, (float, int)) else str(value)


def remember_approved(
    conn: sqlite3.Connection,
    proposal: SettlementProposal,
    challan: JobWorkChallan,
    voucher: str,
) -> None:
    """Run inside the posting transaction, comparing the first reading to the final edit."""
    if not proposal.review_history:
        return
    first = proposal.review_history[0]
    ext = proposal.extracted
    party = challan.karigar_id
    rows = []
    if "previous_karigar" in first and first["previous_karigar"] != party:
        rows.append(("karigar", "", _key(ext.karigar_mention), party))
    if first.get("previous_challan") != challan.challan_no:
        rows.append(
            ("challan", party, _key(ext.challan_or_lot_mention), challan.challan_no)
        )
    originals = {}
    for entry in proposal.review_history:
        for field, edit in entry.get("changes", {}).items():
            if field in FIELDS:
                originals.setdefault(field, edit["before"])
    for field, original in originals.items():
        final = getattr(ext, field)
        if original != final:
            rows.append(
                (field, f"{party}/{challan.bom_id}", _value(original), _value(final))
            )
    conn.executemany(
        """INSERT INTO learned_corrections (kind, scope, observed, corrected, voucher_no)
           VALUES (?, ?, ?, ?, ?)""",
        [(*row, voucher) for row in rows if row[2] is not None],
    )


def check_match(
    db: JobWorkLedgerDB,
    kind: str,
    scope: str,
    mention: str | None,
    choices: dict[str, str],
    result: ResolutionResult,
    hints: list[str],
) -> ResolutionResult:
    """Keep the model's uncertainty gate. Only suggest targets still valid in this book."""
    key = _key(mention)
    if not key:
        return result
    with closing(db._connect()) as conn:
        hits = conn.execute(
            """SELECT DISTINCT corrected FROM learned_corrections
               WHERE kind=? AND scope=? AND observed=? ORDER BY corrected""",
            (kind, scope, key),
        )
        valid = [r[0] for r in hits if r[0] in choices]
    if not valid:
        return result
    if len(valid) == 1:
        target = valid[0]
        hints.append(
            f"Past owner correction for this {kind} reference: {choices[target]}."
        )
        if result.status != "MATCHED" or result.matched_id == target:
            return result
        reason = f"The proposed {kind} conflicts with an approved correction. Confirm the match."
    else:
        reason = f"Past approvals link this reference to multiple {kind} records. Confirm the match."
        hints.append(reason)
    # Even a confident model cannot silently override conflicting owner evidence.
    return result.model_copy(
        update={
            "status": "AMBIGUOUS",
            "matched_id": None,
            "matched_label": None,
            "reason": reason,
        }
    )


def field_hints(
    db: JobWorkLedgerDB, challan: JobWorkChallan, ext: ExtractedSettlement
) -> list[str]:
    scope = f"{challan.karigar_id}/{challan.bom_id}"
    hints = []
    with closing(db._connect()) as conn:
        for field, label in FIELDS.items():
            row = conn.execute(
                """SELECT COUNT(DISTINCT corrected), MIN(corrected) FROM learned_corrections
                   WHERE kind=? AND scope=? AND observed=?""",
                (field, scope, _value(getattr(ext, field))),
            ).fetchone()
            if row[0]:
                detail = f" to {row[1]}" if row[0] == 1 and row[1] != "missing" else ""
                hints.append(
                    f"Recheck {label}. The owner previously corrected this reading{detail} "
                    "for this karigar and job type. Verify against today's source."
                )
    return hints


def recent_corrections(db: JobWorkLedgerDB) -> list[dict[str, str]]:
    """Show the most recent 50 rules and their source vouchers without exposing lookup hashes."""
    with closing(db._connect()) as conn:
        rows = conn.execute(
            """SELECT c.kind, c.observed, c.corrected, c.voucher_no, v.proposal_id, v.karigar_id
               FROM learned_corrections c JOIN vouchers v USING(voucher_no)
               ORDER BY c.rowid DESC LIMIT 50"""
        ).fetchall()
    return [
        {
            "field": FIELDS.get(row["kind"], row["kind"]).capitalize(),
            "original": "Name reference"
            if row["kind"] == "karigar"
            else "Lot reference"
            if row["kind"] == "challan"
            else row["observed"],
            "approved": row["corrected"],
            "voucher": row["voucher_no"],
            "proposal": row["proposal_id"],
            "karigar": row["karigar_id"],
        }
        for row in rows
    ]
