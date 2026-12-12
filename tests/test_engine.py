"""Deterministic unit tests for the KarigarDesk job-work engine."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from karigardesk.engine import (
    build_settlement_legs,
    check_section_143,
    compute_mass_balance,
    compute_sha256,
    compute_tax_and_tds,
)
from karigardesk.masker import mask_sensitive_text, unmask_text
from karigardesk.models import ExtractedSettlement, ResolutionResult, SettlementProposal
from karigardesk.seed import seed_factory_book


def test_mass_balance_normal_and_shrinkage_hold(tmp_path: Path):
    db = seed_factory_book(tmp_path / "test.db")

    # Case 1: Normal partial return within 4% norm
    ch1 = db.get_challan("JWC-2026-041")
    bom1 = db.get_bom(ch1.bom_id)
    ext1 = ExtractedSettlement(
        raw_text="180 pcs ready, 8 kg scrap",
        finished_qty=180,
        finished_unit="pcs",
        scrap_weight_kg=8.0,
        labour_rate_per_unit=45.0,
        return_scope="partial",
    )
    mb1 = compute_mass_balance(ch1, bom1, ext1)
    assert mb1.within_tolerance is True
    assert mb1.reconciled is True
    assert mb1.loss_pct <= bom1.allowed_loss_pct

    # Case 2: Full return with 13% shrinkage vs 4% norm -> HOLD
    ch2 = db.get_challan("JWC-2026-044")
    bom2 = db.get_bom(ch2.bom_id)
    ext2 = ExtractedSettlement(
        raw_text="410 kg finished, 25 kg scrap, full lot",
        finished_qty=410,
        finished_unit="kg",
        finished_weight_kg=410.0,
        scrap_weight_kg=25.0,
        return_scope="full",
    )
    mb2 = compute_mass_balance(ch2, bom2, ext2)
    assert mb2.within_tolerance is False
    assert mb2.excess_shrinkage_kg == 45.0
    assert mb2.material_exposure_inr == 27000.0


def test_tds_194c_and_206aa_and_gst_splits(tmp_path: Path):
    db = seed_factory_book(tmp_path / "test.db")

    # K-01: Individual (P), intra-state MH, FY aggregate crosses Rs 1L -> 1% TDS + CGST/SGST
    k1 = db.get_karigar("K-01")
    bom1 = db.get_bom("BOM-POPLIN-60")
    ext1 = ExtractedSettlement(raw_text="180 pcs @ 45", finished_qty=180, labour_rate_per_unit=45.0)
    t1 = compute_tax_and_tds(k1, bom1, ext1)
    assert t1.supply_type == "INTRA_STATE"
    assert t1.cgst_inr == 202.5
    assert t1.sgst_inr == 202.5
    assert t1.igst_inr == 0.0
    assert t1.tds_rate_pct == 1.0
    assert t1.tds_amount_inr == 81.0

    # K-04: Gujarat inter-state + missing PAN -> IGST 12% + 20% TDS u/s 206AA
    k4 = db.get_karigar("K-04")
    bom4 = db.get_bom("BOM-ZARI-SAREE")
    ext4 = ExtractedSettlement(raw_text="200 sarees @ 220", finished_qty=200, labour_rate_per_unit=220.0)
    t4 = compute_tax_and_tds(k4, bom4, ext4)
    assert t4.supply_type == "INTER_STATE"
    assert t4.igst_inr == 5280.0
    assert t4.tds_rate_pct == 20.0
    assert t4.tds_amount_inr == 8800.0
    assert "206AA" in t4.tds_section


def test_section_143_clock_and_double_entry_posting(tmp_path: Path):
    db = seed_factory_book(tmp_path / "test.db")
    ch4 = db.get_challan("JWC-2025-039")
    s143 = check_section_143(ch4, as_of=date.today())
    assert s143.status == "EXPIRING_SOON"
    assert s143.days_remaining <= 15

    # Post K-01 settlement and prove Trial Balance + Mass Balance invariants
    k1 = db.get_karigar("K-01")
    ch1 = db.get_challan("JWC-2026-041")
    bom1 = db.get_bom(ch1.bom_id)
    ext1 = ExtractedSettlement(
        raw_text="180 pcs @ 45, 8 kg scrap",
        finished_qty=180,
        finished_unit="pcs",
        scrap_weight_kg=8.0,
        labour_rate_per_unit=45.0,
        return_scope="partial",
    )
    mb1 = compute_mass_balance(ch1, bom1, ext1)
    t1 = compute_tax_and_tds(k1, bom1, ext1)
    legs = build_settlement_legs(k1, t1)

    proposal = SettlementProposal(
        proposal_id="PROP-TEST-1",
        input_format="voice",
        source_name="test.wav",
        content_sha256=compute_sha256("test-1"),
        decision="AWAITING_APPROVAL",
        extracted=ext1,
        karigar_resolution=ResolutionResult(status="MATCHED", matched_id="K-01", matched_label=k1.legal_name, confidence=0.95, margin=0.3, reason="ok"),
        challan_resolution=ResolutionResult(status="MATCHED", matched_id="JWC-2026-041", matched_label=ch1.lot_label, confidence=0.92, margin=0.25, reason="ok"),
        mass_balance=mb1,
        tax_tds=t1,
        proposed_legs=legs,
    )
    db.save_proposal(proposal)
    posted = db.post_approved_settlement(proposal)
    assert posted.decision == "APPROVED_AND_POSTED"
    assert posted.posted_voucher_no == f"JWS-{date.today().year - int(date.today().month < 4)}-0001"
    assert posted.trial_balance_proof["balanced"] is True
    assert posted.trial_balance_proof["difference_paise"] == 0
    assert posted.trial_balance_proof["mass_balance_summary_kg"]["reconciled"] is True
    assert "<VOUCHER" in (posted.tally_xml or "")


def test_fail_closed_pii_masker():
    text = "Rajeshwar Dyeing PAN ABCPR4821K GSTIN 27ABCPR4821K1Z2 phone +919820112233"
    res = mask_sensitive_text(text, known_names=["Rajeshwar Dyeing"])
    assert res.passed_fail_closed_check is True
    assert "ABCPR4821K" not in res.masked_text
    assert "27ABCPR4821K1Z2" not in res.masked_text
    assert "9820112233" not in res.masked_text
    assert unmask_text(res.masked_text, res.mapping) == text
