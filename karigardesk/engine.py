"""Deterministic Indian Job-Work Accounting, Mass-Balance, GST & TDS Engine.

Architectural invariant: LLMs NEVER perform arithmetic, GST computation, TDS
threshold checks, or ledger balancing. Every financial and stock calculation
executes deterministically here in exact paise / Decimal math and is verified
by `trial_balance()` (`balanced == True`) and physical mass-balance invariants.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from .learning import remember_approved
from .models import (
    BOMRecipe,
    ExtractedSettlement,
    JobWorkChallan,
    JournalLeg,
    Karigar,
    MassBalanceAudit,
    Section143Check,
    SettlementProposal,
    TaxAndTdsCalculation,
)

PRINCIPAL_COMPANY = {
    "name": "Navbharat Precision & Textiles Pvt Ltd",
    "gstin": "27AABCN4821K1Z5",
    "state_code": "27",  # Maharashtra
    "state_name": "Maharashtra",
}

TDS_SINGLE_THRESHOLD = Decimal("30000.00")
TDS_FY_AGGREGATE_THRESHOLD = Decimal("100000.00")
SECTION_143_INPUT_DAYS = 365
SECTION_143_WARN_DAYS = 330


def financial_year_start(today: date) -> int:
    return today.year - int(today.month < 4)


def _d(val: float | int | str | Decimal) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _paise(val: Decimal | float) -> int:
    return int((_d(val) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def compute_sha256(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def compute_mass_balance(
    challan: JobWorkChallan,
    bom: BOMRecipe,
    extracted: ExtractedSettlement,
) -> MassBalanceAudit:
    """Reconcile issued raw material vs finished goods + scrap + process loss."""
    scope = extracted.return_scope
    scrap_kg = round(max(0.0, float(extracted.scrap_weight_kg or 0.0)), 3)

    if extracted.finished_weight_kg is not None and extracted.finished_weight_kg > 0:
        fg_kg = round(float(extracted.finished_weight_kg), 3)
    elif extracted.finished_qty is not None and extracted.finished_qty > 0:
        fg_kg = round(float(extracted.finished_qty) * bom.finished_kg_per_unit, 3)
    else:
        fg_kg = 0.0

    if scope == "full":
        raw_accounted = round(challan.remaining_raw_kg, 3)
        process_loss_kg = round(raw_accounted - (fg_kg + scrap_kg), 3)
    else:
        # Partial return: raw input consumed for returned units from BOM standard
        if extracted.finished_qty and extracted.finished_qty > 0:
            std_raw = round(float(extracted.finished_qty) * bom.raw_kg_per_unit, 3)
            # If finished + scrap already exceeds standard raw, account actual sum
            raw_accounted = round(min(challan.remaining_raw_kg, max(std_raw, fg_kg + scrap_kg)), 3)
        else:
            raw_accounted = round(min(challan.remaining_raw_kg, fg_kg + scrap_kg), 3)
        process_loss_kg = round(raw_accounted - (fg_kg + scrap_kg), 3)

    if raw_accounted <= 0:
        return MassBalanceAudit(
            return_scope=scope,
            raw_accounted_kg=0.0,
            finished_weight_kg=fg_kg,
            scrap_weight_kg=scrap_kg,
            process_loss_kg=0.0,
            loss_pct=0.0,
            allowed_loss_pct=bom.allowed_loss_pct,
            excess_shrinkage_kg=0.0,
            material_exposure_inr=0.0,
            within_tolerance=False,
            reconciled=False,
            explanation="No open raw material balance or zero finished quantity reported.",
        )

    loss_pct = round((process_loss_kg / raw_accounted) * 100.0, 2)
    allowed_loss_kg = round(raw_accounted * (bom.allowed_loss_pct / 100.0), 3)
    excess_shrinkage_kg = round(max(0.0, process_loss_kg - allowed_loss_kg), 3)
    material_exposure_inr = float(_d(excess_shrinkage_kg * bom.raw_rate_per_kg))

    # Guard against impossible negative process loss (karigar claiming more weight than issued)
    if (extracted.scrap_weight_kg < 0 or fg_kg <= 0
            or (extracted.finished_qty is not None and extracted.finished_qty <= 0)
            or (extracted.finished_weight_kg is not None and extracted.finished_weight_kg <= 0)):
        within = False
        explanation = "Verify finished quantities and scrap. Finished goods must be positive and scrap non-negative."
    elif process_loss_kg < 0:
        within = False
        explanation = (
            f"Reported return ({fg_kg} kg FG + {scrap_kg} kg scrap) exceeds open raw material "
            f"({raw_accounted} kg) by {abs(process_loss_kg):.2f} kg."
        )
    elif excess_shrinkage_kg > 0.05:
        within = False
        explanation = (
            f"Process loss is {loss_pct:.2f}% ({process_loss_kg:.2f} kg) vs allowed BOM norm "
            f"{bom.allowed_loss_pct:.1f}% ({allowed_loss_kg:.2f} kg). Excess unexplained shrinkage: "
            f"{excess_shrinkage_kg:.2f} kg (material exposure Rs {material_exposure_inr:,.2f})."
        )
    else:
        within = True
        explanation = (
            f"Mass-balance OK: {raw_accounted:.2f} kg raw = {fg_kg:.2f} kg FG + "
            f"{scrap_kg:.2f} kg scrap + {process_loss_kg:.2f} kg process loss "
            f"({loss_pct:.2f}% <= {bom.allowed_loss_pct:.1f}% norm)."
        )

    reconciled = process_loss_kg >= 0 and abs(raw_accounted - (fg_kg + scrap_kg + process_loss_kg)) < 0.01
    return MassBalanceAudit(
        return_scope=scope,
        raw_accounted_kg=raw_accounted,
        finished_weight_kg=fg_kg,
        scrap_weight_kg=scrap_kg,
        process_loss_kg=process_loss_kg,
        loss_pct=loss_pct,
        allowed_loss_pct=bom.allowed_loss_pct,
        excess_shrinkage_kg=excess_shrinkage_kg,
        material_exposure_inr=material_exposure_inr,
        within_tolerance=within,
        reconciled=reconciled,
        explanation=explanation,
    )


def pricing_warnings(extracted: ExtractedSettlement, bom: BOMRecipe) -> list[str]:
    warnings = []
    rate = extracted.labour_rate_per_unit
    total = extracted.claimed_labour_total
    if not total and not rate:
        warnings.append(f"Rate missing. Confirm BOM default of INR {bom.default_labour_rate:,.2f} per unit.")
    if rate and _d(rate) != _d(bom.default_labour_rate):
        warnings.append(f"Rate differs from BOM default of INR {bom.default_labour_rate:,.2f}.")
    if total and extracted.finished_qty:
        expected = _d(Decimal(str(extracted.finished_qty)) * Decimal(str(rate or bom.default_labour_rate)))
        if abs(_d(total) - expected) > Decimal("0.50"):
            warnings.append(f"Bill total differs from quantity × rate (INR {expected:,.2f}). The bill total takes precedence.")
    if extracted.gst_rate is not None and extracted.gst_rate != bom.default_gst_rate:
        warnings.append(f"GST rate differs from BOM default of {bom.default_gst_rate}%.")
    return warnings


def compute_tax_and_tds(
    karigar: Karigar,
    bom: BOMRecipe,
    extracted: ExtractedSettlement,
) -> TaxAndTdsCalculation:
    """Compute GST split (CGST/SGST vs IGST) and TDS u/s 194C / 206AA in exact paise."""
    if extracted.claimed_labour_total and extracted.claimed_labour_total > 0:
        taxable = _d(extracted.claimed_labour_total)
    else:
        qty = Decimal(str(extracted.finished_qty or 0))
        rate = Decimal(str(extracted.labour_rate_per_unit or bom.default_labour_rate))
        taxable = _d(qty * rate)

    # GST split based on registration & state code
    gst_rate = Decimal(str(extracted.gst_rate if extracted.gst_rate is not None else bom.default_gst_rate))
    supplier_gstin = extracted.supplier_gstin or karigar.gstin
    supplier_state = supplier_gstin[:2] if supplier_gstin and len(supplier_gstin) >= 2 else karigar.state_code

    if not karigar.gst_registered and not supplier_gstin:
        supply_type = "UNREGISTERED"
        gst_rate = Decimal("0.00")
        cgst = sgst = igst = Decimal("0.00")
    elif supplier_state == PRINCIPAL_COMPANY["state_code"]:
        supply_type = "INTRA_STATE"
        half_rate = gst_rate / Decimal("2")
        cgst = _d(taxable * half_rate / Decimal("100"))
        sgst = _d(taxable * half_rate / Decimal("100"))
        igst = Decimal("0.00")
    else:
        supply_type = "INTER_STATE"
        cgst = sgst = Decimal("0.00")
        igst = _d(taxable * gst_rate / Decimal("100"))

    raw_gross = taxable + cgst + sgst + igst
    rounded_gross = raw_gross.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
    round_off = _d(rounded_gross - raw_gross)
    gross_bill = rounded_gross

    # TDS u/s 194C (Job-work contract):
    # Triggered when single payment > Rs 30,000 OR cumulative FY payments > Rs 1,00,000
    fy = financial_year_start(date.today())
    fy_before = _d(karigar.fy_paid_before_inr if karigar.fy_start_year in (None, fy) else 0)
    fy_after = fy_before + taxable
    tds_triggered = taxable > TDS_SINGLE_THRESHOLD or fy_after > TDS_FY_AGGREGATE_THRESHOLD

    pan = (extracted.supplier_pan or karigar.pan or "").strip().upper()
    if not tds_triggered:
        tds_section = "194C (Below Threshold)"
        tds_rate = Decimal("0.00")
        tds_amount = Decimal("0.00")
        tds_reason = (
            f"No TDS: bill Rs {taxable:,.2f} <= Rs 30,000 and FY aggregate Rs {fy_after:,.2f} <= Rs 1,00,000."
        )
    elif len(pan) != 10:
        tds_section = "206AA (No Valid PAN)"
        tds_rate = Decimal("20.00")
        tds_amount = _d(taxable * tds_rate / Decimal("100"))
        tds_reason = (
            f"PAN missing/invalid on karigar master & bill while FY aggregate Rs {fy_after:,.2f} > Rs 1,00,000 -> "
            f"mandatory 20% TDS u/s 206AA on taxable labour Rs {taxable:,.2f}."
        )
    else:
        entity_char = pan[3]
        if entity_char in ("P", "H"):
            tds_section = "194C (Individual/HUF)"
            tds_rate = Decimal("1.00")
            entity_desc = "Individual/HUF (4th PAN char " + entity_char + ")"
        else:
            tds_section = "194C (Company/Firm)"
            tds_rate = Decimal("2.00")
            entity_desc = "Company/Firm (4th PAN char " + entity_char + ")"
        tds_amount = _d(taxable * tds_rate / Decimal("100"))
        trigger_why = (
            f"single bill Rs {taxable:,.2f} > Rs 30,000"
            if taxable > TDS_SINGLE_THRESHOLD
            else f"FY aggregate Rs {fy_after:,.2f} > Rs 1,00,000 (prior Rs {fy_before:,.2f})"
        )
        tds_reason = f"TDS {tds_rate:.0f}% u/s {tds_section} for {entity_desc}: {trigger_why}."

    net_payable = _d(gross_bill - tds_amount)
    return TaxAndTdsCalculation(
        taxable_labour_inr=float(taxable),
        gst_rate_pct=float(gst_rate),
        supply_type=supply_type,
        cgst_inr=float(cgst),
        sgst_inr=float(sgst),
        igst_inr=float(igst),
        gross_bill_inr=float(gross_bill),
        round_off_inr=float(round_off),
        tds_section=tds_section,
        tds_rate_pct=float(tds_rate),
        tds_amount_inr=float(tds_amount),
        tds_reason=tds_reason,
        net_payable_inr=float(net_payable),
    )


def check_section_143(challan: JobWorkChallan, as_of: date | None = None) -> Section143Check:
    """Check GST Section 143 1-year return clock for job-work inputs (ITC-04)."""
    today = as_of or date.today()
    issued = datetime.strptime(challan.issue_date, "%Y-%m-%d").date()
    elapsed = (today - issued).days
    remaining = SECTION_143_INPUT_DAYS - elapsed
    if elapsed > SECTION_143_INPUT_DAYS:
        status = "BREACHED"
        note = (
            f"GST Sec 143 BREACHED ({elapsed} days since {challan.issue_date} > 365 days). "
            f"Unreturned inputs become deemed supply with interest; escalate to CA."
        )
    elif elapsed >= SECTION_143_WARN_DAYS:
        status = "EXPIRING_SOON"
        note = (
            f"GST Sec 143 ALERT: {elapsed} days elapsed ({remaining} days left before 365-day ITC-04 deadline)."
        )
    else:
        status = "OK"
        note = f"Within GST Sec 143 window ({elapsed} days elapsed, {remaining} days remaining)."
    return Section143Check(
        issue_date=challan.issue_date,
        as_of_date=today.isoformat(),
        days_elapsed=elapsed,
        days_remaining=remaining,
        status=status,
        note=note,
    )


def build_settlement_legs(karigar: Karigar, tax: TaxAndTdsCalculation) -> list[JournalLeg]:
    """Construct balanced double-entry journal legs verified to exact paisa."""
    legs: list[JournalLeg] = [
        JournalLeg(account="Job-Work Processing Charges", debit_inr=tax.taxable_labour_inr),
    ]
    if tax.cgst_inr > 0:
        legs.append(JournalLeg(account="Input CGST", debit_inr=tax.cgst_inr))
    if tax.sgst_inr > 0:
        legs.append(JournalLeg(account="Input SGST", debit_inr=tax.sgst_inr))
    if tax.igst_inr > 0:
        legs.append(JournalLeg(account="Input IGST", debit_inr=tax.igst_inr))
    if tax.round_off_inr > 0:
        legs.append(JournalLeg(account="Round-Off", debit_inr=tax.round_off_inr))
    elif tax.round_off_inr < 0:
        legs.append(JournalLeg(account="Round-Off", credit_inr=abs(tax.round_off_inr)))
    if tax.tds_amount_inr > 0:
        tds_acct = (
            "TDS Payable u/s 206AA"
            if "206AA" in tax.tds_section
            else "TDS Payable u/s 194C"
        )
        legs.append(JournalLeg(account=tds_acct, credit_inr=tax.tds_amount_inr))
    legs.append(
        JournalLeg(
            account=f"Karigar Payable - {karigar.legal_name}",
            credit_inr=tax.net_payable_inr,
        )
    )

    dr_p = sum(_paise(leg.debit_inr) for leg in legs)
    cr_p = sum(_paise(leg.credit_inr) for leg in legs)
    if dr_p != cr_p:
        raise ValueError(f"Unbalanced journal legs: Dr={dr_p}p != Cr={cr_p}p")
    return legs


def export_tally_xml(
    voucher_no: str,
    voucher_date: str,
    karigar: Karigar,
    challan: JobWorkChallan,
    legs: list[JournalLeg],
    narration: str,
) -> str:
    """Emit a TallyPrime-compatible XML Voucher envelope (ISDEEMEDPOSITIVE convention)."""
    tally_date = voucher_date.replace("-", "")
    leg_xml = []
    for leg in legs:
        is_dr = leg.debit_inr > 0
        deemed = "Yes" if is_dr else "No"
        amt = f"-{leg.debit_inr:.2f}" if is_dr else f"{leg.credit_inr:.2f}"
        leg_xml.append(
            f"""          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>{xml_escape(leg.account)}</LEDGERNAME>
            <ISDEEMEDPOSITIVE>{deemed}</ISDEEMEDPOSITIVE>
            <AMOUNT>{amt}</AMOUNT>
          </ALLLEDGERENTRIES.LIST>"""
        )
    legs_block = "\n".join(leg_xml)
    return f"""<ENVELOPE>
  <HEADER>
    <TALLYREQUEST>Import Data</TALLYREQUEST>
  </HEADER>
  <BODY>
    <IMPORTDATA>
      <REQUESTDESC>
        <REPORTNAME>Vouchers</REPORTNAME>
      </REQUESTDESC>
      <REQUESTDATA>
        <TALLYMESSAGE xmlns:UDF="TallyUDF">
          <VOUCHER VCHTYPE="Journal" ACTION="Create">
            <DATE>{tally_date}</DATE>
            <VOUCHERTYPENAME>Job-Work Settlement</VOUCHERTYPENAME>
            <VOUCHERNUMBER>{xml_escape(voucher_no)}</VOUCHERNUMBER>
            <PARTYLEDGERNAME>{xml_escape(f"Karigar Payable - {karigar.legal_name}")}</PARTYLEDGERNAME>
            <REFERENCE>{xml_escape(challan.challan_no)}</REFERENCE>
            <NARRATION>{xml_escape(narration)}</NARRATION>
{legs_block}
          </VOUCHER>
        </TALLYMESSAGE>
      </REQUESTDATA>
    </IMPORTDATA>
  </BODY>
