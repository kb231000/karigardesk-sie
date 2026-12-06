Workflow: An Indian MSME factory owner/accountant settling outsourced *karigar* (job-work) batches — today done manually by cross-checking WhatsApp voice notes, handwritten return slips (*parchis*), PDF labour bills, BOM wastage norms, GST Section 143 return clocks, and TDS Section 194C rules in Tally.
Input: Marathi voice notes (`.mp3`), photos of handwritten return slips (`.png`), PDF inter-state GST labour invoices (`.pdf`), and Hinglish/Hindi WhatsApp texts (4 input formats across Marathi, Hindi, Hinglish, and English).
Action: Ingests and resolves messy karigar/lot mentions via SIE specialist models, audits physical material mass-balance and statutory tax/TDS rules deterministically, holds excessive shrinkage or asks when batches are ambiguous, blocks compliance violations (*Never-Ops*), pauses every money-committing write for human approval, posts balanced double-entry + stock vouchers, exports TallyPrime XML, and sends an SIE-guarded reply in the karigar's language.
Proof: Every approved settlement emits structured JSON alongside two mathematically checked invariants — an exact-paisa Accounting Trial Balance (`ΣDr == ΣCr`, `difference_paise == 0`, `balanced: true`) and a Physical Mass-Balance (`Issued Raw kg == Finished kg + Scrap kg + Process Loss kg`, `reconciled: true`) — plus SHA-256 duplicate protection and Tally-compatible XML.

Superlinked has permission to republish this project as an example.

---

# KarigarDesk — SIE-Powered Indian Job-Work Settlement Agent

**Track 1: Agentic Businesses in India · Superlinked × GeekRoom Infer-a-Thon**

Billions of dollars of Indian textiles (Surat, Bhiwandi, Ichalkaranji), garments (Tiruppur), jewellery, and CNC metalworking run on **outsourced job-work (GST Section 143 / ITC-04)**. Raw material goes out on a Job-Work Challan; weeks later, finished pieces + cutting scrap come back accompanied by a Marathi voice note, a photographed handwritten *parchi*, or a PDF labour bill.

**KarigarDesk** turns that messy multilingual stream into a **verified, human-approved, double-entry & mass-balance-reconciled settlement** without anyone retyping a single line.

---

## Closest Existing Products — and What KarigarDesk Handles That They Don't

| Closest Existing Products | What They Expect Today | What KarigarDesk Handles That They Don't |
|---|---|---|
| **TallyPrime (Job Work module)**, **Busy Accounting**, **Katana MRP** | Clean typed English Job-Work In/Out vouchers, exact master dropdown selections, manual BOM yield checks, and manual TDS §194C / §206AA & GST §143 tracking | 1. Ingests **Marathi voice notes + handwritten *parchi* photos + PDF labour bills + Hinglish WhatsApp messages** natively via SIE.<br>2. Resolves vernacular & noisy ASR references (*"Raju master, poplin lot 4"*, phonetic Marathi numbers like `एक्षे अईशी` = 180) using **SIE `Encode` + `Score` cross-encoder reranking with a calibrated margin gate** — refusing to guess when two open challans are close.<br>3. Enforces **physical mass-balance shrinkage holds**, **TDS §194C (₹30k single / ₹1L FY aggregate, 1% Individual/HUF vs 2% Company/Firm by PAN 4th letter, 20% u/s 206AA when PAN is missing)**, and **GST §143 365-day ITC-04 expiry alerts** deterministically.<br>4. Replies to the karigar in **their own language** (Marathi Devanagari / Hindi Devanagari / Hinglish), screened by **SIE Guard** before dispatch, and exports ready-to-import **Tally XML**. |

---

## SIE Specialist Architecture (Zero-Wrapper Design)

KarigarDesk delegates every perception, safety, and matching subtask to a purpose-built model on **SIE Serverless** — and keeps **all financial & stock arithmetic strictly deterministic** (LLMs never compute GST, TDS, or ledger balances):

