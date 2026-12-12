"""Owner corrections are deterministic and never trigger model calls or dispatch."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .engine import (
    JobWorkLedgerDB,
    build_settlement_legs,
    check_section_143,
    compute_mass_balance,
    compute_tax_and_tds,
    pricing_warnings,
)
from .learning import field_hints
from .models import ResolutionResult, SettlementProposal


class Correction(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )

    revision: int = Field(ge=0)
    challan_no: str = Field(min_length=1, max_length=80)
    confirm_karigar_change: bool = False
    reason: str = Field(min_length=3, max_length=300)
    finished_qty: float | None = Field(default=None, gt=0, le=1e9)
    finished_weight_kg: float | None = Field(default=None, gt=0, le=1e9)
    scrap_weight_kg: float = Field(default=0, ge=0, le=1e9)
    labour_rate_per_unit: float | None = Field(default=None, gt=0, le=1e9)
    claimed_labour_total: float | None = Field(default=None, gt=0, le=1e12)
    gst_rate: float | None = Field(default=None, ge=0, le=100)
    return_scope: Literal["partial", "full"] = "partial"


def _matched(key: str, label: str) -> ResolutionResult:
    return ResolutionResult(
        status="MATCHED",
        matched_id=key,
        matched_label=label,
        reason="Selected by reviewer",
        confidence=1,
        margin=1,
    )


def recalculate(
    db: JobWorkLedgerDB, p: SettlementProposal, edit: Correction
) -> SettlementProposal:
    if p.revision != edit.revision or p.decision not in (
        "HELD_BY_RULE",
        "NEEDS_CLARIFICATION",
        "AWAITING_APPROVAL",
    ):
        raise ValueError("Proposal changed or closed. Refresh before editing.")
    if any(g and not g.safe for g in (p.input_guard_verdict, p.guard_verdict)):
        raise ValueError("A blocked guard verdict cannot be cleared by editing fields.")
    ch = db.get_challan(edit.challan_no)
    if not ch or ch.status == "CLOSED" or ch.remaining_raw_kg <= 0:
        raise ValueError("Choose an open challan.")
    if (
        p.karigar_resolution
        and p.karigar_resolution.status == "MATCHED"
        and ch.karigar_id != p.karigar_resolution.matched_id
        and not edit.confirm_karigar_change
    ):
        raise ValueError("Challan belongs to another karigar.")
    k = db.get_karigar(ch.karigar_id)
    bom = db.get_bom(ch.bom_id)
    if not k or not bom:
        raise ValueError("Missing karigar or BOM.")
    changes = edit.model_dump(
        exclude={"reason", "revision", "challan_no", "confirm_karigar_change"}, exclude_unset=True
    )
    ext = p.extracted.model_copy(update=changes)
    if not ext.finished_qty and not ext.finished_weight_kg:
        raise ValueError("Provide a finished quantity or weight.")
    mb = compute_mass_balance(ch, bom, ext)
    tax = compute_tax_and_tds(k, bom, ext)
    section = check_section_143(ch)
    if tax.taxable_labour_inr <= 0:
        raise ValueError("Provide a positive bill total or a quantity and rate.")
    p.review_history.append(
        {
            "at": datetime.now(timezone.utc).isoformat(),
            "reason": edit.reason,
            "previous_decision": p.decision,
            "previous_karigar": p.karigar_resolution.matched_id if p.karigar_resolution else None,
            "karigar": k.id,
            "revision": p.revision,
            "previous_challan": p.challan_resolution.matched_id
            if p.challan_resolution
            else None,
            "challan": ch.challan_no,
            "changes": {
                key: {"before": getattr(p.extracted, key), "after": val}
                for key, val in changes.items()
                if getattr(p.extracted, key) != val
            },
        }
    )
    p.extracted = ext
    p.karigar_resolution = _matched(k.id, k.legal_name)
    p.challan_resolution = _matched(ch.challan_no, ch.lot_label)
    p.tax_tds, p.mass_balance, p.section_143 = tax, mb, section
    p.proposed_legs = build_settlement_legs(k, tax)
    p.pricing_warnings = pricing_warnings(ext, bom)
    p.review_hints = field_hints(db, ch, ext)
    p.pricing_confirmed = False
    p.decision = (
        "AWAITING_APPROVAL"
        if (mb.reconciled and mb.within_tolerance and section.status != "BREACHED")
        else "HELD_BY_RULE"
    )
    p.decision_reasons = [mb.explanation, section.note, tax.tds_reason]
    # The previous draft references stale amounts. Keep its trace for audit only.
    p.reply_text = ""
    p.guard_verdict = None
    return db.update_review(p)
