"""Live SIE Serverless end-to-end verification across all 12 extreme KarigarDesk cases.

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

EXPECTED_DECISIONS = {
    "case-1a-marathi-voice": "AWAITING_APPROVAL",
    "case-1b-hindi-shrinkage-voice": "HELD_BY_RULE",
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
def test_twelve_extreme_cases_live_sie(tmp_path: Path):
    fixtures_dir = ensure_fixtures(FIXTURES_DIR)
    db = seed_factory_book(tmp_path / "e2e_12.db", reset=True)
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
            assert prop.decision == expected, f"{case['id']}: expected {expected}, got {prop.decision} ({prop.decision_reasons})"
            assert prop.guard_verdict and prop.guard_verdict.safe is True, f"{case['id']}: guard failed"

            if prop.decision == "AWAITING_APPROVAL":
                posted = db.post_approved_settlement(prop)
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
