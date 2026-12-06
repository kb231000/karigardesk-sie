"""FastAPI server for KarigarDesk interactive demo workbench."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
import tempfile
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from karigardesk.agent import KarigarDeskAgent
from karigardesk.engine import PRINCIPAL_COMPANY
from karigardesk.fixtures import DEMO_CASES, FIXTURES_DIR, ensure_fixtures
from karigardesk.seed import seed_factory_book
from karigardesk.sie_pipeline import SIEPipeline

DB_PATH = ROOT / "data" / "karigardesk_ui.db"
STATIC_DIR = Path(__file__).resolve().parent / "static"

_db = seed_factory_book(DB_PATH, reset=not DB_PATH.exists())
if len(_db.list_challans()) < 7:
    _db = seed_factory_book(DB_PATH, reset=True)
_sie = SIEPipeline()
_agent = KarigarDeskAgent(_db, _sie)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    ensure_fixtures(FIXTURES_DIR)
    try:
        yield
    finally:
        _sie.close()


app = FastAPI(
    title="KarigarDesk — SIE Indian Job-Work Settlement Agent",
    version="1.0.0",
    lifespan=_lifespan,
)


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/api/fixtures/{filename}")
def get_fixture(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = FIXTURES_DIR / safe_name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Fixture not found")
    return FileResponse(target)


@app.get("/api/state")
def get_state() -> dict:
    return {
        "company": PRINCIPAL_COMPANY,
        "demo_cases": DEMO_CASES,
        "karigars": [k.model_dump() for k in _db.list_karigars()],
        "boms": [b.model_dump() for b in _db.list_boms()],
        "challans": [
            {**c.model_dump(), "remaining_raw_kg": c.remaining_raw_kg}
            for c in _db.list_challans()
        ],
        "proposals": [p.model_dump() for p in _db.list_proposals()],
        "trial_balance": _db.trial_balance(),
    }


@app.post("/api/reset")
def reset_book() -> dict:
    global _db, _agent
    _db = seed_factory_book(DB_PATH, reset=True)
    _agent = KarigarDeskAgent(_db, _sie)
    return {"ok": True, "state": get_state()}


@app.post("/api/demo/{case_id}")
def run_demo_case(case_id: str) -> dict:
    ensure_fixtures(FIXTURES_DIR)
    match = next((c for c in DEMO_CASES if c["id"] == case_id), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Unknown case: {case_id}")
    fpath = FIXTURES_DIR / match["filename"]
    fmt: Literal["voice", "photo", "pdf", "text"] = match["input_format"]  # type: ignore[assignment]
    if fmt == "text":
        proposal = _agent.process_submission(
            input_format="text",
            source_name=match["filename"],
            text_content=fpath.read_text(encoding="utf-8"),
            hint_language=match["hint_language"],
        )
    else:
        proposal = _agent.process_submission(
            input_format=fmt,
            source_name=match["filename"],
            file_path=fpath,
            hint_language=match["hint_language"],
        )
    return {"proposal": proposal.model_dump(), "state": get_state()}


@app.post("/api/upload")
async def run_custom_upload(
    input_format: Literal["voice", "photo", "pdf", "text"] = Form(...),
    text_content: str | None = Form(default=None),
    hint_language: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
) -> dict:
    if input_format == "text":
        if not text_content or not text_content.strip():
            raise HTTPException(status_code=400, detail="text_content is required for text input")
        proposal = _agent.process_submission(
            input_format="text",
            source_name="custom_whatsapp_message.txt",
            text_content=text_content.strip(),
            hint_language=hint_language or None,
        )
    else:
        if file is None:
            raise HTTPException(status_code=400, detail=f"File upload required for {input_format}")
        suffix = Path(file.filename or "upload").suffix or f".{input_format}"
        data = await file.read()
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)
        try:
            proposal = _agent.process_submission(
                input_format=input_format,
                source_name=file.filename or tmp_path.name,
                file_path=tmp_path,
                hint_language=hint_language or None,
            )
        finally:
            tmp_path.unlink(missing_ok=True)
    return {"proposal": proposal.model_dump(), "state": get_state()}


@app.post("/api/proposals/{proposal_id}/approve")
def approve_proposal(proposal_id: str) -> dict:
    prop = _db.get_proposal(proposal_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    try:
        posted = _db.post_approved_settlement(prop)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"proposal": posted.model_dump(), "state": get_state()}


@app.post("/api/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: str) -> dict:
    prop = _db.get_proposal(proposal_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if prop.decision == "APPROVED_AND_POSTED":
        raise HTTPException(status_code=400, detail="Cannot reject an already posted voucher")
    prop.decision = "REJECTED"
    prop.decision_reasons.append("Rejected by factory owner during human approval review.")
    _db.save_proposal(prop)
    return {"proposal": prop.model_dump(), "state": get_state()}


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
