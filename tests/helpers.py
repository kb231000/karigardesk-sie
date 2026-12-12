"""Offline settlement fixture shared by browser and transaction tests."""

from karigardesk.engine import compute_sha256
from karigardesk.models import ExtractedSettlement, SettlementProposal
from karigardesk.review import Correction, recalculate


def pending(db, key="one", rate=45, bill=None):
    p = SettlementProposal(
        proposal_id=key,
        content_sha256=compute_sha256(key),
        source_name="test.txt",
        input_format="text",
        decision="NEEDS_CLARIFICATION",
        extracted=ExtractedSettlement(
            raw_text="PAN ABCPR4821K",
            finished_qty=180,
            bill_number=bill,
            labour_rate_per_unit=rate,
            scrap_weight_kg=8,
        ),
    )
    db.save_proposal(p)
    return recalculate(
        db,
        p,
        Correction(revision=0, challan_no="JWC-2026-041", reason="Confirmed by owner"),
    )