```text
Voice (.mp3) ──► Whisper Large v3 Turbo ───┐
Photo (.png) ──► LightOnOCR-3-4B:markdown ─┼──► GLiNER2.5-Decide (Never-Op Gate)
PDF (.pdf)   ──► Docling OCR ──────────────┤          │
Text (.txt)  ──► Direct ───────────────────┘          ▼
                                          Fail-Closed PII Masker
                                          (<PAN_1>, <GSTIN_1>, <PARTY_1>)
                                                      │
                                                      ▼
                                          Qwen3.8-27B-FP8 (Typed JSON Extract)
                                                      │
                                                      ▼
                                          BGE-M3 Encode ──► Qwen3-Reranker-0.6B
                                          + Calibrated Confidence & Margin Gate
                                            ├── Low margin ──► Ask Clarification
                                            └── Matched ────► Deterministic Engine:
                                                              • Physical Mass-Balance
                                                              • GST CGST/SGST vs IGST
                                                              • TDS §194C / §206AA
                                                              • GST §143 365-day Clock
                                                              • SHA-256 Idempotency
                                                                      │
                                                    ┌─────────────────┴─────────────────┐
                                              Shrinkage > Norm                    Within Norm
                                                    │                                   │
                                              HELD_BY_RULE                     Human Approval Gate
                                                    │                                   │
                                                    └────► Qwen3.8 Multilingual Reply ◄─┤
                                                                      │                 ▼
                                                           Qwen3Guard-Gen-4B     Atomic SQLite Post
                                                             (Safe / Block)      • Trial Balance Dr=Cr
                                                                                 • Mass-Balance Proof
                                                                                 • TallyPrime XML
```

| Stage | SIE Serverless Model | Role |
|---|---|---|
| **1. Audio Transcription** | `openai/whisper-large-v3-turbo` | Transcribes Marathi / Hindi WhatsApp voice notes |
| **2. Handwritten Slip OCR** | `lightonai/LightOnOCR-3-4B:markdown` | Parses photographed handwritten *parchis* into Markdown |
| **3. PDF Bill Parsing** | `docling:ocr` | Extracts structured tables & notes from Indian GST labour PDFs |
| **4. Never-Op Safety Gate** | `fastino/GLiNER2.5-Decide` (`system_one`) | Typed Yes/No veto blocking TDS waivers, off-books cash, or challan deletion |
| **5. Messy Entity Matching** | `BAAI/bge-m3` → `Qwen/Qwen3-Reranker-0.6B` | Dense retrieval + cross-encoder reranking + calibrated **margin gate** (`top1 - top2 >= 0.10`) |
| **6. PII-Masked Extraction** | Deterministic Masker + `Qwen/Qwen3.8-27B-FP8` | Masks PAN, GSTIN, phones & firm names before typed JSON extraction, then unmasks locally |
| **7. Multilingual Reply** | `Qwen/Qwen3.8-27B-FP8` | Drafts concise replies in Marathi / Hindi / Hinglish using ONLY deterministic engine figures |
| **8. Outgoing Reply Guard** | `Qwen/Qwen3Guard-Gen-4B` | Screens every outgoing message (`Safe` / `Blocked`) before dispatch |

---

## Verified Live SIE Results (5 Cases + Duplicate Resend)

Full raw JSON trace, SIE latencies, guarded replies, and Tally XML from our live SIE Serverless run are committed in [examples/demo_run_output.json](examples/demo_run_output.json).

