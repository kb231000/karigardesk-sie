"""Offline regression tests for owner review and concurrent ledger operations."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.server import create_app
from karigardesk.engine import compute_mass_balance
from tests.helpers import pending
from karigardesk.models import ExtractedSettlement, SettlementProposal
from karigardesk.review import Correction, recalculate
from karigardesk.seed import seed_factory_book


@pytest.fixture()
def db(tmp_path):
    return seed_factory_book(tmp_path / "isolated.db")


@pytest.mark.parametrize("scope", ["partial", "full"])
def test_overweight(db, scope):
    ch = db.get_challan("JWC-2026-044")
    mb = compute_mass_balance(
        ch,
        db.get_bom(ch.bom_id),
        ExtractedSettlement(
            raw_text="",
            finished_qty=520,
            finished_weight_kg=520,
            scrap_weight_kg=25,
            return_scope=scope,
        ),
    )
    assert not mb.within_tolerance
    assert mb.process_loss_kg == -45
    assert "exceeds" in mb.explanation


def test_held_cannot_post_and_corrected_revision_required(db):
    p = pending(db)
    stale = p.model_copy(deep=True)
    p = recalculate(
        db,
        p,
        Correction(
            revision=1,
            challan_no="JWC-2026-041",
            finished_weight_kg=600,
            reason="Weighbridge",
        ),
    )
    assert p.decision == "HELD_BY_RULE"
    for attempt in (p, stale):
        with pytest.raises(ValueError):
            db.post_approved_settlement(attempt)
    assert db.trial_balance()["vouchers_posted"] == 0


def test_concurrent_post_once(db):
    p = pending(db)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(db.post_approved_settlement, [p] * 4))
    assert len({r.posted_voucher_no for r in results}) == 1
    assert db.trial_balance()["vouchers_posted"] == 1
    assert (
        db.get_challan("JWC-2026-041").settled_raw_kg == p.mass_balance.raw_accounted_kg
    )
    assert db.get_karigar("K-01").fy_paid_before_inr == 104600
    p.decision = "REJECTED"
    with pytest.raises(ValueError):
        db.update_review(p)


def test_pricing_confirmation(db):
    p = pending(db, rate=None)
    assert p.pricing_warnings
    with pytest.raises(ValueError, match="Confirm pricing"):
        db.post_approved_settlement(p)
    assert db.post_approved_settlement(p, confirm_pricing=True).pricing_confirmed


def test_failed_post_rolls_back_everything(db):
    p = pending(db)
    with closing(db._connect()) as conn:
        conn.execute("""CREATE TRIGGER fail_save BEFORE INSERT ON proposals
                        BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        db.post_approved_settlement(p)
    assert db.trial_balance()["vouchers_posted"] == 0
    assert db.get_challan("JWC-2026-041").settled_raw_kg == 0
    assert db.get_karigar("K-01").fy_paid_before_inr == 96500
    assert db.check_duplicate(p.content_sha256)["voucher_no"] is None
    assert db.get_proposal(p.proposal_id).decision == "AWAITING_APPROVAL"


def test_revalidate_other_pending_proposals(db):
    first, other = pending(db), pending(db, "two")
    db.post_approved_settlement(first)
    with pytest.raises(ValueError, match="Recalculate"):
        db.post_approved_settlement(other)


def test_restart_preserves_posted_book_and_masks_data(db):
    p = db.post_approved_settlement(pending(db))
    with TestClient(create_app(db.db_path, password="test")) as client:
        assert client.get("/api/state").status_code == 401
        client.auth = ("owner", "test")
        state = client.get("/api/state")
        assert "ABCPR4821K" not in state.text
        assert state.json()["trial_balance"]["vouchers_posted"] == 1
        assert state.json()["karigars"][0]["fy_paid_before_inr"] == 104600
        assert client.post("/api/reset").status_code == 403
        assert (
            client.post(
                f"/api/proposals/{p.proposal_id}/reject?revision={p.revision}"
            ).status_code
            == 409
        )


def test_api_review_and_revision(db):
    p = pending(db)
    with TestClient(create_app(db.db_path)) as client:
        path = f"/api/proposals/{p.proposal_id}"
        edit = {
            "revision": 1,
            "challan_no": "JWC-2026-041",
            "reason": "Correct rate",
            "labour_rate_per_unit": 47,
        }
        assert (
            client.post(path + "/review", json=edit).json()["proposal"]["tax_tds"][
                "taxable_labour_inr"
            ]
            == 8460
        )
        assert client.post(path + "/review", json=edit).status_code == 409
        assert client.post(path + "/approve?revision=1").status_code == 409
        assert client.post(path + "/approve?revision=2").status_code == 409
        assert (
            client.post(path + "/approve?revision=2&confirm_pricing=true").status_code
            == 200
        )


def test_background_submission(db, monkeypatch):
    class Pipeline:
        def close(self):
            pass

    monkeypatch.setattr("app.server.SIEPipeline", Pipeline)
    monkeypatch.setattr(
        "app.server.KarigarDeskAgent.process_submission",
        lambda self, **kwargs: pending(self.db),
    )
    with TestClient(create_app(db.db_path)) as client:
        assert (
            client.post(
                "/api/upload",
                data={"input_format": "pdf"},
                files={"file": ("x.pdf", b"abc")},
            ).status_code
            == 400
        )
        job = client.post(
            "/api/upload?background=true",
            data={"input_format": "text", "text_content": "test"},
        ).json()
        for _ in range(100):
            status = client.get("/api/jobs/" + job["job_id"]).json()
            if status["status"] == "done":
                break
            time.sleep(0.02)
        assert status == {"status": "done", "proposal_id": "one"}


