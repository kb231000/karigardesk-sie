"""Run all 13 extreme KarigarDesk demo cases + duplicate check live against SIE Serverless."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from karigardesk.agent import KarigarDeskAgent
from karigardesk.fixtures import DEMO_CASES, FIXTURES_DIR, ensure_fixtures
from karigardesk.seed import seed_factory_book
from karigardesk.sie_pipeline import SIEPipeline


def main() -> None:
    fixtures_dir = ensure_fixtures(FIXTURES_DIR)
    db = seed_factory_book(ROOT / "data" / "demo_cli.db", reset=True)
    sie = SIEPipeline()
    agent = KarigarDeskAgent(db, sie)

    results = []
    for case in DEMO_CASES:
        print("=" * 88)
        print(f"RUNNING: {case['title']}")
        fpath = fixtures_dir / case["filename"]
        if case["input_format"] == "text":
            proposal = agent.process_submission(
                input_format="text",
                source_name=case["filename"],
                text_content=fpath.read_text(encoding="utf-8"),
                hint_language=case["hint_language"],
            )
        else:
            proposal = agent.process_submission(
                input_format=case["input_format"],
                source_name=case["filename"],
                file_path=fpath,
                hint_language=case["hint_language"],
            )

        print(f"  Decision : {proposal.decision}")
        print(f"  Reasons  : {proposal.decision_reasons}")
        if proposal.karigar_resolution:
            print(f"  Karigar  : {proposal.karigar_resolution.status} -> {proposal.karigar_resolution.matched_label} (conf={proposal.karigar_resolution.confidence}, margin={proposal.karigar_resolution.margin})")
        if proposal.challan_resolution:
            print(f"  Challan  : {proposal.challan_resolution.status} -> {proposal.challan_resolution.matched_label} (conf={proposal.challan_resolution.confidence}, margin={proposal.challan_resolution.margin})")
        if proposal.mass_balance:
            print(f"  MassBal  : {proposal.mass_balance.explanation}")
        if proposal.tax_tds:
            print(f"  Tax/TDS  : Gross Rs {proposal.tax_tds.gross_bill_inr} | TDS Rs {proposal.tax_tds.tds_amount_inr} ({proposal.tax_tds.tds_section}) | Net Rs {proposal.tax_tds.net_payable_inr}")
        if proposal.guard_verdict:
            print(f"  SIEGuard : {proposal.guard_verdict.label} ({proposal.guard_verdict.model})")
        print(f"  Reply({proposal.reply_language}): {proposal.reply_text}")

        # Simulate human approval for eligible cases
        if proposal.decision == "AWAITING_APPROVAL":
            posted = db.post_approved_settlement(proposal, confirm_pricing=True)
            print(f"  APPROVED -> Voucher {posted.posted_voucher_no} | TrialBalance balanced={posted.trial_balance_proof['balanced']} | MassBalance reconciled={posted.trial_balance_proof['mass_balance_summary_kg']['reconciled']}")
            proposal = posted

        results.append(proposal.model_dump())

    # Bonus: demonstrate SHA-256 duplicate protection by resending Case 3A scanned PDF
    print("=" * 88)
    print("RUNNING BONUS: Duplicate Resend of Case 3A Scanned PDF")
    dup_prop = agent.process_submission(
        input_format="pdf",
        source_name="case3a_surat_scanned_bill.pdf",
        file_path=fixtures_dir / "case3a_surat_scanned_bill.pdf",
        hint_language="hi",
    )
    print(f"  Decision : {dup_prop.decision} | Reasons: {dup_prop.decision_reasons}")
    results.append(dup_prop.model_dump())

    out_json = ROOT / "data" / "demo_run_output.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps({"cases": results, "final_trial_balance": db.trial_balance()}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=" * 88)
    print("FINAL TRIAL BALANCE PROOF:")
    print(json.dumps(db.trial_balance(), indent=2))
    sie.close()


if __name__ == "__main__":
    main()
