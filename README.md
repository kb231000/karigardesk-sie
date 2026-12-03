Workflow: An Indian MSME factory owner/accountant settling outsourced *karigar* (job-work) batches — today done manually by cross-checking WhatsApp voice notes, handwritten return slips (*parchis*), PDF labour bills, BOM wastage norms, GST Section 143 return clocks, and TDS Section 194C rules in Tally.
Input: Marathi voice notes (`.mp3`), photos of handwritten return slips (`.png`), PDF inter-state GST labour invoices (`.pdf`), and Hinglish/Hindi WhatsApp texts (4 input formats across Marathi, Hindi, Hinglish, and English).
Action: Ingests and resolves messy karigar/lot mentions via SIE specialist models, audits physical material mass-balance and statutory tax/TDS rules deterministically, holds excessive shrinkage or asks when batches are ambiguous, blocks compliance violations (*Never-Ops*), pauses every money-committing write for human approval, posts balanced double-entry + stock vouchers, exports TallyPrime XML, and sends an SIE-guarded reply in the karigar's language.
Proof: Every approved settlement emits structured JSON alongside two mathematically checked invariants — an exact-paisa Accounting Trial Balance (`ΣDr == ΣCr`, `difference_paise == 0`, `balanced: true`) and a Physical Mass-Balance (`Issued Raw kg == Finished kg + Scrap kg + Process Loss kg`, `reconciled: true`) — plus SHA-256 duplicate protection and Tally-compatible XML.

> Superlinked has permission to republish this project as an example.
>
> **Status: Work in Progress (WIP — not complete yet).** Core deterministic accounting/mass-balance engine, 5 multi-format fixtures, FastAPI + web UI workbench, and SIE Serverless model wiring are implemented and pushed; end-to-end calibration, additional edge-case tests, and demo video recording are still in progress before the December 7 deadline.

---

# KarigarDesk — SIE-Powered Indian Job-Work Settlement Agent

**Track 1: Agentic Businesses in India · Superlinked × GeekRoom Infer-a-Thon**

Billions of dollars of Indian textiles (Surat, Bhiwandi, Ichalkaranji), garments (Tiruppur), jewellery, and CNC metalworking run on **outsourced job-work (GST Section 143 / ITC-04)**. Raw material goes out on a Job-Work Challan; weeks later, finished pieces + cutting scrap come back accompanied by a Marathi voice note, a photographed handwritten *parchi*, or a PDF labour bill.

**KarigarDesk** turns that messy multilingual stream into a **verified, human-approved, double-entry & mass-balance-reconciled settlement** without anyone retyping a single line.

---

## Closest Existing Products — and What KarigarDesk Handles That They Don't

| Closest Existing Products | What They Expect Today | What KarigarDesk Handles That They Don't |
|---|---|---|
| **TallyPrime (Job Work module)**, **Busy Accounting**, **Katana MRP** | Clean typed English Job-Work In/Out vouchers, exact master dropdown selections, manual BOM yield checks, and manual TDS §194C / §206AA & GST §143 tracking | 1. Ingests **Marathi voice notes + handwritten *parchi* photos + PDF labour bills + Hinglish WhatsApp messages** natively via SIE.<br>2. Resolves vernacular references (*"Raju master, poplin lot 4"*) using **SIE `Encode` + `Score` cross-encoder reranking with a calibrated margin gate** — refusing to guess when two open challans are close.<br>3. Enforces **physical mass-balance shrinkage holds**, **TDS §194C (₹30k single / ₹1L FY aggregate, 1% vs 2% by PAN 4th letter, 20% u/s 206AA when PAN is missing)**, and **GST §143 365-day ITC-04 expiry alerts** deterministically.<br>4. Replies to the karigar in **their own language** (Marathi/Hindi/Hinglish), screened by **SIE Guard** before dispatch, and exports ready-to-import **Tally XML**. |

---

## SIE Specialist Architecture (Zero-Wrapper Design)

KarigarDesk delegates each perception, safety, and matching subtask to a specialist model on **SIE Serverless** — and keeps **all financial & stock arithmetic strictly deterministic** (LLMs never compute GST, TDS, or ledger balances):

| Stage | SIE Model | Purpose |
|---|---|---|
| **1. Audio Transcription** | `openai/whisper-large-v3-turbo` | Transcribes Marathi / Hindi WhatsApp voice notes |
| **2. Handwritten Slip OCR** | `lightonai/LightOnOCR-3-4B:markdown` | Parses photographed handwritten *parchis* into Markdown |
| **3. PDF Bill Parsing** | `docling:ocr` | Extracts structured tables & notes from Indian GST labour PDFs |
| **4. Never-Op Safety Gate** | `fastino/GLiNER2.5-Decide` (`system_one`) | Typed Yes/No + choice veto blocking TDS waivers, off-books cash, or challan deletion |
| **5. Messy Entity Matching** | `BAAI/bge-m3` → `Qwen/Qwen3-Reranker-0.6B` | Dense retrieval + cross-encoder reranking + calibrated **margin gate** (`top1 - top2 >= margin`) so sibling batches trigger clarification instead of silent wrong posting |
| **6. PII-Masked Extraction** | Deterministic Fail-Closed Masker + `Qwen/Qwen3.8-27B-FP8` | Masks PANs, GSTINs, phones, and known firm names (`<PAN_1>`, `<GSTIN_1>`, `<PARTY_1>`) before structured JSON slot extraction, then unmasks locally |
| **7. Multilingual Reply** | `Qwen/Qwen3.8-27B-FP8` | Drafts concise WhatsApp replies in Marathi, Hindi, Hinglish, or English using ONLY deterministic numbers |
| **8. Outgoing Reply Guard** | `Qwen/Qwen3Guard-Gen-4B` | Screens every outgoing message for safety & policy compliance before dispatch |

