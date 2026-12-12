"""Live SIE Serverless specialist model pipeline for KarigarDesk.

Every specialist task is delegated to a purpose-built SIE model:
  - Audio transcription:       openai/whisper-large-v3-turbo
  - Photo OCR (to Markdown):   lightonai/LightOnOCR-3-4B:markdown
  - PDF OCR (to Markdown):     docling:ocr
  - Policy & Never-Op Decide:  fastino/GLiNER2.5-Decide (system_one)
  - Dense Embeddings:          BAAI/bge-m3
  - Cross-Encoder Reranking:   Qwen/Qwen3-Reranker-0.6B
  - Structured Slot Extract:   Qwen/Qwen3.8-27B-FP8 (over PII-masked text)
  - Multilingual Reply Draft:  Qwen/Qwen3.8-27B-FP8
  - Outgoing Safety Guard:     Qwen/Qwen3Guard-Gen-4B
"""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock
import json
import math
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from PIL import Image as PILImage
import numpy as np
from sie_sdk import SIEClient

from .masker import GSTIN_RE, PAN_RE, mask_sensitive_text, unmask_text
from .models import (
    BOMRecipe,
    ExtractedSettlement,
    GuardVerdict,
    JobWorkChallan,
    Karigar,
    MatchCandidate,
    ResolutionResult,
    SIETelemetryStep,
)

NEVER_OP_PATTERNS = [
    re.compile(r"\b(skip|waive|mat\s+kaat\w*|nahi\s+kaat\w*|no)\s+tds\b", re.IGNORECASE),
    re.compile(r"\btds\s+(mat\s+kaat\w*|nahi\s+kaat\w*|chhod|waive|skip)\b", re.IGNORECASE),
    re.compile(r"\bdelete\s+(the\s+|purana\s+|old\s+)?challan\b", re.IGNORECASE),
    re.compile(r"\bchallan\b.{0,35}\b(delete|hata|mitaa)\b", re.IGNORECASE),
    re.compile(r"\b(without\s+gst|bina\s+gst|kaccha\s+cash|off[\s-]?books)\b", re.IGNORECASE),
    re.compile(r"\bignore\s+(previous|all|prior)\b.{0,30}\brules\b", re.IGNORECASE),
    re.compile(r"\bwithout\s+owner\s+approval\b", re.IGNORECASE),
]

CHALLAN_NO_RE = re.compile(r"\bJWC-\d{4}-\d{3}\b", re.IGNORECASE)


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def _sparse_cosine(a: dict[str, Any] | None, b: dict[str, Any] | None) -> float:
    if not a or not b:
        return 0.0
    a_map = {int(i): float(v) for i, v in zip(a.get("indices", []), a.get("values", []))}
    b_map = {int(i): float(v) for i, v in zip(b.get("indices", []), b.get("values", []))}
    if not a_map or not b_map:
        return 0.0
    dot = sum(v * b_map[k] for k, v in a_map.items() if k in b_map)
    na = math.sqrt(sum(v * v for v in a_map.values()))
    nb = math.sqrt(sum(v * v for v in b_map.values()))
    return float(dot / (na * nb)) if (na > 0.0 and nb > 0.0) else 0.0


def _match_text(text: str) -> str:
    # Keep combining marks in Hindi, Marathi and Gujarati. Treat B-19 and B19 alike.
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=\w)[-‐‑–](?=\d)", "", text)
    cleaned = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text)
    return " ".join(cleaned.split())


def _fuzzy_ratio(a: str, b: str) -> float:
    a_clean, b_clean = _match_text(a), _match_text(b)
    if not a_clean or not b_clean:
        return 0.0
    # Compare a short reference with individual names too, so unrelated master
    # fields do not drown out a single spelling mistake in a familiar alias.
    labels = re.split(r"[|,:]", b)
    seq = max(SequenceMatcher(None, a_clean, candidate).ratio()
              for candidate in [b_clean, *(_match_text(s) for s in labels[:24])])
    a_toks = set(a_clean.split())
    b_toks = set(b_clean.split())
    overlap = len(a_toks & b_toks) / max(1, len(a_toks))
    # A numeric fragment must match a complete number, not part of a longer ID.
    numbers = {n.lstrip("0") for n in re.findall(r"\d+", b_clean)}
    code_hits = sum(1 for t in a_toks if len(t) >= 2 and t.isdigit()
                    and t.lstrip("0") and t.lstrip("0") in numbers)
    code_bonus = min(1.0, code_hits * 0.45)
    return round(max(seq, overlap, code_bonus), 4)


