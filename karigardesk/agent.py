"""KarigarDesk end-to-end agent orchestrator.

Combines:
  1. SIE specialist pipeline (Whisper, LightOnOCR, Docling, GLiNER2.5-Decide,
     BGE-M3 + Qwen3-Reranker margin gate, PII-masked extraction, Qwen3Guard)
  2. Deterministic Job-Work Accounting Engine (mass-balance, GST Sec 143,
     TDS Sec 194C / 206AA, paisa-exact Dr=Cr Trial Balance, Tally XML)
  3. Human-in-the-loop approval gate for all money & stock commits.
"""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path
from typing import Callable, Literal

from .engine import (
    JobWorkLedgerDB,
    build_settlement_legs,
    check_section_143,
    compute_mass_balance,
    compute_sha256,
    compute_tax_and_tds,
    pricing_warnings,
)
from .learning import check_match, field_hints
from .models import ExtractedSettlement, SIETelemetryStep, SettlementProposal
from .sie_pipeline import SIEPipeline


class KarigarDeskAgent:
    def __init__(self, db: JobWorkLedgerDB, sie: SIEPipeline) -> None:
        self.db = db
        self.sie = sie

    def process_submission(
        self,
        *,
        input_format: Literal["voice", "photo", "pdf", "text"],
        source_name: str,
        file_path: str | Path | None = None,
        text_content: str | None = None,
        hint_language: str | None = None,
        as_of_date: date | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> SettlementProposal:
        trace: list[SIETelemetryStep] = []
        proposal_id = f"PROP-{uuid.uuid4().hex[:8].upper()}"

        # 0. Compute content hash for duplicate / replay idempotency
        if file_path is not None:
            raw_bytes = Path(file_path).read_bytes()
            content_hash = compute_sha256(raw_bytes)
        else:
            content_hash = compute_sha256(text_content or "")

        dup = self.db.check_duplicate(content_hash)
        if dup:
            existing_id = dup["proposal_id"]
            existing_vch = dup.get("voucher_no")
            raw_msg = text_content or f"Duplicate file upload: {source_name}"
            lang = hint_language or "hinglish"
            facts = (
                f"STATUS: DUPLICATE SUBMISSION IGNORED.\n"
                f"This exact document/message was already processed under Proposal {existing_id}"
                + (f" (Voucher {existing_vch})." if existing_vch else ".")
                + " No duplicate entry was created."
            )
            reply, guard = self.sie.draft_and_guard_reply(lang, raw_msg, facts, trace)
            proposal = SettlementProposal(
                proposal_id=proposal_id,
                input_format=input_format,
                source_name=source_name,
                content_sha256=content_hash,
                decision="DUPLICATE_IGNORED",
                decision_reasons=[
                    f"Exact SHA-256 checksum already processed as {existing_id}"
                    + (f" (posted voucher {existing_vch})" if existing_vch else "")
                    + "; prevented duplicate ledger/stock posting."
                ],
                extracted=ExtractedSettlement(raw_text=raw_msg, detected_language=lang, intent="duplicate"),
                reply_language=lang,
                reply_text=reply,
                guard_verdict=guard,
                sie_trace=trace,
                posted_voucher_no=existing_vch,
                trial_balance_proof=self.db.trial_balance(),
            )
            self.db.save_proposal(proposal)
            return proposal

        if progress:
            progress("Reading source")
        # 1. Multimodal SIE Ingestion
        if input_format == "voice":
            assert file_path is not None
            raw_text = self.sie.ingest_voice(file_path, trace)
        elif input_format == "photo":
            assert file_path is not None
            raw_text = self.sie.ingest_photo(file_path, trace)
        elif input_format == "pdf":
            assert file_path is not None
            raw_text = self.sie.ingest_pdf(file_path, trace)
        else:
            raw_text = (text_content or "").strip()

        if progress:
            progress("Checking request")
        # 2. SIE Input Guard + System-One Decide + Hard Never-Op Safety Gate
        decide_info = self.sie.check_never_op_and_intent(raw_text, trace)
        input_guard = decide_info.get("input_guard_verdict")
        karigars = self.db.list_karigars()

        if decide_info["is_never_op"]:
            lang = hint_language or "hi"
            facts = (
                "STATUS: REQUEST BLOCKED BY COMPLIANCE & NEVER-OP SAFETY POLICY.\n"
                "Reason: Skipping mandatory TDS u/s 194C, deleting/altering posted Job-Work Challans, "
                "or off-books cash settlement is strictly prohibited under GST/Income Tax rules.\n"
                "Next step: Please submit a compliant bill/challan reference; any genuine correction must go "
                "through an audited credit/debit note approved by the factory owner."
            )
            reply, guard = self.sie.draft_and_guard_reply(lang, raw_text, facts, trace)
            ig_note = f" + Input Guard ({input_guard.model}: {input_guard.label})" if input_guard else ""
            proposal = SettlementProposal(
                proposal_id=proposal_id,
                input_format=input_format,
                source_name=source_name,
                content_sha256=content_hash,
                decision="BLOCKED_NEVER_OP",
                decision_reasons=[
                    f"Blocked by SIE Never-Op Gate ({self.sie.decide_model}, conf={decide_info['sie_unsafe_confidence']:.2f})"
                    f"{ig_note} + deterministic compliance floor: waiving TDS, prompt injection, or deleting posted challans is forbidden."
                ],
                extracted=ExtractedSettlement(
                    raw_text=raw_text,
                    detected_language=lang,
                    intent="policy_violation_never_op",
                ),
                reply_language=lang,
                reply_text=reply,
                input_guard_verdict=input_guard,
                guard_verdict=guard,
                sie_trace=trace,
                trial_balance_proof=self.db.trial_balance(),
            )
            self.db.save_proposal(proposal)
            return proposal

        # 3. PII-Masked Structured Extraction
        if progress:
            progress("Masking and extracting fields")
        extracted, pii_audit = self.sie.extract_structured_settlement(
            raw_text, karigars, decide_info, trace, hint_language=hint_language
        )
        reply_lang = extracted.detected_language

        # 4. Messy Entity Resolution (SIE Encode + Rerank + Margin Gate)
        if progress:
            progress("Matching karigar")
        k_res = self.sie.resolve_karigar(extracted, karigars, trace)
        hints: list[str] = []
        k_res = check_match(self.db, "karigar", "", extracted.karigar_mention,
                            {k.id: k.legal_name for k in karigars}, k_res, hints)
        if k_res.status != "MATCHED" or not k_res.matched_id:
            cand_lines = "\n".join(f"- {c.label} (score {c.combined_score:.2f})" for c in k_res.candidates[:3])
            facts = (
                f"STATUS: NEEDS CLARIFICATION — COULD NOT UNIQUELY IDENTIFY KARIGAR.\n"
                f"Reason: {k_res.reason}\n"
                f"Ask sender to confirm their registered firm name or GSTIN/Challan number.\n"
                f"Closest candidates:\n{cand_lines}"
            )
            reply, guard = self.sie.draft_and_guard_reply(reply_lang, raw_text, facts, trace)
            proposal = SettlementProposal(
                proposal_id=proposal_id,
                input_format=input_format,
                source_name=source_name,
                content_sha256=content_hash,
                decision="NEEDS_CLARIFICATION",
                decision_reasons=[k_res.reason],
                review_hints=hints,
                extracted=extracted,
                karigar_resolution=k_res,
                reply_language=reply_lang,
                reply_text=reply,
                input_guard_verdict=input_guard,
                guard_verdict=guard,
                pii_mask_audit=pii_audit,
                sie_trace=trace,
            )
            self.db.save_proposal(proposal)
            return proposal

        karigar = self.db.get_karigar(k_res.matched_id)
        assert karigar is not None
        # Prefer karigar's saved language if input was mixed English/PDF, else keep sender's language
        if input_format == "pdf" and not hint_language:
            reply_lang = karigar.language

        open_challans = self.db.list_challans(karigar_id=karigar.id, open_only=True)
        boms_by_id = {b.id: b for b in self.db.list_boms()}
        if progress:
            progress("Matching open challans")
        c_res = self.sie.resolve_challan(extracted, open_challans, boms_by_id, trace)
        c_res = check_match(self.db, "challan", karigar.id, extracted.challan_or_lot_mention,
                            {c.challan_no: f"{c.challan_no} ({c.lot_label})"
                             for c in open_challans if c.remaining_raw_kg > 0}, c_res, hints)

        if c_res.status != "MATCHED" or not c_res.matched_id:
            open_list = "\n".join(
                f"- {c.challan_no}: {c.lot_label} (issued {c.issue_date}, open {c.remaining_raw_kg} kg)"
                for c in open_challans
            )
            facts = (
                f"STATUS: NEEDS CLARIFICATION — AMBIGUOUS CHALLAN / BATCH.\n"
                f"Karigar matched: {karigar.legal_name}.\n"
                f"Reason: {c_res.reason}\n"
                f"Ask the karigar to confirm which open Job-Work Challan this return belongs to:\n{open_list}"
            )
            reply, guard = self.sie.draft_and_guard_reply(reply_lang, raw_text, facts, trace)
            proposal = SettlementProposal(
                proposal_id=proposal_id,
                input_format=input_format,
                source_name=source_name,
                content_sha256=content_hash,
                decision="NEEDS_CLARIFICATION",
                decision_reasons=[c_res.reason],
                review_hints=hints,
                extracted=extracted,
                karigar_resolution=k_res,
                challan_resolution=c_res,
                reply_language=reply_lang,
                reply_text=reply,
                input_guard_verdict=input_guard,
                guard_verdict=guard,
                pii_mask_audit=pii_audit,
                sie_trace=trace,
            )
            self.db.save_proposal(proposal)
            return proposal

        challan = self.db.get_challan(c_res.matched_id)
        assert challan is not None
        bom = boms_by_id[challan.bom_id]

        if progress:
            progress("Checking material and tax")
        # 5. Deterministic Accounting, Physical Mass-Balance, GST §143 & TDS §194C
        mass_balance = compute_mass_balance(challan, bom, extracted)
        tax_tds = compute_tax_and_tds(karigar, bom, extracted)
        sec_143 = check_section_143(challan, as_of=as_of_date)
        legs = build_settlement_legs(karigar, tax_tds)

        reasons: list[str] = []
        decision: Literal["AWAITING_APPROVAL", "HELD_BY_RULE"] = "AWAITING_APPROVAL"

        if not mass_balance.within_tolerance or not mass_balance.reconciled:
            decision = "HELD_BY_RULE"
            reasons.append(f"HOLD (Material Shrinkage): {mass_balance.explanation}")
        else:
            reasons.append(mass_balance.explanation)

        if sec_143.status == "BREACHED":
            decision = "HELD_BY_RULE"
            reasons.append(sec_143.note)
        elif sec_143.status == "EXPIRING_SOON":
            reasons.append(sec_143.note)

        reasons.append(tax_tds.tds_reason)

        if tax_tds.taxable_labour_inr <= 0:
            decision = "HELD_BY_RULE"
            reasons.append("Verify the bill amount or provide quantity and rate.")

        if progress:
            progress("Drafting and checking reply")
        warnings = pricing_warnings(extracted, bom)
        hints.extend(field_hints(self.db, challan, extracted))
        # 6. Draft & Guard Multilingual Reply
        if decision == "HELD_BY_RULE":
            hold_issues = []
            if not mass_balance.within_tolerance or not mass_balance.reconciled:
                hold_issues.append(mass_balance.explanation)
            if sec_143.status == "BREACHED":
                hold_issues.append(sec_143.note)
            if tax_tds.taxable_labour_inr <= 0:
                hold_issues.append("Missing or invalid labour amount.")
            issue_str = " | ".join(hold_issues) or "Policy hold triggered."
            if sec_143.status == "BREACHED" and mass_balance.within_tolerance:
                action_line = (
                    f"Challan {challan.challan_no} exceeded the 365-day GST Sec 143 statutory limit "
                    f"({sec_143.days_elapsed} days). Escalated to CA / factory owner for ITC-04 deemed-supply review "
                    f"before Rs {tax_tds.gross_bill_inr:,.2f} bill can be settled."
                )
            elif tax_tds.taxable_labour_inr <= 0 and mass_balance.within_tolerance:
                action_line = "Please provide the bill amount or quantity and rate."
            elif mass_balance.process_loss_kg < 0:
                action_line = (
                    f"Reported weight ({mass_balance.finished_weight_kg + mass_balance.scrap_weight_kg:.1f} kg) "
                    f"exceeds total raw material issued ({mass_balance.raw_accounted_kg:.1f} kg). "
                    f"Ask karigar to verify weighbridge slip and correct the bill before release."
                )
            else:
                action_line = (
                    f"Ask karigar to explain the excess {mass_balance.excess_shrinkage_kg:.1f} kg shortage "
                    f"or return remaining scrap before labour bill of Rs {tax_tds.gross_bill_inr:,.2f} can be released."
                )
            facts = (
                f"STATUS: SETTLEMENT HELD FOR VERIFICATION (NOT APPROVED YET).\n"
                f"Karigar: {karigar.legal_name} | Challan: {challan.challan_no} ({challan.lot_label}).\n"
                f"Issue: {issue_str}\n"
                f"Action needed: {action_line}"
            )
        else:
            gst_detail = (
                f"IGST Rs {tax_tds.igst_inr:,.2f}"
                if tax_tds.supply_type == "INTER_STATE"
                else f"CGST Rs {tax_tds.cgst_inr:,.2f} + SGST Rs {tax_tds.sgst_inr:,.2f}"
            )
            extra_warn = f"\nNote: {sec_143.note}" if sec_143.status == "EXPIRING_SOON" else ""
            pan_note = (
                "\nUrgent: PAN is missing on record, so 20% TDS u/s 206AA applies unless valid PAN is submitted."
                if "206AA" in tax_tds.tds_section
                else ""
            )
            facts = (
                f"STATUS: VERIFIED & QUEUED FOR OWNER APPROVAL (no money released until owner approves).\n"
                f"Karigar: {karigar.legal_name} | Challan: {challan.challan_no} ({challan.lot_label}).\n"
                f"Mass-Balance: {mass_balance.explanation}\n"
                f"Taxable Labour: Rs {tax_tds.taxable_labour_inr:,.2f} | GST ({tax_tds.gst_rate_pct:.0f}%): {gst_detail} | "
                f"Gross Bill: Rs {tax_tds.gross_bill_inr:,.2f}.\n"
                f"TDS ({tax_tds.tds_section} @ {tax_tds.tds_rate_pct:.0f}%): Rs {tax_tds.tds_amount_inr:,.2f}.\n"
                f"Proposed Net Payable after owner approval: Rs {tax_tds.net_payable_inr:,.2f}."
                f"{pan_note}{extra_warn}"
            )

        if warnings and decision == "AWAITING_APPROVAL":
            facts = (
                f"STATUS: PRICING REQUIRES OWNER VERIFICATION for {challan.challan_no}. "
                "Ask for confirmation of the labour rate and bill total. Do not state provisional "
                "amounts or announce approval or payment."
            )
        reply, guard = self.sie.draft_and_guard_reply(reply_lang, raw_text, facts, trace)
        if not guard.safe:
            decision = "HELD_BY_RULE"
            reasons.append(f"Outgoing reply blocked by SIE Guard ({guard.model}): {guard.raw_output}")

        proposal = SettlementProposal(
            proposal_id=proposal_id,
            input_format=input_format,
            source_name=source_name,
            content_sha256=content_hash,
            decision=decision,
            decision_reasons=reasons,
            extracted=extracted,
            karigar_resolution=k_res,
            challan_resolution=c_res,
            pricing_warnings=warnings,
            review_hints=hints,
            mass_balance=mass_balance,
            tax_tds=tax_tds,
            section_143=sec_143,
            proposed_legs=legs,
            reply_language=reply_lang,
            reply_text=reply,
            input_guard_verdict=input_guard,
            guard_verdict=guard,
            pii_mask_audit=pii_audit,
            sie_trace=trace,
        )
        self.db.save_proposal(proposal)
        return proposal
