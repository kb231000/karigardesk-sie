from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class Karigar(BaseModel):
    id: str
    legal_name: str
    aliases: list[str] = Field(default_factory=list)
    trade_specialty: str
    phone: str
    language: Literal["en", "hi", "hinglish", "mr", "gu"] = "hi"
    pan: str | None = None
    gstin: str | None = None
    state_code: str = "27"  # 27 = Maharashtra, 24 = Gujarat
    gst_registered: bool = True
    fy_start_year: int | None = None
    fy_paid_before_inr: float = 0.0  # Cumulative FY job-work payments already made


class BOMRecipe(BaseModel):
    id: str
    name: str
    raw_material_name: str
    raw_unit: str = "kg"
    raw_rate_per_kg: float
    finished_item_name: str
    finished_unit: str = "pcs"
    finished_kg_per_unit: float
    raw_kg_per_unit: float
    allowed_loss_pct: float = 4.0
    sac_code: str = "9988"
    default_gst_rate: float = 5.0
    default_labour_rate: float = 45.0


class JobWorkChallan(BaseModel):
    challan_no: str
    karigar_id: str
    bom_id: str
    lot_label: str
    issue_date: str  # YYYY-MM-DD
    issued_raw_kg: float
    settled_raw_kg: float = 0.0
    status: Literal["OPEN", "PARTIAL", "CLOSED"] = "OPEN"

    @property
    def remaining_raw_kg(self) -> float:
        return round(self.issued_raw_kg - self.settled_raw_kg, 3)


class ExtractedSettlement(BaseModel):
    raw_text: str
    detected_language: str = "hinglish"
    intent: str = "return_settlement"
    karigar_mention: str | None = None
    challan_or_lot_mention: str | None = None
    finished_qty: float | None = None
    finished_unit: str | None = None
    finished_weight_kg: float | None = None
    scrap_weight_kg: float = 0.0
    labour_rate_per_unit: float | None = None
    claimed_labour_total: float | None = None
    gst_rate: float | None = None
    sac_code: str | None = None
    bill_number: str | None = None
    return_scope: Literal["partial", "full"] = "partial"
    supplier_pan: str | None = None
    supplier_gstin: str | None = None
    notes: str | None = None


class MatchCandidate(BaseModel):
    id: str
    label: str
    embed_score: float
    sparse_score: float = 0.0
    rerank_score: float
    fuzzy_score: float
    combined_score: float


class ResolutionResult(BaseModel):
    status: Literal["MATCHED", "AMBIGUOUS", "UNMATCHED"]
    matched_id: str | None = None
    matched_label: str | None = None
    confidence: float = 0.0
    margin: float = 0.0
    reason: str
    candidates: list[MatchCandidate] = Field(default_factory=list)


class MassBalanceAudit(BaseModel):
    return_scope: Literal["partial", "full"]
    raw_accounted_kg: float
    finished_weight_kg: float
    scrap_weight_kg: float
    process_loss_kg: float
    loss_pct: float
    allowed_loss_pct: float
    excess_shrinkage_kg: float
    material_exposure_inr: float
    within_tolerance: bool
    reconciled: bool
    explanation: str


class TaxAndTdsCalculation(BaseModel):
    taxable_labour_inr: float
    gst_rate_pct: float
    supply_type: Literal["INTRA_STATE", "INTER_STATE", "UNREGISTERED"]
    cgst_inr: float
    sgst_inr: float
    igst_inr: float
    gross_bill_inr: float
    round_off_inr: float
    tds_section: str
    tds_rate_pct: float
    tds_amount_inr: float
    tds_reason: str
    net_payable_inr: float


class Section143Check(BaseModel):
    issue_date: str
    as_of_date: str
    days_elapsed: int
    days_remaining: int
    status: Literal["OK", "EXPIRING_SOON", "BREACHED"]
    note: str


class JournalLeg(BaseModel):
    account: str
    debit_inr: float = 0.0
    credit_inr: float = 0.0


class GuardVerdict(BaseModel):
    model: str
    safe: bool
    label: str
    raw_output: str


class SIETelemetryStep(BaseModel):
    stage: str
    model: str
    latency_ms: int
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class SettlementProposal(BaseModel):
    proposal_id: str
    input_format: Literal["voice", "photo", "pdf", "text"]
    source_name: str
    content_sha256: str
    decision: Literal[
        "AWAITING_APPROVAL",
        "NEEDS_CLARIFICATION",
        "HELD_BY_RULE",
        "BLOCKED_NEVER_OP",
        "DUPLICATE_IGNORED",
        "APPROVED_AND_POSTED",
        "REJECTED",
    ]
    decision_reasons: list[str] = Field(default_factory=list)
    extracted: ExtractedSettlement
    karigar_resolution: ResolutionResult | None = None
    challan_resolution: ResolutionResult | None = None
    mass_balance: MassBalanceAudit | None = None
    tax_tds: TaxAndTdsCalculation | None = None
    section_143: Section143Check | None = None
    proposed_legs: list[JournalLeg] = Field(default_factory=list)
    reply_language: str = "hinglish"
    reply_text: str = ""
    input_guard_verdict: GuardVerdict | None = None
    guard_verdict: GuardVerdict | None = None
    pii_mask_audit: dict[str, Any] = Field(default_factory=dict)
    sie_trace: list[SIETelemetryStep] = Field(default_factory=list)
    posted_voucher_no: str | None = None
    trial_balance_proof: dict[str, Any] | None = None
    tally_xml: str | None = None

    revision: int = 0
    review_history: list[dict[str, Any]] = Field(default_factory=list)
    review_hints: list[str] = Field(default_factory=list)
    pricing_confirmed: bool = False
    pricing_warnings: list[str] = Field(default_factory=list)