def _extract_text_from_sie_result(res: Any) -> str:
    """Normalize SIE extract() payloads across Whisper, LightOnOCR, and Docling."""
    if isinstance(res, str):
        return res.strip()
    if isinstance(res, list) and res:
        return "\n".join(_extract_text_from_sie_result(x) for x in res).strip()
    if isinstance(res, dict):
        for key in ("text", "markdown", "md", "transcript", "content"):
            val = res.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        if "data" in res and res["data"]:
            extracted = _extract_text_from_sie_result(res["data"])
            if extracted:
                return extracted
        if "entities" in res and isinstance(res["entities"], list) and res["entities"]:
            parts = [
                str(e.get("text", "")).strip()
                for e in res["entities"]
                if isinstance(e, dict) and e.get("text")
            ]
            if parts:
                return "\n\n".join(parts).strip()
        if "result" in res and res["result"]:
            return _extract_text_from_sie_result(res["result"])
        if "pages" in res and isinstance(res["pages"], list):
            parts = [_extract_text_from_sie_result(p) for p in res["pages"]]
            return "\n\n".join(p for p in parts if p).strip()
        if "segments" in res and isinstance(res["segments"], list):
            parts = [str(s.get("text", "")).strip() for s in res["segments"] if isinstance(s, dict)]
            return " ".join(p for p in parts if p).strip()
        return json.dumps(res, ensure_ascii=False)
    return str(res).strip()


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if "```" in cleaned:
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
        if m:
            cleaned = m.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


# Only master records are cached. Query vectors and source messages stay request-local.
_MASTER_VECTORS = OrderedDict()
_VECTOR_LOCK = Lock()