</ENVELOPE>"""


class JobWorkLedgerDB:
    """Atomic SQLite double-entry & stock-balance store with idempotency."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS karigars (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS boms (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS challans (
                    challan_no TEXT PRIMARY KEY,
                    karigar_id TEXT NOT NULL,
                    bom_id TEXT NOT NULL,
                    lot_label TEXT NOT NULL,
                    issue_date TEXT NOT NULL,
                    issued_raw_kg REAL NOT NULL,
                    settled_raw_kg REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'OPEN'
                );
                CREATE TABLE IF NOT EXISTS vouchers (
                    voucher_no TEXT PRIMARY KEY,
                    voucher_date TEXT NOT NULL,
                    proposal_id TEXT NOT NULL,
                    karigar_id TEXT NOT NULL,
                    challan_no TEXT NOT NULL,
                    narration TEXT NOT NULL,
                    tally_xml TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS voucher_per_proposal ON vouchers(proposal_id);
                CREATE TABLE IF NOT EXISTS learned_corrections (
                    kind TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    observed TEXT NOT NULL,
                    corrected TEXT NOT NULL,
                    voucher_no TEXT NOT NULL REFERENCES vouchers(voucher_no),
                    PRIMARY KEY (kind, scope, observed, voucher_no)
                );
                CREATE TABLE IF NOT EXISTS journal_legs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    voucher_no TEXT NOT NULL REFERENCES vouchers(voucher_no),
                    account TEXT NOT NULL,
                    debit_paise INTEGER NOT NULL DEFAULT 0,
                    credit_paise INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS stock_movements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    voucher_no TEXT NOT NULL REFERENCES vouchers(voucher_no),
                    challan_no TEXT NOT NULL,
                    bucket TEXT NOT NULL,
                    qty_kg REAL NOT NULL,
                    note TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS idempotency_keys (
                    content_sha256 TEXT PRIMARY KEY,
                    proposal_id TEXT NOT NULL,
                    voucher_no TEXT,
                    decision TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS proposals (
                    proposal_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def clear_all_data(self) -> None:
        conn = self._connect()
        try:
            with conn:
                for tbl in (
                    "learned_corrections",
                    "stock_movements",
                    "journal_legs",
                    "vouchers",
                    "idempotency_keys",
                    "proposals",
                    "challans",
                    "boms",
                    "karigars",
                ):
                    conn.execute(f"DELETE FROM {tbl}")
        finally:
            conn.close()

    def upsert_karigar(self, k: Karigar) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO karigars(id, payload_json) VALUES (?, ?)",
                (k.id, k.model_dump_json()),
            )

    def upsert_bom(self, b: BOMRecipe) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO boms(id, payload_json) VALUES (?, ?)",
                (b.id, b.model_dump_json()),
            )

    def upsert_challan(self, c: JobWorkChallan) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """INSERT OR REPLACE INTO challans
                (challan_no, karigar_id, bom_id, lot_label, issue_date, issued_raw_kg, settled_raw_kg, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    c.challan_no,
                    c.karigar_id,
                    c.bom_id,
                    c.lot_label,
                    c.issue_date,
                    c.issued_raw_kg,
                    c.settled_raw_kg,
                    c.status,
                ),
            )

    def list_karigars(self) -> list[Karigar]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute("SELECT payload_json FROM karigars ORDER BY id").fetchall()
        return [Karigar.model_validate_json(r["payload_json"]) for r in rows]

    def get_karigar(self, karigar_id: str) -> Karigar | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT payload_json FROM karigars WHERE id = ?", (karigar_id,)).fetchone()
        return Karigar.model_validate_json(row["payload_json"]) if row else None

    def get_bom(self, bom_id: str) -> BOMRecipe | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT payload_json FROM boms WHERE id = ?", (bom_id,)).fetchone()
        return BOMRecipe.model_validate_json(row["payload_json"]) if row else None

    def list_boms(self) -> list[BOMRecipe]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute("SELECT payload_json FROM boms ORDER BY id").fetchall()
        return [BOMRecipe.model_validate_json(r["payload_json"]) for r in rows]

    def list_challans(self, karigar_id: str | None = None, open_only: bool = False) -> list[JobWorkChallan]:
        q = "SELECT * FROM challans WHERE 1=1"
        params: list[Any] = []
        if karigar_id:
            q += " AND karigar_id = ?"
            params.append(karigar_id)
        if open_only:
            q += " AND status != 'CLOSED'"
        q += " ORDER BY challan_no"
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(q, params).fetchall()
        return [JobWorkChallan(**dict(r)) for r in rows]

    def get_challan(self, challan_no: str) -> JobWorkChallan | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM challans WHERE challan_no = ?", (challan_no,)).fetchone()
        return JobWorkChallan(**dict(row)) if row else None

    def check_duplicate(self, content_sha256: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM idempotency_keys WHERE content_sha256 = ?",
                (content_sha256,),
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _store(conn: sqlite3.Connection, proposal: SettlementProposal) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO proposals(proposal_id, payload_json, updated_at) VALUES (?, ?, ?)",
            (proposal.proposal_id, proposal.model_dump_json(), datetime.now(timezone.utc).isoformat()),
        )

    def save_proposal(self, proposal: SettlementProposal) -> None:
        """Register a new submission and claim its digest in the same transaction."""
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._load(conn, proposal.proposal_id):
                raise ValueError("Proposal already exists.")
            if proposal.decision in ("AWAITING_APPROVAL", "HELD_BY_RULE", "NEEDS_CLARIFICATION"):
                claimed = conn.execute(
                    "INSERT OR IGNORE INTO idempotency_keys VALUES (?, ?, NULL, ?, ?)",
                    (proposal.content_sha256, proposal.proposal_id, proposal.decision, datetime.now(timezone.utc).isoformat()),
                )
                if not claimed.rowcount:
                    proposal.decision = "DUPLICATE_IGNORED"
                    proposal.decision_reasons = ["Another submission already registered this document."]
                    proposal.reply_text = ""
            self._store(conn, proposal)

    @staticmethod
    def _load(conn: sqlite3.Connection, proposal_id: str) -> SettlementProposal | None:
        row = conn.execute("SELECT payload_json FROM proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
        return SettlementProposal.model_validate_json(row[0]) if row else None

    def update_review(self, proposal: SettlementProposal) -> SettlementProposal:
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self._load(conn, proposal.proposal_id)
            if not current or current.revision != proposal.revision or current.decision not in (
                "AWAITING_APPROVAL", "HELD_BY_RULE", "NEEDS_CLARIFICATION"
            ):
                raise ValueError("Proposal changed or closed. Refresh before reviewing.")
            if proposal.decision == "REJECTED":
                conn.execute("DELETE FROM idempotency_keys WHERE proposal_id=? AND voucher_no IS NULL",
                             (proposal.proposal_id,))
            else:
                conn.execute("UPDATE idempotency_keys SET decision=? WHERE proposal_id=?",
                             (proposal.decision, proposal.proposal_id))
            proposal.revision += 1
            self._store(conn, proposal)
            return proposal

    def get_proposal(self, proposal_id: str) -> SettlementProposal | None:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT payload_json FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
        return SettlementProposal.model_validate_json(row["payload_json"]) if row else None

    def list_proposals(self) -> list[SettlementProposal]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute("SELECT payload_json FROM proposals ORDER BY updated_at DESC").fetchall()
        return [SettlementProposal.model_validate_json(r["payload_json"]) for r in rows]

    def post_approved_settlement(
        self, proposal: SettlementProposal, *, confirm_pricing: bool = False
    ) -> SettlementProposal:
        """Serialize approvals and validate the persisted revision against current balances."""
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self._load(conn, proposal.proposal_id)
            if not current:
                raise ValueError("Save the proposal before posting.")
            if current.decision == "APPROVED_AND_POSTED":
                return current
            if current.revision != proposal.revision or current.decision != "AWAITING_APPROVAL":
                raise ValueError("Only the current awaiting-approval revision may be posted.")
            proposal = current
            if not (proposal.karigar_resolution and proposal.challan_resolution
                    and proposal.tax_tds and proposal.mass_balance):
                raise ValueError("Missing settlement data.")
            if any(g and not g.safe for g in (proposal.input_guard_verdict, proposal.guard_verdict)):
                raise ValueError("Guard review required.")
            if not proposal.mass_balance.within_tolerance or not proposal.mass_balance.reconciled:
                raise ValueError("Material balance is outside tolerance or unreconciled.")
            if proposal.section_143 and proposal.section_143.status == "BREACHED":
                raise ValueError("Challan requires compliance review.")
            key = conn.execute("SELECT * FROM idempotency_keys WHERE content_sha256=?",
                               (proposal.content_sha256,)).fetchone()
            if key and (key["proposal_id"] != proposal.proposal_id or key["voucher_no"]):
                raise ValueError("Document already registered or posted.")
            karigar = self.get_karigar(proposal.karigar_resolution.matched_id or "")
            challan = self.get_challan(proposal.challan_resolution.matched_id or "")
            if not karigar or not challan or challan.karigar_id != karigar.id or challan.status == "CLOSED":
                raise ValueError("No matching open challan.")
            bom = self.get_bom(challan.bom_id)
            if not bom or check_section_143(challan).status == "BREACHED":
                raise ValueError("Missing BOM or expired challan.")
            ext = proposal.extracted
            mb = compute_mass_balance(challan, bom, ext)
            tax = compute_tax_and_tds(karigar, bom, ext)
            if (mb != proposal.mass_balance or tax != proposal.tax_tds or not mb.reconciled
                    or not mb.within_tolerance or build_settlement_legs(karigar, tax) != proposal.proposed_legs):
                raise ValueError("Balances or calculations changed. Recalculate and review the proposal.")
            if (tax.taxable_labour_inr <= 0 or tax.net_payable_inr < 0 or not 0 <= tax.gst_rate_pct <= 100
                    or any(x is not None and x <= 0 for x in (ext.labour_rate_per_unit, ext.claimed_labour_total))):
                raise ValueError("Verify the quantity, rate, bill total and GST before posting.")
            proposal.pricing_warnings = pricing_warnings(ext, bom)
            if proposal.pricing_warnings and not confirm_pricing:
                raise ValueError("Confirm pricing discrepancies before approval.")
            proposal.pricing_confirmed = confirm_pricing
            today = date.today()
            today_str = today.isoformat()
            prefix = f"JWS-{financial_year_start(today)}-"
            if ext.bill_number and ext.bill_number.strip():
                # Catch a rescan or different file format even when the hashes differ.
                normalized = "".join(ext.bill_number.casefold().split())
                bills = conn.execute(
                    """SELECT v.voucher_no, json_extract(p.payload_json, '$.extracted.bill_number')
                       FROM vouchers v JOIN proposals p ON p.proposal_id=v.proposal_id
                       WHERE v.karigar_id=? AND v.voucher_no LIKE ?""",
                    (karigar.id, prefix + "%"),
                )
                for voucher, bill in bills:
                    if bill and "".join(bill.casefold().split()) == normalized:
                        raise ValueError(f"Bill already posted under {voucher}. Review the original voucher.")
            last = conn.execute(
                "SELECT MAX(CAST(substr(voucher_no, ?) AS INTEGER)) FROM vouchers WHERE voucher_no LIKE ?",
                (len(prefix) + 1, prefix + "%"),
            ).fetchone()[0] or 0
            voucher_no = f"{prefix}{last + 1:04d}"
            narration = (
                f"Job-Work settlement for {challan.challan_no} ({challan.lot_label}); "
                f"FG {proposal.mass_balance.finished_weight_kg}kg, Scrap {proposal.mass_balance.scrap_weight_kg}kg, "
                f"Loss {proposal.mass_balance.loss_pct}%; {proposal.tax_tds.tds_section}"
            )
            tally_xml = export_tally_xml(
                voucher_no=voucher_no,
                voucher_date=today_str,
                karigar=karigar,
                challan=challan,
                legs=proposal.proposed_legs,
                narration=narration,
            )

            conn.execute(
                """INSERT INTO vouchers
                (voucher_no, voucher_date, proposal_id, karigar_id, challan_no, narration, tally_xml, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    voucher_no,
                    today_str,
                    proposal.proposal_id,
                    karigar.id,
                    challan.challan_no,
                    narration,
                    tally_xml,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            for leg in proposal.proposed_legs:
                conn.execute(
                    "INSERT INTO journal_legs(voucher_no, account, debit_paise, credit_paise) VALUES (?, ?, ?, ?)",
                    (voucher_no, leg.account, _paise(leg.debit_inr), _paise(leg.credit_inr)),
                )

            mb = proposal.mass_balance
            movements = [
                ("RAW_WITH_KARIGAR_OUT", -mb.raw_accounted_kg, "Raw material settled from job-worker"),
                ("FINISHED_GOODS_IN", mb.finished_weight_kg, "Finished goods received"),
                ("SCRAP_IN", mb.scrap_weight_kg, "Cutting/process scrap returned"),
                ("PROCESS_LOSS", mb.process_loss_kg, f"Process loss ({mb.loss_pct}%)"),
            ]
            for bucket, qty_kg, note in movements:
                conn.execute(
                    "INSERT INTO stock_movements(voucher_no, challan_no, bucket, qty_kg, note) VALUES (?, ?, ?, ?, ?)",
                    (voucher_no, challan.challan_no, bucket, qty_kg, note),
                )

            # Update challan settled raw material & status
            new_settled = round(challan.settled_raw_kg + mb.raw_accounted_kg, 3)
            if new_settled > challan.issued_raw_kg:
                raise ValueError("Settlement exceeds outstanding material.")
            new_status = "CLOSED" if (challan.issued_raw_kg - new_settled) <= 0.05 else "PARTIAL"
            conn.execute(
                "UPDATE challans SET settled_raw_kg = ?, status = ? WHERE challan_no = ?",
                (new_settled, new_status, challan.challan_no),
            )

            # Update karigar FY cumulative paid amount for future TDS 194C checks
            fy = financial_year_start(today)
            if karigar.fy_start_year not in (None, fy):
                karigar.fy_paid_before_inr = 0
            karigar.fy_start_year = fy
            karigar.fy_paid_before_inr = float(_d(karigar.fy_paid_before_inr + proposal.tax_tds.taxable_labour_inr))
            conn.execute(
                "UPDATE karigars SET payload_json = ? WHERE id = ?",
                (karigar.model_dump_json(), karigar.id),
            )

            conn.execute(
                """INSERT OR REPLACE INTO idempotency_keys
                (content_sha256, proposal_id, voucher_no, decision, created_at)
                VALUES (?, ?, ?, ?, ?)""",
                (
                    proposal.content_sha256,
                    proposal.proposal_id,
                    voucher_no,
                    "APPROVED_AND_POSTED",
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

            proposal.decision = "APPROVED_AND_POSTED"
            proposal.revision += 1
            proposal.posted_voucher_no = voucher_no
            remember_approved(conn, proposal, challan, voucher_no)
            proposal.tally_xml = tally_xml
            proposal.trial_balance_proof = self._trial_balance(conn)
            self._store(conn, proposal)
            return proposal

    def trial_balance(self) -> dict[str, Any]:
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN")
            return self._trial_balance(conn)

    @staticmethod
    def _trial_balance(conn: sqlite3.Connection) -> dict[str, Any]:
        rows = conn.execute(
            """SELECT account,
                      SUM(debit_paise) AS dr_p,
                      SUM(credit_paise) AS cr_p
               FROM journal_legs
               GROUP BY account
               ORDER BY account"""
        ).fetchall()
        v_count = conn.execute("SELECT COUNT(*) AS c FROM vouchers").fetchone()["c"]
        stock_rows = conn.execute(
            "SELECT bucket, ROUND(SUM(qty_kg), 3) AS total_kg FROM stock_movements GROUP BY bucket ORDER BY bucket"
        ).fetchall()

        accounts = []
        total_dr_p = 0
        total_cr_p = 0
        for r in rows:
            dr_p = int(r["dr_p"] or 0)
            cr_p = int(r["cr_p"] or 0)
            total_dr_p += dr_p
            total_cr_p += cr_p
            accounts.append(
                {
                    "account": r["account"],
                    "debit_inr": round(dr_p / 100.0, 2),
                    "credit_inr": round(cr_p / 100.0, 2),
                }
            )

        stock_summary = {r["bucket"]: float(r["total_kg"] or 0.0) for r in stock_rows}
        raw_out = abs(stock_summary.get("RAW_WITH_KARIGAR_OUT", 0.0))
        accounted_in = round(
            stock_summary.get("FINISHED_GOODS_IN", 0.0)
            + stock_summary.get("SCRAP_IN", 0.0)
            + stock_summary.get("PROCESS_LOSS", 0.0),
            3,
        )
        return {
            "vouchers_posted": v_count,
            "total_debit_inr": round(total_dr_p / 100.0, 2),
            "total_credit_inr": round(total_cr_p / 100.0, 2),
            "difference_paise": total_dr_p - total_cr_p,
            "balanced": total_dr_p == total_cr_p,
            "accounts": accounts,
            "mass_balance_summary_kg": {
                "raw_settled_kg": round(raw_out, 3),
                "finished_plus_scrap_plus_loss_kg": accounted_in,
                "reconciled": abs(raw_out - accounted_in) < 0.01,
                "buckets": stock_summary,
            },
        }