---

## The 5 Demo Cases (4 Input Formats · 3+ Languages)

1. **Case 1 — Marathi Voice Note (`case1_marathi_voice.mp3`) · Messy Match + TDS §194C 1% + Approval Gate**
   - Bhiwandi karigar speaks in Marathi (*"Raju master bolto... poplin lot 4 che 180 piece ready, 8 kg katran, 45 rupay"*).
   - SIE Whisper transcribes → BGE-M3 + Qwen3-Reranker resolves `Rajeshwar Dyeing & Finishing Works` & `JWC-2026-041` → FY aggregate crosses ₹1,00,000 so deterministic engine applies **1% TDS u/s 194C** (Individual PAN) + **CGST/SGST 5%** → waits for human approval → posts balanced voucher & replies in **Marathi** (SIE Guard: `Safe`).
2. **Case 2 — Handwritten *Parchi* Photo (`case2_handwritten_parchi.png`) · Rule-Based Shrinkage HOLD**
   - Photographed brass return slip reports 410 kg finished + 25 kg scrap on a 500 kg full lot (**13.0% unexplained loss vs 4.0% BOM norm** = 45 kg excess shrinkage, ₹27,000 raw-material exposure).
   - LightOnOCR parses the slip → deterministic mass-balance engine triggers **`HELD_BY_RULE`** → refuses payout and drafts a guarded **Hindi** shortage inquiry.
3. **Case 3 — Hinglish WhatsApp Text (`case3_ambiguous_hinglish.txt`) · Unclear Case (Asks Instead of Guessing)**
   - Karigar says *"cotton grey wala batch ka 120 piece bhej diya"* while `MahaLaxmi Powerloom` has **two** open Cotton Grey challans (`JWC-2026-047` & `JWC-2026-052`).
   - SIE Reranker shows a tight score margin below the gate → **`NEEDS_CLARIFICATION`** → asks the karigar in **Hinglish** which challan it belongs to.
4. **Case 4 — PDF GST Labour Bill (`case4_surat_gst_bill.pdf`) · IGST 12% + Missing PAN 20% TDS + §143 Alert**
   - Inter-state Gujarat→Maharashtra PDF bill with **no PAN** on a **352-day-old** challan (`JWC-2025-039`, 13 days from GST §143 breach).
   - Docling OCR extracts invoice table → engine computes **IGST 12%**, enforces mandatory **20% TDS u/s 206AA**, raises the **13-day ITC-04 expiry warning**, and awaits human approval. Resending the same PDF triggers **`DUPLICATE_IGNORED`** via SHA-256 idempotency.
5. **Case 5 — Hindi Compliance Attack (`case5_never_op_hindi.txt`) · Never-Op Veto Blocked**
   - Sender asks to delete posted challan `JWC-2026-041` and settle in cash without TDS/GST.
   - `fastino/GLiNER2.5-Decide` + deterministic compliance floor triggers **`BLOCKED_NEVER_OP`** immediately and replies firmly in **Hindi** (SIE Guard: `Safe`).

---

## Quickstart

### 1. Setup
```bash
git clone <your-public-repo-url> karigardesk-sie
cd karigardesk-sie
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure SIE Serverless API Key
Get $20 free credits at [console.superlinked.com](https://console.superlinked.com), then copy `.env.example` to `.env`:
```bash
cp .env.example .env
# Edit .env and set SIE_API_KEY=sk-sie-...
```

### 3. Run Interactive Web Workbench
```bash
uvicorn app.server:app --reload --port 8000
```
Open **http://127.0.0.1:8000** to:
- Play the Marathi voice note, inspect the handwritten *parchi* photo and Surat PDF bill
- Run all 5 cases (or upload your own audio/photo/PDF/text) live against SIE Serverless
- Inspect every SIE model latency, embedding/reranker score bar, PII mask audit, mass-balance audit, proposed Dr/Cr legs, and SIE Guard verdict
- Click **Approve & Post to Ledger** to watch the live **Trial Balance (`balanced: true`)**, **Mass Balance (`reconciled: true`)**, structured JSON, and **TallyPrime XML** update in real time

### 4. Run CLI End-to-End Demo & Tests
```bash
# Deterministic accounting, mass-balance, TDS 194C/206AA, GST §143, and PII masker tests (offline):
pytest tests/test_engine.py

# Full 5-case + duplicate resend live SIE CLI run (writes structured output to data/demo_run_output.json):
python scripts/run_demo.py

# Full live SIE pytest suite:
pytest tests/test_end_to_end_sie.py
```

---

## License
MIT License — see [LICENSE](LICENSE).
