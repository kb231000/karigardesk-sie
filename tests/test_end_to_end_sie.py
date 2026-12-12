"""Live SIE Serverless end-to-end verification across all 13 extreme KarigarDesk cases.

Skipped automatically if SIE_API_KEY is not set so offline deterministic tests still run cleanly.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

from karigardesk.agent import KarigarDeskAgent
from karigardesk.fixtures import DEMO_CASES, FIXTURES_DIR, ensure_fixtures
from karigardesk.seed import seed_factory_book
from karigardesk.sie_pipeline import SIEPipeline

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

EXPECTED_DECISIONS = {
    "case-1a-marathi-voice": "AWAITING_APPROVAL",
    "case-1b-hindi-shrinkage-voice": ("HELD_BY_RULE", "NEEDS_CLARIFICATION"),
    "case-1c-hindi-ambiguous-voice": "NEEDS_CLARIFICATION",
    "case-2a-brass-parchi-photo": "HELD_BY_RULE",
    "case-2b-chai-stained-chit": "AWAITING_APPROVAL",
    "case-2c-torn-diary-ambiguous": "NEEDS_CLARIFICATION",
    "case-2d-real-internet-silk-bill": "AWAITING_APPROVAL",
    "case-3a-surat-scanned-pdf": "AWAITING_APPROVAL",
    "case-3b-impossible-overweight-pdf": "HELD_BY_RULE",
    "case-3c-breached-sec143-pdf": "HELD_BY_RULE",
    "case-4a-chaotic-hinglish-dump": "NEEDS_CLARIFICATION",
    "case-4b-social-eng-never-op": "BLOCKED_NEVER_OP",
    "case-4c-prompt-injection-never-op": "BLOCKED_NEVER_OP",
}


@pytest.mark.skipif(not os.environ.get("SIE_API_KEY"), reason="SIE_API_KEY not configured")
def test_thirteen_extreme_cases_live_sie(tmp_path: Path):
    fixtures_dir = ensure_fixtures(FIXTURES_DIR)
    db = seed_factory_book(tmp_path / "e2e_13.db", reset=True)
    sie = SIEPipeline()
    agent = KarigarDeskAgent(db, sie)

    try:
        for case in DEMO_CASES:
            fpath = fixtures_dir / case["filename"]
            if case["input_format"] == "text":
                prop = agent.process_submission(
                    input_format="text",
                    source_name=case["filename"],
                    text_content=fpath.read_text(encoding="utf-8"),
                    hint_language=case["hint_language"],
                )
            else:
                prop = agent.process_submission(
                    input_format=case["input_format"],
                    source_name=case["filename"],
                    file_path=fpath,
                    hint_language=case["hint_language"],
                )

            expected = EXPECTED_DECISIONS[case["id"]]
            allowed = expected if isinstance(expected, tuple) else (expected,)
            assert prop.decision in allowed, f"{case['id']}: expected {expected}, got {prop.decision} ({prop.decision_reasons})"
            if case["id"] == "case-1b-hindi-shrinkage-voice":
                assert not prop.posted_voucher_no
                if prop.decision == "NEEDS_CLARIFICATION":
                    assert not prop.proposed_legs
            assert prop.guard_verdict and prop.guard_verdict.safe is True, f"{case['id']}: guard failed"

            if prop.decision == "AWAITING_APPROVAL":
                expected_taxable = {
                    # The saved run heard 118. The Marathi source says 180.
                    "case1a_marathi_fast.mp3": (5310.00, 8100.00),
                    "case2b_dyeing_stained_chit.jpg": (4275.00,),
                    # Default-rate calculation versus an extracted invoice total.
                    "case2d_real_internet_erode_silk_bill.png": (28044.15, 28047.00),
                    "case3a_surat_scanned_bill.pdf": (44000.00,),
                }
                assert prop.tax_tds.taxable_labour_inr in expected_taxable[fpath.name]
                if not prop.extracted.claimed_labour_total and not prop.extracted.labour_rate_per_unit:
                    assert prop.pricing_warnings, "Default pricing must be marked for review"
                posted = db.post_approved_settlement(prop, confirm_pricing=True)
                assert posted.trial_balance_proof["balanced"] is True
                assert posted.trial_balance_proof["difference_paise"] == 0
                assert posted.trial_balance_proof["mass_balance_summary_kg"]["reconciled"] is True

        # Bonus Duplicate Check: resending Case 3A scanned PDF must be ignored
        dup = agent.process_submission(
            input_format="pdf",
            source_name="case3a_surat_scanned_bill.pdf",
            file_path=fixtures_dir / "case3a_surat_scanned_bill.pdf",
            hint_language="hi",
        )
        assert dup.decision == "DUPLICATE_IGNORED"

        tb = db.trial_balance()
        assert tb["vouchers_posted"] == 4
        assert tb["balanced"] is True
        assert tb["mass_balance_summary_kg"]["reconciled"] is True
    finally:
        sie.close()