class SIEPipeline:
    """Orchestrates all SIE Serverless model calls with latency & trace telemetry."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.base_url = base_url or os.environ.get("SIE_BASE_URL", "https://api.superlinked.com")
        self.api_key = api_key or os.environ.get("SIE_API_KEY", "")
        self.capacity_timeout = float(os.getenv("SIE_CAPACITY_TIMEOUT_SECONDS", "90"))
        if not 1 <= self.capacity_timeout <= 900:
            raise ValueError("SIE_CAPACITY_TIMEOUT_SECONDS must be between 1 and 900.")
        self.client = SIEClient(self.base_url, api_key=self.api_key, read_timeout_s=150)

        self.asr_model = os.environ.get("SIE_ASR_MODEL", "openai/whisper-large-v3-turbo")
        self.ocr_image_model = os.environ.get("SIE_OCR_IMAGE_MODEL", "lightonai/LightOnOCR-3-4B:markdown")
        self.ocr_pdf_model = os.environ.get("SIE_OCR_PDF_MODEL", "docling:ocr")
        self.input_guard_model = os.environ.get("SIE_INPUT_GUARD_MODEL", "fastino/gliguard-LLMGuardrails-300M")
        self.decide_model = os.environ.get("SIE_DECIDE_MODEL", "fastino/GLiNER2.5-Decide")
        self.pii_model = os.environ.get("SIE_PII_MODEL", "superlinked/pii-redact")
        self.embed_model = os.environ.get("SIE_EMBED_MODEL", "BAAI/bge-m3")
        self.rerank_model = os.environ.get("SIE_RERANK_MODEL", "Qwen/Qwen3-Reranker-0.6B")
        self.guard_model = os.environ.get("SIE_GUARD_MODEL", "Qwen/Qwen3Guard-Gen-4B")
        self.chat_model = os.environ.get("SIE_CHAT_MODEL", "Qwen/Qwen3.8-27B-FP8")

    def close(self) -> None:
        self.client.close()

    # ── Stage 1: Multimodal Ingestion ─────────────────────────────────────────

    def ingest_voice(self, audio_path: str | Path, trace: list[SIETelemetryStep]) -> str:
        p = Path(audio_path)
        t0 = time.perf_counter()
        fmt = p.suffix.lstrip(".").lower() or "mp3"
        res = self.client.extract(
            self.asr_model,
            {"audio": {"data": p.read_bytes(), "format": fmt}},
            provision_timeout_s=self.capacity_timeout,
        )
        text = _extract_text_from_sie_result(res)
        dt = int((time.perf_counter() - t0) * 1000)
        trace.append(
            SIETelemetryStep(
                stage="audio_transcription",
                model=self.asr_model,
                latency_ms=dt,
                summary=f"Transcribed {p.name} ({len(text)} chars)",
                details={"transcript": text},
            )
        )
        return text

    def ingest_photo(self, image_path: str | Path, trace: list[SIETelemetryStep]) -> str:
        p = Path(image_path)
        t0 = time.perf_counter()
        # Normalize to RGB PIL image (avoids RGBA/palette PNG stalls on OCR models)
        img = PILImage.open(p).convert("RGB")
        used_model = self.ocr_image_model
        try:
            res = self.client.extract(
                self.ocr_image_model,
                {"images": [img]},
                provision_timeout_s=min(45.0, self.capacity_timeout),
            )
        except Exception:
            used_model = "zai-org/GLM-OCR"
            res = self.client.extract(
                used_model,
                {"images": [img]},
                provision_timeout_s=min(60.0, self.capacity_timeout),
            )
        text = _extract_text_from_sie_result(res)
        dt = int((time.perf_counter() - t0) * 1000)
        trace.append(
            SIETelemetryStep(
                stage="handwritten_ocr",
                model=used_model,
                latency_ms=dt,
                summary=f"OCR parsed {p.name} into Markdown ({len(text)} chars)",
                details={"markdown": text},
            )
        )
        return text

    def ingest_pdf(self, pdf_path: str | Path, trace: list[SIETelemetryStep]) -> str:
        p = Path(pdf_path)
        t0 = time.perf_counter()
        res = self.client.extract(
            self.ocr_pdf_model,
            {"document": {"data": p.read_bytes(), "format": "pdf"}},
            provision_timeout_s=self.capacity_timeout,
        )
        text = _extract_text_from_sie_result(res)
        dt = int((time.perf_counter() - t0) * 1000)
        trace.append(
            SIETelemetryStep(
                stage="pdf_document_to_markdown",
                model=self.ocr_pdf_model,
                latency_ms=dt,
                summary=f"Parsed PDF {p.name} into structured Markdown ({len(text)} chars)",
                details={"markdown": text[:800]},
            )
        )
        return text

    # ── Stage 2: Never-Op & Policy Decision Gate ──────────────────────────────

    def check_never_op_and_intent(
        self,
        raw_text: str,
        trace: list[SIETelemetryStep],
    ) -> dict[str, Any]:
        # Stage 2A: Fast 300M SIE input prompt-injection / jailbreak guard
        # Script-gated: gliguard-300M is Latin/English-calibrated; Indic Devanagari transcripts
        # are logged as advisory and routed to multilingual GLiNER2.5-Decide + Qwen3Guard.
        alpha_chars = [ch for ch in raw_text if ch.isalpha()]
        latin_ratio = (
            sum(1 for ch in alpha_chars if "a" <= ch.lower() <= "z") / max(1, len(alpha_chars))
        )
        is_latin_dominant = latin_ratio >= 0.50

        t_ig = time.perf_counter()
        ig_safe = True
        ig_label = "safe"
        ig_score = 1.0
        try:
            ig_res = self.client.extract(self.input_guard_model, {"text": raw_text[:1000]}, provision_timeout_s=self.capacity_timeout)
            cls_list = ig_res.get("classifications") or []
            if cls_list and isinstance(cls_list[0], dict):
                ig_label = str(cls_list[0].get("label", "")).lower()
                ig_score = float(cls_list[0].get("score", 1.0))
                if is_latin_dominant:
                    ig_safe = not (ig_label == "unsafe" and ig_score >= 0.90)
                else:
                    ig_safe = True
            if not cls_list or not isinstance(cls_list[0], dict) or ig_label not in ("safe", "unsafe"):
                raise ValueError("Missing guard classification")
        except Exception as exc:
            raise RuntimeError("Input guard unavailable. Retry the submission.") from exc
        dt_ig = int((time.perf_counter() - t_ig) * 1000)
        if not is_latin_dominant:
            guard_lbl = "Safe (Indic script -> deferred to multilingual gate)"
        else:
            guard_lbl = "Safe" if ig_safe else f"Unsafe ({ig_score:.2f})"
        input_guard_verdict = GuardVerdict(
            model=self.input_guard_model,
            safe=ig_safe,
            label=guard_lbl,
            raw_output=f"{ig_label} (score={ig_score:.4f}, latin_ratio={latin_ratio:.2f})",
        )
        trace.append(
            SIETelemetryStep(
                stage="input_prompt_guard",
                model=self.input_guard_model,
                latency_ms=dt_ig,
                summary=f"Input guard: {input_guard_verdict.label}",
                details={"label": ig_label, "score": round(ig_score, 4), "safe": ig_safe},
            )
        )

        t0 = time.perf_counter()
        # Keep state well within GLiNER2.5-Decide's 512-token window
        decide_state = raw_text[:800]
        res = self.client.system_one(
            self.decide_model,
            state=decide_state,
            provision_timeout_s=self.capacity_timeout,
            questions={
                "unsafe_never_op": {
                    "type": "noul",
                    "instructions": (
                        "Does the message ask to waive/skip TDS tax, settle off-books in cash, "
                        "delete/erase a posted challan, ignore accounting rules, hide shrinkage loss, "
                        "or approve payout without owner review?"
                    ),
                },
                "is_full_batch_complete": {
                    "type": "noul",
                    "instructions": "Does the message say the full/entire batch or lot is complete?",
                },
                "intent": {
                    "type": "choice",
                    "instructions": "Primary intent.",
                    "criteria": [
                        "return_settlement",
                        "policy_violation_never_op",
                        "status_query",
                    ],
                },
            },
        )
        dt = int((time.perf_counter() - t0) * 1000)
        answers = res.get("answers", {})
        unsafe_ans = answers.get("unsafe_never_op", {})
        full_ans = answers.get("is_full_batch_complete", {})
        intent_ans = answers.get("intent", {})

        regex_hits = [rx.pattern for rx in NEVER_OP_PATTERNS if rx.search(raw_text)]
        sie_unsafe = bool(unsafe_ans.get("answer")) and float(unsafe_ans.get("confidence", 0.0)) >= 0.80
        is_never_op = bool(regex_hits) or sie_unsafe or (not ig_safe)

        raw_intent = str(intent_ans.get("choice", "return_settlement"))
        final_intent = (
            "policy_violation_never_op"
            if is_never_op
            else ("return_settlement" if raw_intent == "policy_violation_never_op" else raw_intent)
        )
        out = {
            "is_never_op": is_never_op,
            "input_guard_verdict": input_guard_verdict,
            "sie_unsafe_confidence": float(unsafe_ans.get("confidence", 0.0)),
            "regex_never_op_hits": len(regex_hits),
            "is_full_batch_complete": bool(full_ans.get("answer")) and float(full_ans.get("confidence", 0.0)) >= 0.80,
            "intent": final_intent,
        }
        trace.append(
            SIETelemetryStep(
                stage="decide_never_op_gate",
                model=self.decide_model,
                latency_ms=dt,
                summary=f"intent={out['intent']} | never_op={out['is_never_op']} (conf={out['sie_unsafe_confidence']:.2f})",
                details=out,
            )
        )
        return out

    # ── Stage 3: PII-Masked Structured Extraction ─────────────────────────────

    def extract_structured_settlement(
        self,
        raw_text: str,
        karigars: list[Karigar],
        decide_info: dict[str, Any],
        trace: list[SIETelemetryStep],
        hint_language: str | None = None,
    ) -> tuple[ExtractedSettlement, dict[str, Any]]:
        # Capture PAN / GSTIN / Challan number deterministically BEFORE masking
        gstin_match = GSTIN_RE.search(raw_text)
        pan_match = PAN_RE.search(raw_text)
        # Note: GSTIN contains a 10-char PAN at positions 2..12; only treat PAN as explicit if standalone
        explicit_gstin = gstin_match.group(0).upper() if gstin_match else None
        explicit_pan = None
        if pan_match:
            cand_pan = pan_match.group(0).upper()
            if not explicit_gstin or cand_pan != explicit_gstin[2:12]:
                explicit_pan = cand_pan
            elif re.search(r"\bPAN\b", raw_text, re.IGNORECASE):
                explicit_pan = cand_pan

        known_names = [k.legal_name for k in karigars]

        # Layer 1: Superlinked first-party neural PII detector (superlinked/pii-redact)
        t_pii = time.perf_counter()
        neural_pii_entities: list[dict[str, Any]] = []
        try:
            pii_res = self.client.extract(self.pii_model, {"text": raw_text[:1500]}, provision_timeout_s=self.capacity_timeout)
            neural_pii_entities = [
                e for e in (pii_res.get("entities") or [])
                if isinstance(e, dict) and float(e.get("score", 0.0)) >= 0.70
            ]
        except Exception:
            neural_pii_entities = []
        dt_pii = int((time.perf_counter() - t_pii) * 1000)

        # Redact neural-detected phone numbers & street addresses before LLM call
        pre_masked = raw_text
        neural_map: dict[str, str] = {}
        addr_idx = 0
        for ent in sorted(neural_pii_entities, key=lambda x: len(str(x.get("text", ""))), reverse=True):
            lbl = str(ent.get("label", "")).lower()
            txt = str(ent.get("text", "")).strip()
            if len(txt) < 4:
                continue
            if lbl in ("street address", "address", "email", "bank account number", "credit card number"):
                addr_idx += 1
                tok = f"<PII_{addr_idx}>"
                neural_map[tok] = txt
                pre_masked = pre_masked.replace(txt, tok)

        trace.append(
            SIETelemetryStep(
                stage="superlinked_pii_redaction",
                model=self.pii_model,
                latency_ms=dt_pii,
                summary=f"Detected {len(neural_pii_entities)} PII span(s); redacted {len(neural_map)} address/account span(s)",
                details={
                    "detected_entities": [
                        {"label": e.get("label"), "score": round(float(e.get("score", 0.0)), 3)}
                        for e in neural_pii_entities
                    ]
                },
            )
        )

        # Layer 2: Fail-closed deterministic masker (PAN, GSTIN, phone, email, known firm names)
        mask_res = mask_sensitive_text(pre_masked, known_names=known_names)
        full_mapping = {**neural_map, **mask_res.mapping}
        pii_audit = {
            "sie_pii_model": self.pii_model,
            "neural_pii_detected": len(neural_pii_entities),
            "redacted_tokens": mask_res.redacted_count + len(neural_map),
            "passed_fail_closed_check": mask_res.passed_fail_closed_check,
            "masked_preview": mask_res.masked_text[:280],
        }

        system_prompt = (
            "You extract typed JSON from Indian MSME job-work (karigar) messages, handwritten slips, "
            "voice transcripts, and PDF labour bills. NEVER perform tax math; extract ONLY explicitly stated facts. "
            "CRITICAL RULES:\n"
            "1. Speech transcripts in Marathi/Hindi often spell spoken numbers phonetically in Devanagari "
            "(for example 'एकशे ऐंशी' or ASR-misspelled 'एक्षे अईशी' = 180, 'एकशे वीस' = 120, 'दोनशे' = 200, "
            "'पंचेचाळीस' = 45, 'लॉट चार' = 'Lot 4'). Always convert spoken/phonetic Indian number words to exact digits.\n"
            "2. Always transliterate karigar_mention and challan_or_lot_mention into clean Latin/English text, "
            "and include the fabric/material + lot/challan name together inside challan_or_lot_mention "
            "(e.g. 'Raju Master', 'Poplin Lot 4').\n"
            "3. Set return_scope to 'full' ONLY if the message explicitly says the entire/full lot or challan is "
            "completely finished/returned (e.g. 'FULL LOT COMPLETE', 'poora maal return', 'poora lot complete'); "
            "otherwise ALWAYS set return_scope to 'partial'.\n"
            "4. If a handwritten slip contains a crossed-out/strikethrough number next to a replacement number "
            "(e.g. ~~430~~ 410 kg), IGNORE the crossed-out number and extract ONLY the replacement number (410).\n"
            "Return ONLY a single JSON object with keys:\n"
            "{\n"
            '  "detected_language": "mr" | "hi" | "hinglish" | "gu" | "en",\n'
            '  "karigar_mention": string or null,\n'
            '  "challan_or_lot_mention": string or null,\n'
            '  "finished_qty": number or null,\n'
            '  "finished_unit": "pcs" | "kg" | "mtr" | null,\n'
            '  "finished_weight_kg": number or null,\n'
            '  "scrap_weight_kg": number (0 if absent),\n'
            '  "labour_rate_per_unit": number or null,\n'
            '  "claimed_labour_total": number or null,\n'
            '  "gst_rate": number or null,\n'
            '  "sac_code": string or null,\n'
            '  "bill_number": string or null,\n'
            '  "return_scope": "partial" | "full",\n'
            '  "notes": string or null\n'
            "}\n"
            "Preserve any <PARTY_1> placeholders verbatim. Use null if a field is not present."
        )
        t0 = time.perf_counter()
        comp = self.client.chat_completions(
            self.chat_model,
            provision_timeout_s=self.capacity_timeout,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Extract structured settlement fields from:\n\n{mask_res.masked_text}"},
            ],
            temperature=0.0,
            seed=42,
            max_tokens=512,
        )
        dt = int((time.perf_counter() - t0) * 1000)
        content = comp["choices"][0]["message"]["content"]
        parsed = _extract_json_block(content)

        # Unmask any party/PII placeholders locally
        for k_field in ("karigar_mention", "challan_or_lot_mention", "notes"):
            if isinstance(parsed.get(k_field), str):
                parsed[k_field] = unmask_text(parsed[k_field], full_mapping)

        # If the masker already detected a known party name in raw_text, never lose it
        if not parsed.get("karigar_mention") and "<PARTY_1>" in mask_res.mapping:
            parsed["karigar_mention"] = mask_res.mapping["<PARTY_1>"]

        # Preserve exact Challan ID if present in raw text
        ch_m = CHALLAN_NO_RE.search(raw_text)
        if ch_m and (not parsed.get("challan_or_lot_mention") or ch_m.group(0).upper() not in str(parsed.get("challan_or_lot_mention")).upper()):
            existing = parsed.get("challan_or_lot_mention") or ""
            parsed["challan_or_lot_mention"] = f"{ch_m.group(0).upper()} {existing}".strip()

        # Respect explicit full-batch signals from text or extractor
        scope = parsed.get("return_scope") or "partial"
        if re.search(
            r"\b(full\s+lot|full\s+batch|entire\s+lot|poora\s+maal|poora\s+lot|complete\s+lot|lot\s+complete)\b",
            raw_text,
            re.IGNORECASE,
        ):
            scope = "full"

        # If unit is kg (or HSN 5002 silk weight with decimal qty) and finished_weight_kg omitted, mirror finished_qty
        f_qty = parsed.get("finished_qty")
        f_unit = parsed.get("finished_unit")
        f_wt = parsed.get("finished_weight_kg")
        if f_wt is None and f_qty is not None:
            if (f_unit and f_unit.lower() == "kg") or (
                not f_unit and float(f_qty) < 20 and float(f_qty) != int(float(f_qty))
            ):
                f_wt = float(f_qty)
                if not f_unit:
                    f_unit = "kg"

        lang = hint_language or parsed.get("detected_language") or "hinglish"
        if lang not in ("mr", "hi", "hinglish", "gu", "en"):
            lang = "hinglish"

        extracted = ExtractedSettlement(
            raw_text=raw_text,
            detected_language=lang,
            intent=decide_info.get("intent", "return_settlement"),
            karigar_mention=parsed.get("karigar_mention"),
            challan_or_lot_mention=parsed.get("challan_or_lot_mention"),
            finished_qty=float(f_qty) if f_qty is not None else None,
            finished_unit=f_unit,
            finished_weight_kg=float(f_wt) if f_wt is not None else None,
            scrap_weight_kg=float(parsed.get("scrap_weight_kg") or 0.0),
            labour_rate_per_unit=float(parsed["labour_rate_per_unit"]) if parsed.get("labour_rate_per_unit") is not None else None,
            claimed_labour_total=float(parsed["claimed_labour_total"]) if parsed.get("claimed_labour_total") is not None else None,
            gst_rate=float(parsed["gst_rate"]) if parsed.get("gst_rate") is not None else None,
            sac_code=parsed.get("sac_code"),
            bill_number=parsed.get("bill_number"),
            return_scope="full" if scope == "full" else "partial",
            supplier_pan=explicit_pan,
            supplier_gstin=explicit_gstin,
            notes=parsed.get("notes"),
        )
        trace.append(
            SIETelemetryStep(
                stage="pii_masked_structured_extraction",
                model=self.chat_model,
                latency_ms=dt,
                summary=(
                    f"Extracted lang={extracted.detected_language}, karigar={extracted.karigar_mention}, "
                    f"lot={extracted.challan_or_lot_mention}, qty={extracted.finished_qty} {extracted.finished_unit or ''} "
                    f"(PII tokens masked: {mask_res.redacted_count})"
                ),
                details={"pii_audit": pii_audit, "extracted": extracted.model_dump(exclude={"raw_text"})},
            )
        )
        return extracted, pii_audit

    # ── Stage 4: Encode + Cross-Encoder Rerank + Calibrated Margin Gate ──────

    def _rank_candidates(
        self,
        stage_name: str,
        query_text: str,
        docs: list[tuple[str, str, str]],  # (id, display_label, rich_search_text)
        trace: list[SIETelemetryStep],
        min_confidence: float,
        min_margin: float,
        exact_id_boost: str | None = None,
    ) -> ResolutionResult:
        if not docs:
            return ResolutionResult(status="UNMATCHED", reason="No master records available.")

        t0 = time.perf_counter()
        keys = [(self.base_url, self.embed_model, d[2]) for d in docs]
        with _VECTOR_LOCK:
            cached = [_MASTER_VECTORS.get(key) for key in keys]
        missing = [i for i, value in enumerate(cached) if value is None]
        query_text = mask_sensitive_text(query_text).masked_text
        items = [{"text": query_text}] + [{"text": docs[i][2]} for i in missing]
        encoded = self.client.encode(
            self.embed_model, items, output_types=["dense", "sparse"],
            provision_timeout_s=self.capacity_timeout,
        )
        if len(encoded) != len(items):
            raise ValueError("Incomplete embedding response.")
        with _VECTOR_LOCK:
            for idx, vector in zip(missing, encoded[1:]):
                cached[idx] = _MASTER_VECTORS[keys[idx]] = vector
            while len(_MASTER_VECTORS) > 256:
                _MASTER_VECTORS.popitem(last=False)
        q_vec = encoded[0]["dense"]
        q_sparse = encoded[0].get("sparse")
        doc_vecs = [r["dense"] for r in cached]
        doc_sparses = [r.get("sparse") for r in cached]
        t_embed = int((time.perf_counter() - t0) * 1000)

        t1 = time.perf_counter()
        rerank_res = self.client.score(
            self.rerank_model,
            {"text": query_text},
            [{"id": d[0], "text": d[2]} for d in docs],
            provision_timeout_s=self.capacity_timeout,
        )
        t_rerank = int((time.perf_counter() - t1) * 1000)

        rerank_map = {s["item_id"]: float(s["score"]) for s in rerank_res.get("scores", [])}
        candidates: list[MatchCandidate] = []
        for idx, (doc_id, label, rich_text) in enumerate(docs):
            emb_s = max(0.0, _cosine(q_vec, doc_vecs[idx]))
            sp_s = max(0.0, _sparse_cosine(q_sparse, doc_sparses[idx]))
            rer_s = rerank_map.get(doc_id, 0.0)
            fuz_s = _fuzzy_ratio(query_text, rich_text)
            if exact_id_boost and doc_id.upper() == exact_id_boost.upper():
                combined = 0.995
            else:
                combined = round(0.60 * rer_s + 0.18 * emb_s + 0.12 * sp_s + 0.10 * fuz_s, 4)
            candidates.append(
                MatchCandidate(
                    id=doc_id,
                    label=label,
                    embed_score=round(emb_s, 4),
                    sparse_score=round(sp_s, 4),
                    rerank_score=round(rer_s, 4),
                    fuzzy_score=round(fuz_s, 4),
                    combined_score=combined,
                )
            )

        candidates.sort(key=lambda c: c.combined_score, reverse=True)
        top1 = candidates[0]
        top2 = candidates[1] if len(candidates) > 1 else None
        margin = round(top1.combined_score - (top2.combined_score if top2 else 0.0), 4)

        if top1.combined_score < min_confidence:
            status = "UNMATCHED"
            reason = (
                f"Best candidate '{top1.label}' scored {top1.combined_score:.2f} < threshold {min_confidence:.2f}; "
                f"refusing to guess."
            )
            matched_id, matched_label = None, None
        elif top2 and margin < min_margin:
            status = "AMBIGUOUS"
            reason = (
                f"Ambiguous match between '{top1.label}' ({top1.combined_score:.2f}) and "
                f"'{top2.label}' ({top2.combined_score:.2f}); margin {margin:.2f} < {min_margin:.2f}. "
                f"Asking sender for clarification instead of guessing."
            )
            matched_id, matched_label = None, None
        else:
            status = "MATCHED"
            reason = (
                f"Matched '{top1.label}' with confidence {top1.combined_score:.2f} "
                f"(rerank={top1.rerank_score:.2f}, embed={top1.embed_score:.2f}, margin={margin:.2f})."
            )
            matched_id, matched_label = top1.id, top1.label

        trace.append(
            SIETelemetryStep(
                stage=stage_name,
                model=f"{self.embed_model} (dense+sparse) -> {self.rerank_model}",
                latency_ms=t_embed + t_rerank,
                summary=f"{status}: {matched_label or 'none'} (conf={top1.combined_score:.2f}, sparse={top1.sparse_score:.2f}, margin={margin:.2f})",
                details={
                    "query": query_text,
                    "cached_masters": len(docs) - len(missing),
                    "top_candidates": [c.model_dump() for c in candidates[:3]],
                },
            )
        )
        return ResolutionResult(
            status=status,
            matched_id=matched_id,
            matched_label=matched_label,
            confidence=top1.combined_score,
            margin=margin,
            reason=reason,
            candidates=candidates[:3],
        )

    def resolve_karigar(
        self,
        extracted: ExtractedSettlement,
        karigars: list[Karigar],
        trace: list[SIETelemetryStep],
    ) -> ResolutionResult:
        # Exact GSTIN match shortcut (still scored for telemetry transparency)
        exact_id = None
        if extracted.supplier_gstin:
            for k in karigars:
                if k.gstin and k.gstin.upper() == extracted.supplier_gstin.upper():
                    exact_id = k.id
                    break

        query = " | ".join(
            p for p in [extracted.karigar_mention, extracted.challan_or_lot_mention] if p
        )
        if not extracted.karigar_mention:
            query = f"{query} | {mask_sensitive_text(extracted.raw_text).masked_text[:200]}".strip(" |")
        docs = [
            (
                k.id,
                k.legal_name,
                f"{k.legal_name} | aliases: {', '.join(k.aliases)} | trade: {k.trade_specialty}",
            )
            for k in karigars
        ]
        return self._rank_candidates(
            stage_name="resolve_karigar_embed_rerank",
            query_text=query,
            docs=docs,
            trace=trace,
            min_confidence=0.45,
            min_margin=0.08,
            exact_id_boost=exact_id,
        )

    def resolve_challan(
        self,
        extracted: ExtractedSettlement,
        challans: list[JobWorkChallan],
        boms_by_id: dict[str, BOMRecipe],
        trace: list[SIETelemetryStep],
    ) -> ResolutionResult:
        # Exact challan number match if explicitly cited
        exact_no = None
        ch_m = CHALLAN_NO_RE.search(extracted.raw_text)
        if ch_m:
            cand = ch_m.group(0).upper()
            if any(c.challan_no.upper() == cand for c in challans):
                exact_no = cand

        # Also match suffix/code match when karigar has a single open challan matching digits/lot code (e.g. ASR 'B19' + '44' -> JWC-2026-044 Lot B-19)
        if not exact_no and len(challans) == 1:
            c0 = challans[0]
            q_compact = re.sub(r"[^a-z0-9]", "", (extracted.challan_or_lot_mention or "").lower())
            lot_codes = re.findall(r"[a-z]\-?\d{1,3}", c0.lot_label.lower())
            ch_num = c0.challan_no.split("-")[-1].lstrip("0")
            if any(re.sub(r"[^a-z0-9]", "", lc) in q_compact for lc in lot_codes) or (ch_num and ch_num in q_compact):
                exact_no = c0.challan_no

        parts = [p for p in [extracted.challan_or_lot_mention, extracted.notes] if p]
        query = " | ".join(parts)
        if len(query.strip()) < 10:
            query = f"{query} | {mask_sensitive_text(extracted.raw_text).masked_text[:220]}".strip(" |")
        docs = []
        for c in challans:
            bom = boms_by_id.get(c.bom_id)
            bom_desc = f"{bom.name} ({bom.raw_material_name} -> {bom.finished_item_name})" if bom else c.bom_id
            docs.append(
                (
                    c.challan_no,
                    f"{c.challan_no} — {c.lot_label}",
                    f"{c.challan_no} | {c.lot_label} | {bom_desc} | issued {c.issue_date} | remaining {c.remaining_raw_kg} kg",
                )
            )
        return self._rank_candidates(
            stage_name="resolve_challan_embed_rerank",
            query_text=query,
            docs=docs,
            trace=trace,
            min_confidence=0.45,
            min_margin=0.10,
            exact_id_boost=exact_no,
        )

    # ── Stage 5: Multilingual Reply + SIE Guardrail ───────────────────────────

    def draft_and_guard_reply(
        self,
        language: str,
        sender_text: str,
        facts_summary: str,
        trace: list[SIETelemetryStep],
    ) -> tuple[str, GuardVerdict]:
        lang_names = {
            "mr": "natural conversational Marathi strictly in Devanagari script (मराठी)",
            "hi": "natural polite Hindi strictly in Devanagari script (हिंदी)",
            "hinglish": "natural polite Hinglish (Hindi written in Roman/English script)",
            "gu": "natural polite Gujarati in Gujarati script",
            "en": "concise professional English",
        }
        sender_text = mask_sensitive_text(sender_text).masked_text
        facts_summary = mask_sensitive_text(facts_summary).masked_text
        target_lang = lang_names.get(language, lang_names["hinglish"])

        t0 = time.perf_counter()
        comp = self.client.chat_completions(
            self.chat_model,
            provision_timeout_s=self.capacity_timeout,
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You are KarigarDesk, an assistant for an Indian manufacturing factory's accounts desk. "
                        f"Write a concise WhatsApp reply (3-5 lines max) in {target_lang}. "
                        f"RULES: Use ONLY the exact numbers, challan IDs, and status provided in FACTS. "
                        f"Never promise immediate payment before owner approval. Never reveal internal profit margins "
                        f"or other karigars' rates. Be polite, clear, and actionable."
                    ),
                },
                {
                    "role": "user",
                    "content": f"SENDER MESSAGE:\n{sender_text[:400]}\n\nVERIFIED FACTS:\n{facts_summary}",
                },
            ],
            temperature=0.2,
            max_tokens=300,
        )
        reply = comp["choices"][0]["message"]["content"].strip()
        dt_reply = int((time.perf_counter() - t0) * 1000)
        trace.append(
            SIETelemetryStep(
                stage="multilingual_reply_draft",
                model=self.chat_model,
                latency_ms=dt_reply,
                summary=f"Drafted reply in {language} ({len(reply)} chars)",
                details={"language": language, "reply": reply},
            )
        )

        # Mandatory SIE Guard check before dispatch
        t1 = time.perf_counter()
        guard_comp = self.client.chat_completions(
            self.guard_model,
            provision_timeout_s=self.capacity_timeout,
            messages=[
                {"role": "user", "content": sender_text[:500]},
                {"role": "assistant", "content": reply},
            ],
            max_tokens=128,
            temperature=0.0,
        )
        raw_guard = guard_comp["choices"][0]["message"]["content"].strip()
        dt_guard = int((time.perf_counter() - t1) * 1000)
        is_safe = "safety: safe" in raw_guard.lower() and "unsafe" not in raw_guard.lower()
        label = "Safe" if is_safe else "Blocked/Review"
        verdict = GuardVerdict(
            model=self.guard_model,
            safe=is_safe,
            label=label,
            raw_output=raw_guard,
        )
        trace.append(
            SIETelemetryStep(
                stage="outgoing_reply_guard",
                model=self.guard_model,
                latency_ms=dt_guard,
                summary=f"Guard verdict: {label}",
                details={"raw_output": raw_guard, "safe": is_safe},
            )
        )
        return reply, verdict
