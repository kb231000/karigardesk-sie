"""Exercise the actual submission, correction and approval path without live inference."""

import sqlite3
from contextlib import closing

import pytest

from karigardesk.agent import KarigarDeskAgent
from karigardesk.engine import JobWorkLedgerDB
from karigardesk.learning import check_match, field_hints
from karigardesk.models import ExtractedSettlement, GuardVerdict, ResolutionResult
from karigardesk.review import Correction, recalculate
from karigardesk.seed import seed_factory_book
from karigardesk.sie_pipeline import _fuzzy_ratio


def match(key):
    return ResolutionResult(
        status="MATCHED", matched_id=key, matched_label=key, reason="Offline match"
    )


class Pipeline:
    def check_never_op_and_intent(self, *args):
        return {"is_never_op": False}

    def extract_structured_settlement(self, text, *args, **kwargs):
        return ExtractedSettlement(
            raw_text=text,
            karigar_mention="Rajuu",
            challan_or_lot_mention="Lot-4",
            finished_qty=50,
            scrap_weight_kg=3,
            labour_rate_per_unit=48,
        ), {}

    def resolve_karigar(self, *args):
        return match("K-01")

    def resolve_challan(self, *args):
        return match("JWC-2026-041")

    def draft_and_guard_reply(self, *args):
        return "Draft", GuardVerdict(
            model="offline", safe=True, label="safe", raw_output=""
        )


@pytest.fixture()
def db(tmp_path):
    return seed_factory_book(tmp_path / "learning.db")


def submit(db, key, pipeline=None):
    return KarigarDeskAgent(db, pipeline or Pipeline()).process_submission(
        input_format="text", source_name="test.txt", text_content=key
    )


def correct(db, p, **kwargs):
    number = kwargs.pop("challan_no", "JWC-2026-041")
    return recalculate(
        db,
        p,
        Correction(
            revision=p.revision,
            challan_no=number,
            reason="Checked against the slip",
            **kwargs,
        ),
    )


def test_fuzzy_indic_and_misspelled_alias():
    assert _fuzzy_ratio("राजू मास्टर", "राजू मास्टर") == 1
    assert (
        _fuzzy_ratio("Mhalaxmi Loom", "Textiles | aliases: Mahalaxmi Loom, Other") > 0.9
    )
    assert _fuzzy_ratio("B-19", "B19") == 1
    assert _fuzzy_ratio("B-19", "B190") < 1


def test_approved_field_correction_is_a_scoped_hint_only(db):
    p = correct(db, submit(db, "first"), labour_rate_per_unit=46)
    assert not submit(db, "not approved yet").review_hints
    p = correct(db, p, labour_rate_per_unit=45)
    db.post_approved_settlement(p)
    db.post_approved_settlement(p)
    reopened = JobWorkLedgerDB(db.db_path)
    next_p = submit(reopened, "second")
    assert next_p.decision == "AWAITING_APPROVAL"
    assert len(next_p.review_hints) == 1 and "45.0" in next_p.review_hints[0]
    assert next_p.extracted.labour_rate_per_unit == 48
    assert not field_hints(db, db.get_challan("JWC-2026-047"), next_p.extracted)
    assert db.trial_balance()["vouchers_posted"] == 1
    db.clear_all_data()
    with closing(db._connect()) as conn:
        assert (
            conn.execute("SELECT COUNT(*) FROM learned_corrections").fetchone()[0] == 0
        )


def test_conflicting_model_match_requires_confirmation(db):
    pipeline = Pipeline()
    pipeline.resolve_karigar = lambda *args: match("K-02")
    pipeline.resolve_challan = lambda *args: match("JWC-2026-044")
    p = submit(db, "wrong worker", pipeline)
    with pytest.raises(ValueError, match="another karigar"):
        correct(db, p)
    p = correct(db, p, confirm_karigar_change=True, labour_rate_per_unit=45)
    db.post_approved_settlement(p)
    next_p = submit(db, "same error", pipeline)
    assert next_p.decision == "NEEDS_CLARIFICATION"
    assert not next_p.karigar_resolution.matched_id
    assert "Rajeshwar" in next_p.review_hints[0]
    assert not next_p.proposed_legs
    assert submit(db, "new message").decision == "AWAITING_APPROVAL"
    with closing(db._connect()) as conn:
        keys = [
            row[0]
            for row in conn.execute(
                "SELECT observed FROM learned_corrections WHERE kind='karigar'"
            )
        ]
        assert len(keys) == 1 and len(keys[0]) == 64 and "raj" not in keys[0]


def test_historical_lot_alias_cannot_choose_between_open_lots(db):
    for suffix in ["047", "052"]:
        p = correct(
            db,
            submit(db, suffix),
            challan_no="JWC-2026-" + suffix,
            confirm_karigar_change=True,
            labour_rate_per_unit=52,
        )
        db.post_approved_settlement(p)
    hints = []
    result = check_match(
        db,
        "challan",
        "K-03",
        "LOT 4",
        {"JWC-2026-047": "A", "JWC-2026-052": "B"},
        match("JWC-2026-052"),
        hints,
    )
    assert result.status == "AMBIGUOUS" and "multiple" in hints[0]
    hints = []
    check_match(db, "challan", "K-03", "lot 4", {}, match("other"), hints)
    assert hints == []


def test_rejection_undo_and_rollback_do_not_teach(db):
    p = correct(db, submit(db, "rejected"), labour_rate_per_unit=45)
    p.decision = "REJECTED"
    db.update_review(p)
    p = correct(db, submit(db, "undone"), labour_rate_per_unit=45)
    db.post_approved_settlement(
        correct(db, p, labour_rate_per_unit=48), confirm_pricing=True
    )
    p = correct(db, submit(db, "failed"), labour_rate_per_unit=45)
    with closing(db._connect()) as conn:
        conn.execute("""CREATE TRIGGER fail_save BEFORE INSERT ON proposals
                        BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        db.post_approved_settlement(p)
    with closing(db._connect()) as conn:
        assert (
            conn.execute("SELECT COUNT(*) FROM learned_corrections").fetchone()[0] == 0
        )