def test_repeat_invoice_with_new_file(db):
    db.post_approved_settlement(pending(db, bill="INV 123"))
    new_file = pending(db, "different", bill="inv123")
    new_file = recalculate(
        db,
        new_file,
        Correction(
            revision=1,
            challan_no="JWC-2026-041",
            reason="Verify second file",
            finished_qty=90,
            scrap_weight_kg=4,
        ),
    )
    assert new_file.decision == "AWAITING_APPROVAL"
    with pytest.raises(ValueError, match="Bill already posted"):
        db.post_approved_settlement(new_file)
    assert db.trial_balance()["vouchers_posted"] == 1


def test_replay_posted_examples(db):
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "examples" / "demo_run_output.json"
    examples = json.loads(path.read_text(encoding="utf-8"))
    for case in examples["cases"]:
        if case["decision"] != "APPROVED_AND_POSTED":
            continue
        p = SettlementProposal.model_validate(case)
        p.decision = "NEEDS_CLARIFICATION"
        p.posted_voucher_no = p.trial_balance_proof = p.tally_xml = None
        db.save_proposal(p)
        p = recalculate(
            db,
            p,
            Correction(
                revision=0,
                challan_no=p.challan_resolution.matched_id,
                reason="Replay checked-in input",
            ),
        )
        assert p.tax_tds.taxable_labour_inr == case["tax_tds"]["taxable_labour_inr"]
        assert p.tax_tds.net_payable_inr == case["tax_tds"]["net_payable_inr"]
        assert p.mass_balance.reconciled
        db.post_approved_settlement(p, confirm_pricing=True)
    tb = db.trial_balance()
    assert tb["vouchers_posted"] == 4
    assert tb["difference_paise"] == 0
    assert tb["total_debit_inr"] == examples["final_trial_balance"]["total_debit_inr"]
    assert tb["mass_balance_summary_kg"]["reconciled"]


def test_only_corrected_fields_are_learned_from_the_recorded_returns(db):
    import json
    from pathlib import Path
    from karigardesk.learning import recent_corrections

    source = Path(__file__).resolve().parents[1] / "examples" / "demo_run_output.json"
    cases = {
        item["source_name"]: item
        for item in json.loads(source.read_text(encoding="utf-8"))["cases"]
        if item["decision"] == "APPROVED_AND_POSTED"
    }
    for filename, changes, expected in [
        ("case1a_marathi_fast.mp3", {"finished_qty": 180}, 8424.00),
        ("case3a_surat_scanned_bill.pdf", {}, 40480.00),
        ("case2d_real_internet_erode_silk_bill.png", {"claimed_labour_total": 28047}, 27766.53),
    ]:
        p = SettlementProposal.model_validate(cases[filename])
        p.decision = "AWAITING_APPROVAL"
        p.posted_voucher_no = p.trial_balance_proof = p.tally_xml = None
        db.save_proposal(p)
        p = recalculate(db, p, Correction(
            revision=0, challan_no=p.challan_resolution.matched_id,
            reason="Checked against the source", **changes,
        ))
        assert p.tax_tds.net_payable_inr == expected
        db.post_approved_settlement(p, confirm_pricing=True)
    assert {(r["field"], r["original"], r["approved"]) for r in recent_corrections(db)} == {
        ("Finished quantity", "118.0", "180.0"), ("Bill total", "missing", "28047.0"),
    }
    totals = db.trial_balance()
    assert totals["balanced"] and totals["vouchers_posted"] == 3
    assert totals["total_debit_inr"] == totals["total_credit_inr"] == 85832.00
    assert totals["mass_balance_summary_kg"]["raw_settled_kg"] == 293.8


def test_year_rollover_and_current_balance(db):
    from datetime import date
    from karigardesk.engine import financial_year_start

    assert financial_year_start(date(2027, 3, 31)) == 2026
    assert financial_year_start(date(2027, 4, 1)) == 2027
    k = db.get_karigar("K-01")
    k.fy_start_year -= 1
    db.upsert_karigar(k)
    p = pending(db)
    assert p.tax_tds.tds_amount_inr == 0
    db.post_approved_settlement(p)
    assert db.get_karigar(k.id).fy_paid_before_inr == 8100


def test_mask_bank_data_and_split_phone():
    from karigardesk.masker import mask_sensitive_text

    masked = mask_sensitive_text(
        "A/c No: 1234 5678 1234 IFSC ABCD0123456 phone 98765 12345"
    )
    assert "1234" not in masked.masked_text
    assert masked.redacted_count == 3


def test_cache_refresh_and_guard_failure(db, monkeypatch):
    from karigardesk.sie_pipeline import SIEPipeline

    sizes = []

    class Client:
        def encode(self, model, items, **kwargs):
            sizes.append(len(items))
            assert not any("ABCPR4821K" in item["text"] for item in items)
            return [{"dense": [1, 1]} for item in items]

        def score(self, model, query, docs, **kwargs):
            return {"scores": [{"item_id": d["id"], "score": 0.9} for d in docs]}

        def extract(self, *args, **kwargs):
            return {"classifications": []}

    monkeypatch.setattr(
        "karigardesk.sie_pipeline.SIEClient", lambda *args, **kwargs: Client()
    )
    pipeline = SIEPipeline(base_url="https://offline.invalid", api_key="fake")
    masters = db.list_karigars()
    ext = ExtractedSettlement(raw_text="ABCPR4821K")
    pipeline.resolve_karigar(ext, masters, [])
    pipeline.resolve_karigar(ext, masters, [])
    masters[0].aliases.append("Changed master")
    pipeline.resolve_karigar(ext, masters, [])
    assert sizes == [len(masters) + 1, 1, 2]
    with pytest.raises(RuntimeError, match="Input guard unavailable"):
        pipeline.check_never_op_and_intent("test", [])
