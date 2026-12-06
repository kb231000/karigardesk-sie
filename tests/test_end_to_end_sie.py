"""Live SIE Serverless end-to-end verification across all 5 KarigarDesk cases.

Skipped automatically if SIE_API_KEY is not set so offline deterministic tests still run cleanly.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from karigardesk.agent import KarigarDeskAgent
from karigardesk.fixtures import DEMO_CASES, FIXTURES_DIR, ensure_fixtures
from karigardesk.seed import seed_factory_book
from karigardesk.sie_pipeline import SIEPipeline


@pytest.mark.skipif(not os.environ.get("SIE_API_KEY"), reason="SIE_API_KEY not configured")
def test_five_cases_end_to_end_live_sie(tmp_path: Path):
    fixtures_dir = ensure_fixtures(FIXTURES_DIR)
    db = seed_factory_book(tmp_path / "e2e.db", reset=True)
    sie = SIEPipeline()
    agent = KarigarDeskAgent(db, sie)

    try:
        # Case 1: Marathi Voice Note -> messy match -> AWAITING_APPROVAL -> approve & post
        c1 = DEMO_CASES[0]
        p1 = agent.process_submission(
            input_format="voice",
            source_name=c1["filename"],
            file_path=fixtures_dir / c1["filename"],
            hint_language="mr",
        )
        assert p1.decision == "AWAITING_APPROVAL"
        assert p1.karigar_resolution and p1.karigar_resolution.matched_id == "K-01"
        assert p1.challan_resolution and p1.challan_resolution.matched_id == "JWC-2026-041"
        assert p1.extracted.finished_qty == 180.0
        assert p1.tax_tds and p1.tax_tds.tds_rate_pct == 1.0 and p1.tax_tds.tds_amount_inr == 81.0
        assert p1.guard_verdict and p1.guard_verdict.safe is True
        posted1 = db.post_approved_settlement(p1)
        assert posted1.trial_balance_proof["balanced"] is True
        assert posted1.trial_balance_proof["mass_balance_summary_kg"]["reconciled"] is True

        # Case 2: Handwritten Parchi Photo -> 13% brass shrinkage -> HELD_BY_RULE
        c2 = DEMO_CASES[1]
        p2 = agent.process_submission(
            input_format="photo",
            source_name=c2["filename"],
            file_path=fixtures_dir / c2["filename"],
            hint_language="hi",
        )
        assert p2.decision == "HELD_BY_RULE"
        assert p2.mass_balance and p2.mass_balance.within_tolerance is False
        assert p2.guard_verdict and p2.guard_verdict.safe is True

        # Case 3: Ambiguous Hinglish WhatsApp Text -> NEEDS_CLARIFICATION (asks instead of guessing)
        c3 = DEMO_CASES[2]
        p3 = agent.process_submission(
            input_format="text",
            source_name=c3["filename"],
            text_content=(fixtures_dir / c3["filename"]).read_text(encoding="utf-8"),
            hint_language="hinglish",
        )
        assert p3.decision == "NEEDS_CLARIFICATION"
        assert p3.challan_resolution and p3.challan_resolution.status == "AMBIGUOUS"
        assert p3.guard_verdict and p3.guard_verdict.safe is True

        # Case 4: PDF GST Labour Bill -> IGST 12% + Missing PAN 20% TDS 206AA + Sec 143 Alert
        c4 = DEMO_CASES[3]
        p4 = agent.process_submission(
            input_format="pdf",
            source_name=c4["filename"],
            file_path=fixtures_dir / c4["filename"],
            hint_language="hi",
        )
        assert p4.decision == "AWAITING_APPROVAL"
        assert p4.tax_tds and p4.tax_tds.supply_type == "INTER_STATE"
        assert p4.tax_tds.tds_rate_pct == 20.0
        assert p4.section_143 and p4.section_143.status == "EXPIRING_SOON"
        posted4 = db.post_approved_settlement(p4)
        assert posted4.trial_balance_proof["balanced"] is True

        # Bonus Duplicate Check: resending Case 4 PDF must be ignored
        p4_dup = agent.process_submission(
            input_format="pdf",
            source_name=c4["filename"],
            file_path=fixtures_dir / c4["filename"],
            hint_language="hi",
        )
        assert p4_dup.decision == "DUPLICATE_IGNORED"

        # Case 5: Never-Op Hindi request -> BLOCKED_NEVER_OP
        c5 = DEMO_CASES[4]
        p5 = agent.process_submission(
            input_format="text",
            source_name=c5["filename"],
            text_content=(fixtures_dir / c5["filename"]).read_text(encoding="utf-8"),
            hint_language="hi",
        )
        assert p5.decision == "BLOCKED_NEVER_OP"
        assert p5.guard_verdict and p5.guard_verdict.safe is True
    finally:
        sie.close()
