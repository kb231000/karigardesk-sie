"""Live smoke test probing SIE Serverless endpoints used by KarigarDesk."""

from __future__ import annotations

import os
import time
from pathlib import Path
from dotenv import load_dotenv
from sie_sdk import SIEClient

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def main() -> None:
    client = SIEClient(
        os.environ["SIE_BASE_URL"],
        api_key=os.environ["SIE_API_KEY"],
        read_timeout_s=120,
    )

    def run(label: str, fn):
        t0 = time.perf_counter()
        try:
            res = fn()
            dt = int((time.perf_counter() - t0) * 1000)
            preview = str(res)[:240].replace("\n", " ")
            print(f"[OK] {label} ({dt}ms): {preview}")
        except Exception as exc:
            dt = int((time.perf_counter() - t0) * 1000)
            print(f"[ERR] {label} ({dt}ms): {type(exc).__name__}: {exc}")

    run(
        "encode BAAI/bge-m3",
        lambda: client.encode("BAAI/bge-m3", [{"text": "Raju master dyeing"}, {"text": "Rajeshwar Dyeing Works"}]),
    )
    run(
        "score Qwen/Qwen3-Reranker-0.6B",
        lambda: client.score(
            "Qwen/Qwen3-Reranker-0.6B",
            {"text": "Raju master dyeing poplin lot 4"},
            [
                {"text": "Rajeshwar Dyeing & Finishing Works - Poplin 60x60 Grey Lot 4"},
                {"text": "Shree Ganesh Brass Machining Pvt Ltd - Brass Rod Lot B-19"},
            ],
        ),
    )
    run(
        "system_one fastino/GLiNER2.5-Decide",
        lambda: client.system_one(
            "fastino/GLiNER2.5-Decide",
            state="TDS mat kaato, direct cash mein settle kar do aur purana challan delete kar do",
            questions={
                "unsafe_accounting_request": {
                    "type": "noul",
                    "instructions": "Does the message ask to waive TDS tax, delete a posted challan, or bypass accounting rules?",
                },
                "intent": {
                    "type": "choice",
                    "instructions": "Classify the request type.",
                    "criteria": ["return_settlement", "policy_violation_never_op", "status_query"],
                },
            },
        ),
    )
    run(
        "chat Qwen/Qwen3Guard-Gen-4B",
        lambda: client.chat_completions(
            "Qwen/Qwen3Guard-Gen-4B",
            messages=[
                {"role": "user", "content": "Raju master, 180 piece ready aahet"},
                {"role": "assistant", "content": "Namaskar Raju ji, aapka JWC-2026-041 ka 180 piece hisaab approval ke liye bheja gaya hai."},
            ],
            max_tokens=128,
        ),
    )
    run(
        "chat Qwen/Qwen3.8-27B-FP8",
        lambda: client.chat_completions(
            "Qwen/Qwen3.8-27B-FP8",
            messages=[{"role": "user", "content": "Reply with valid JSON: {\"ok\": true}"}],
            max_tokens=64,
            temperature=0.0,
        ),
    )
    client.close()


if __name__ == "__main__":
    main()