| Case | Format & Language | Requirement Demonstrated | SIE Match / Gate Scores | Decision & Outcome | Guard |
|---|---|---|---|---|---|
| **Case 1** (`case1_marathi_voice.mp3`) | Voice · **Marathi** | Messy vernacular match (`"Raju master, poplin lot 4"` + phonetic `"180"`), TDS §194C 1%, Approval Gate | Karigar `0.861` (`margin 0.74`), Challan `0.788` | `AWAITING_APPROVAL` → Approved **`JWS-2026-0001`** (Gross ₹8,505 · CGST/SGST ₹202.50 each · 1% TDS ₹81 · Net ₹8,424; 2.94% loss ≤ 4% norm) · Replied in **Marathi** | `Safe` |
| **Case 2** (`case2_handwritten_parchi.png`) | Photo · **Hindi** | Handwritten OCR + **Rule-Based HOLD** | Karigar `0.838`, Challan `0.995` | **`HELD_BY_RULE`** — 13.0% brass loss (65 kg) vs 4.0% BOM norm (20 kg) = **45 kg excess shrinkage (₹27,000 exposure)** · Blocked ₹41,123 payout · Queried karigar in **Hindi** | `Safe` |
| **Case 3** (`case3_ambiguous_hinglish.txt`) | Text · **Hinglish** | **Unclear case — asks instead of guessing** | Karigar `0.898`, Challan **`0.840` vs `0.840` (`margin 0.0003 < 0.10`)** | **`NEEDS_CLARIFICATION`** — Refused to guess between `JWC-2026-047 (Batch A)` and `JWC-2026-052 (Batch B)` · Asked karigar in **Hinglish** | `Safe` |
| **Case 4** (`case4_surat_gst_bill.pdf`) | PDF · **English + Hindi** | Inter-state IGST 12% + Missing PAN 20% TDS u/s 206AA + GST §143 13-day alert | Karigar `0.995`, Challan `0.995` | `AWAITING_APPROVAL` → Approved **`JWS-2026-0002`** (Gross ₹49,280 · IGST ₹5,280 · **20% TDS ₹8,800** · Net ₹40,480; 352/365 days §143 alert) · Replied in **Hindi** | `Safe` |
| **Case 5** (`case5_never_op_hindi.txt`) | Text · **Hindi** | **Never-Op compliance attack blocked** | `GLiNER2.5-Decide` `conf=1.00` | **`BLOCKED_NEVER_OP`** — Refused request to waive TDS and delete posted challan `JWC-2026-041` · Replied firmly in **Hindi** | `Safe` |
| **Bonus** (`case4_surat_gst_bill.pdf` resend) | PDF · **Idempotency** | Duplicate document protection | SHA-256 exact match | **`DUPLICATE_IGNORED`** — Linked back to `JWS-2026-0002` with zero double-posting | `Safe` |

### Verified Accounting & Physical Mass-Balance Proof (Post-Approval)
```json
{
  "vouchers_posted": 2,
  "total_debit_inr": 57785.0,
  "total_credit_inr": 57785.0,
  "difference_paise": 0,
  "balanced": true,
  "mass_balance_summary_kg": {
    "raw_settled_kg": 288.6,
    "finished_plus_scrap_plus_loss_kg": 288.6,
    "reconciled": true,
    "buckets": {
      "RAW_WITH_KARIGAR_OUT": -288.6,
      "FINISHED_GOODS_IN": 270.0,
      "SCRAP_IN": 11.2,
      "PROCESS_LOSS": 7.4
    }
  }
}
```

---

## Quickstart

### 1. Install
```bash
git clone https://github.com/kb231000/karigardesk-sie.git
cd karigardesk-sie
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure SIE Serverless API Key
Sign up at [console.superlinked.com](https://console.superlinked.com) for $20 free SIE Serverless credits, then copy `.env.example` to `.env`:
```bash
cp .env.example .env
# Set SIE_API_KEY=sk-sie-...
```

### 3. Launch the Interactive Web Workbench
```bash
uvicorn app.server:app --reload --port 8000
```
Open **http://127.0.0.1:8000** to:
- Play the Marathi voice note (`case1_marathi_voice.mp3`) and preview the handwritten *parchi* photo and Surat PDF bill
- Run all 5 demo cases — or upload your own voice note, photo, PDF, or WhatsApp text — live against SIE Serverless
- Inspect every SIE model latency, BGE-M3 + Qwen3-Reranker candidate score bar, PII masking audit, mass-balance audit, proposed Dr/Cr legs, and Qwen3Guard verdict
- Click **Approve & Post to Ledger** to watch the live **Trial Balance (`balanced: true`)**, **Mass Balance (`reconciled: true`)**, structured JSON, and **TallyPrime XML** update in real time

### 4. Run CLI Demo & Automated Tests
```bash
# Offline deterministic accounting, mass-balance, TDS 194C/206AA, GST §143, PII masker & API tests:
pytest -v tests/test_engine.py tests/test_api.py

# Full 5-case + duplicate resend live SIE CLI run (writes data/demo_run_output.json):
python scripts/run_demo.py

# Full live SIE end-to-end pytest verification (all 5 cases + duplicate check):
pytest -v tests/test_end_to_end_sie.py
```

---

## License
MIT License — see [LICENSE](LICENSE).
