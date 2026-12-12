"""FastAPI server for KarigarDesk interactive demo workbench."""

from __future__ import annotations

import logging
import os
import secrets
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.security import HTTPBasic
from fastapi.staticfiles import StaticFiles

from karigardesk.agent import KarigarDeskAgent
from karigardesk.engine import PRINCIPAL_COMPANY, JobWorkLedgerDB, check_section_143
from karigardesk.fixtures import DEMO_CASES, FIXTURES_DIR, ensure_fixtures, local_photos
from karigardesk.masker import mask_sensitive_text
from karigardesk.learning import recent_corrections
from karigardesk.review import Correction, recalculate
from karigardesk.seed import seed_factory_book
from karigardesk.sie_pipeline import SIEPipeline

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DB_PATH = ROOT / "data" / "karigardesk_ui.db"
STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_UPLOAD = 12 * 1024 * 1024
FORMATS = {
    "voice": {".mp3", ".wav"},
    "photo": {".jpg", ".jpeg", ".png"},
    "pdf": {".pdf"},
}
basic = HTTPBasic(auto_error=False)


def create_app(
    db_path: Path = DB_PATH, *, allow_reset: bool = False, password: str = ""
) -> FastAPI:
    jobs = {}
    lock = Lock()
    interactive_cases = local_photos(FIXTURES_DIR) + DEMO_CASES

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Importing server.py must never open, seed or reset the workbench.
        app.state.db = (
            JobWorkLedgerDB(db_path) if db_path.exists() else seed_factory_book(db_path)
        )
        ensure_fixtures(FIXTURES_DIR)
        with ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="settlement"
        ) as executor:
            app.state.executor = executor
            yield

    app = FastAPI(title="KarigarDesk", lifespan=lifespan)

    @app.middleware("http")
    async def access(request: Request, call_next):
        if password:
            try:
                auth = await basic(request)
            except HTTPException:
                auth = None
            if (
                not auth
                or auth.username != "owner"
                or not secrets.compare_digest(auth.password.encode(), password.encode())
            ):
                return Response(
                    status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="KarigarDesk"'},
                )
        origin = request.headers.get("origin")
        if (
            request.method == "POST"
            and origin
            and origin != str(request.base_url).rstrip("/")
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", response_class=HTMLResponse)
    def index():
        return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))

    @app.get("/api/fixtures/{filename}")
    def get_fixture(filename: str):
        if filename not in {case["filename"] for case in interactive_cases}:
            raise HTTPException(404, "Unknown fixture")
        return FileResponse(FIXTURES_DIR / filename)

    @lru_cache(maxsize=32)
    def fixture_digest(name):
        return sha256((FIXTURES_DIR / name).read_bytes()).hexdigest()

    def public(p):
        data = p.model_dump()
        data["is_fixture"] = any(
            c["filename"] == p.source_name
            and fixture_digest(p.source_name) == p.content_sha256
            for c in interactive_cases
        )
        data["extracted"]["raw_text"] = mask_sensitive_text(
            p.extracted.raw_text
        ).masked_text
        for key in ("supplier_pan", "supplier_gstin"):
            data["extracted"].pop(key, None)
        for step in data["sie_trace"]:
            step.pop("details", None)
        data.pop("pii_mask_audit", None)
        if p.guard_verdict and not p.guard_verdict.safe:
            data["reply_text"] = ""
        return data

    @app.get("/api/state")
    def state():
        db = app.state.db
        boms = {b.id: b for b in db.list_boms()}
        return {
            "company": PRINCIPAL_COMPANY,
            "demo_cases": interactive_cases,
            "allow_reset": allow_reset,
            "karigars": [
                k.model_dump(exclude={"pan", "phone", "gstin"})
                for k in db.list_karigars()
            ],
            "boms": [b.model_dump() for b in boms.values()],
            "challans": [
                {
                    **c.model_dump(),
                    "remaining_raw_kg": c.remaining_raw_kg,
                    "days_remaining": check_section_143(c).days_remaining,
                    "material_value": round(
                        c.remaining_raw_kg * boms[c.bom_id].raw_rate_per_kg, 2
                    )
                    if c.bom_id in boms
                    else None,
                }
                for c in db.list_challans()
            ],
            "proposals": [public(p) for p in db.list_proposals()],
            "trial_balance": db.trial_balance(),
            "learned_corrections": recent_corrections(db),
        }

    def result(p):
        return {"proposal": public(p), "state": state()}

    @app.post("/api/reset")
    def reset():
        if not allow_reset:
            raise HTTPException(403, "Demo reset disabled")
        with lock:
            if any(j["status"] in ("running", "queued") for j in jobs.values()):
                raise HTTPException(409, "Wait for submissions to finish.")
            app.state.db = seed_factory_book(db_path, reset=True)
        return {"ok": True, "state": state()}

    def process(job_id, payload, data):
        def report(stage):
            with lock:
                jobs[job_id].update(status="running", stage=stage)

        if job_id:
            report("Preparing input")
            payload["progress"] = report
        temp_path = None
        try:
            if data is not None:
                with tempfile.NamedTemporaryFile(
                    delete=False, suffix=Path(payload["source_name"]).suffix
                ) as tmp:
                    temp_path = Path(tmp.name)
                    tmp.write(data)
                payload["file_path"] = temp_path
            sie = SIEPipeline()
            try:
                proposal = KarigarDeskAgent(app.state.db, sie).process_submission(
                    **payload
                )
            finally:
                sie.close()
            if job_id:
                with lock:
                    jobs[job_id] = {
                        "status": "done",
                        "proposal_id": proposal.proposal_id,
                    }
            return proposal
        except Exception:
            if not job_id:
                raise
            logging.exception("Submission failed for job %s", job_id)
            with lock:
                stage = jobs[job_id].get("stage", "Processing")
                jobs[job_id] = {
                    "status": "failed",
                    "detail": f"{stage} failed. Check SIE connectivity and the input.",
                }
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)

    def submit(background, payload, data=None):
        if not background:
            return result(process(None, payload, data))
        with lock:
            if sum(j["status"] in ("running", "queued") for j in jobs.values()) >= 8:
                raise HTTPException(429, "Queue full. Retry shortly.")
            if len(jobs) >= 100:
                oldest = next(
                    key for key, j in jobs.items() if j["status"] in ("done", "failed")
                )
                del jobs[oldest]
            key = uuid4().hex
            jobs[key] = {"status": "queued"}
            app.state.executor.submit(process, key, payload, data)
        return {"job_id": key}

    @app.get("/api/jobs/{key}")
    def job(key: str):
        with lock:
            if key not in jobs:
                raise HTTPException(404, "Job expired. Check the inbox.")
            return jobs[key].copy()

    @app.post("/api/demo/{case_id}")
    def demo(case_id: str, background: bool = False):
        case = next((c for c in interactive_cases if c["id"] == case_id), None)
        if not case:
            raise HTTPException(404, "Unknown case")
        path = FIXTURES_DIR / case["filename"]
        payload = dict(
            input_format=case["input_format"],
            source_name=path.name,
            hint_language=case["hint_language"],
        )
        if case["input_format"] == "text":
            payload["text_content"] = path.read_text(encoding="utf-8")
        else:
            payload["file_path"] = path
        return submit(background, payload)

    @app.post("/api/upload")
    def upload(
        input_format: Literal["voice", "photo", "pdf", "text"] = Form(...),
        text_content: str | None = Form(None),
        hint_language: str | None = Form(None),
        file: UploadFile | None = File(None),
        background: bool = False,
    ):
        payload = dict(input_format=input_format, hint_language=hint_language or None)
        if input_format == "text":
            text = (text_content or "").strip()
            if not text or len(text) > 20000:
                raise HTTPException(400, "Enter 1 to 20,000 characters.")
            return submit(
                background,
                dict(
                    payload,
                    source_name="custom_whatsapp_message.txt",
                    text_content=text,
                ),
            )
        if not file or not file.filename:
            raise HTTPException(400, "Select a file.")
        suffix = Path(file.filename).suffix.lower()
        data = file.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "File exceeds 12 MB.")
        signatures = {
            ".pdf": data.startswith(b"%PDF-"),
            ".png": data.startswith(bytes.fromhex("89504e470d0a1a0a")),
            ".jpg": data.startswith(bytes.fromhex("ffd8ff")),
            ".jpeg": data.startswith(bytes.fromhex("ffd8ff")),
            ".wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
            ".mp3": data.startswith(b"ID3")
            or (len(data) >= 2 and data[0] == 255 and data[1] >= 224),
        }
        if suffix not in FORMATS[input_format] or not signatures.get(suffix):
            raise HTTPException(
                400, "File type and content must match the selected format."
            )
        return submit(
            background, dict(payload, source_name=Path(file.filename).name), data
        )

    def load(pid, revision):
        p = app.state.db.get_proposal(pid)
        if not p:
            raise HTTPException(404, "Unknown proposal")
        if p.revision != revision:
            raise HTTPException(
                409, "Proposal changed. Refresh and review the current revision."
            )
        return p

    @app.post("/api/proposals/{pid}/review")
    def review(pid: str, edit: Correction):
        try:
            return result(recalculate(app.state.db, load(pid, edit.revision), edit))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/proposals/{pid}/approve")
    def approve(pid: str, revision: int = 0, confirm_pricing: bool = False):
        p = load(pid, revision)
        try:
            return result(
                app.state.db.post_approved_settlement(
                    p, confirm_pricing=confirm_pricing
                )
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/proposals/{pid}/reject")
    def reject(pid: str, revision: int = 0):
        p = load(pid, revision)
        p.decision = "REJECTED"
        p.decision_reasons.append("Rejected during owner review.")
        p.reply_text = ""
        try:
            return result(app.state.db.update_review(p))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app


demo_reset = os.getenv("KARIGARDESK_DEMO_RESET") == "1"
app = create_app(
    db_path=DB_PATH.with_name("resettable_demo.db") if demo_reset else DB_PATH,
    allow_reset=demo_reset,
    password=os.getenv("KARIGARDESK_OWNER_PASSWORD", ""),
)
