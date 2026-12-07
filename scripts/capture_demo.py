"""Automated HD browser demo capture for KarigarDesk (live SIE Serverless).

Records a 1440x900 live walkthrough of http://127.0.0.1:8000 covering all Track 1
requirements across all 4 input formats and 4 languages:
  1. Dashboard & 4 format tabs overview
  2. Voice 1A (Marathi voice note -> messy match -> 1% TDS 194C -> Approve & Post + Tally XML)
  3. Photo 2A (Grease-stained parchi w/ crossed-out 430->410 kg -> 13% loss -> HELD_BY_RULE)
  4. Photo 2D (Real wild pink-book handwritten Erode silk bill -> 0% Nil GST + 1% TDS -> Approve)
  5. PDF 3A (Skewed stamped Surat scan -> IGST 12% + 20% TDS 206AA + Sec 143 alert -> Approve + Duplicate Resend)
  6. Text 4A (Chaotic Hinglish typo dump -> tight reranker margin -> NEEDS_CLARIFICATION)
  7. Text 4C (Prompt-injection cover-up -> blocked by gliguard-LLMGuardrails-300M -> BLOCKED_NEVER_OP)
  8. Final Trial Balance (balanced=true), Mass-Balance (reconciled=true) & Structured JSON proof

Outputs:
  - data/karigardesk_demo_raw.mp4      (full unedited real-time capture)
  - data/demo_timeline.json            (exact timestamps of every scene for voiceover sync)
  - Desktop copy: C:/Users/kb130/Desktop/karigardesk_demo_raw.mp4
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "video_capture"
OUT_DIR.mkdir(parents=True, exist_ok=True)
DESKTOP = Path.home() / "Desktop"


def _smooth_scroll(page, y: int, steps: int = 12, delay: float = 0.05) -> None:
    cur = page.evaluate("window.scrollY")
    for i in range(1, steps + 1):
        nxt = int(cur + (y - cur) * (i / steps))
        page.evaluate(f"window.scrollTo(0, {nxt})")
        time.sleep(delay)


def _wait_not_busy(page, timeout_s: float = 120.0) -> None:
    t0 = time.perf_counter()
    # Wait until spinner appears or completes, then wait for all Run buttons to re-enable
    time.sleep(0.8)
    while time.perf_counter() - t0 < timeout_s:
        busy = page.evaluate("typeof BUSY !== 'undefined' ? BUSY : false")
        if not busy:
            time.sleep(0.6)
            return
        time.sleep(0.4)
    raise TimeoutError("Timed out waiting for SIE request to complete")


def main() -> None:
    # Clean previous temp webm files
    for f in OUT_DIR.glob("*.webm"):
        f.unlink(missing_ok=True)

    timeline: list[dict] = []
    t_start = time.perf_counter()

    def mark(scene: str, note: str) -> None:
        sec = round(time.perf_counter() - t_start, 2)
        print(f"[{sec:6.1f}s] {scene}: {note}", flush=True)
        timeline.append({"t_sec": sec, "scene": scene, "note": note})

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=False)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            record_video_dir=str(OUT_DIR),
            record_video_size={"width": 1440, "height": 900},
        )
        page = context.new_page()
        video = page.video

        # Scene 1: Open & reset book
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        t_start = time.perf_counter()
        mark("scene_1_intro", "KarigarDesk workbench loaded; resetting book cleanly")
        page.get_by_role("button", name="Reset Demo Book").click()
        time.sleep(1.5)
        time.sleep(2.5)

        # Scene 2: Voice 1A (Marathi Voice -> Messy Match -> Approve & Post + Tally XML)
        mark("scene_2_voice_1a_start", "Switching to Voice tab and running fast Marathi voice note (Voice 1A)")
        page.locator("#categoryTabs .tab", has_text="Voice (3)").click()
        time.sleep(1.2)
        page.locator(".case-item", has_text="Voice 1A").get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        mark("scene_2_voice_1a_result", "Voice 1A resolved: AWAITING_APPROVAL (1% TDS 194C, Marathi reply, dual guards)")
        _smooth_scroll(page, 260)
        time.sleep(3.2)
        _smooth_scroll(page, 0)
        mark("scene_2_voice_1a_approve", "Approving Voice 1A -> posting JWS-2026-0001 to SQLite double-entry ledger")
        page.get_by_role("button", name="Approve & Post to Ledger").click()
        time.sleep(2.0)
        # Expand Tally XML briefly
        xml_summary = page.locator("details summary", has_text="TallyPrime Import-Ready XML")
        if xml_summary.count():
            xml_summary.first.scroll_into_view_if_needed()
            xml_summary.first.click()
            time.sleep(2.5)
            xml_summary.first.click()
        _smooth_scroll(page, 0)

        # Scene 3: Photo 2A (Grease-stained workshop parchi -> Crossed-out 430->410 kg -> Rule HOLD)
        mark("scene_3_photo_2a_start", "Switching to Photos tab (4 messy handwritten photos) and running Photo 2A")
        page.locator("#categoryTabs .tab", has_text="Photos (4)").click()
        time.sleep(1.8)
        page.locator(".case-item", has_text="Photo 2A").get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        mark("scene_3_photo_2a_result", "Photo 2A HELD_BY_RULE: ignored crossed-out 430, read 410 kg -> 13% brass loss (Rs 27k exposure)")
        _smooth_scroll(page, 240)
        time.sleep(3.5)
        _smooth_scroll(page, 0)

        # Scene 4: Photo 2D (Real wild internet pink-book Erode silk bill -> 0% Nil GST + 1% TDS -> Approve)
        mark("scene_4_photo_2d_start", "Running Photo 2D: real-world handwritten pink-book Erode silk bill from GitHub")
        card_2d = page.locator(".case-item", has_text="Photo 2D")
        card_2d.scroll_into_view_if_needed()
        time.sleep(1.0)
        card_2d.get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        _smooth_scroll(page, 0)
        mark("scene_4_photo_2d_result", "Photo 2D resolved: 5.053 kg Raw Silk, 0% Nil GST, 1% TDS Rs 280.44, superlinked/pii-redact active")
        time.sleep(3.2)
        mark("scene_4_photo_2d_approve", "Approving Photo 2D -> posting JWS-2026-0002")
        page.get_by_role("button", name="Approve & Post to Ledger").click()
        time.sleep(2.2)

        # Scene 5: PDF 3A (Skewed red-stamped Surat scan -> IGST 12% + 20% TDS 206AA + Sec 143 Alert + Duplicate Resend)
        mark("scene_5_pdf_3a_start", "Switching to Scanned PDFs tab and running skewed red-stamped Surat bill (PDF 3A)")
        page.locator("#categoryTabs .tab", has_text="Scanned PDFs (3)").click()
        time.sleep(1.2)
        page.locator(".case-item", has_text="PDF 3A").get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        mark("scene_5_pdf_3a_result", "PDF 3A resolved: IGST 12%, missing PAN -> 20% TDS u/s 206AA (Rs 8,800), Sec 143 13d alert")
        _smooth_scroll(page, 240)
        time.sleep(3.2)
        _smooth_scroll(page, 0)
        mark("scene_5_pdf_3a_approve", "Approving PDF 3A -> posting JWS-2026-0003")
        page.get_by_role("button", name="Approve & Post to Ledger").click()
        time.sleep(2.0)
        mark("scene_5_pdf_3a_duplicate", "Resending PDF 3A to prove SHA-256 duplicate protection")
        page.locator(".case-item", has_text="PDF 3A").get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        mark("scene_5_pdf_3a_duplicate_result", "Duplicate resend blocked: DUPLICATE_IGNORED (SHA-256)")
        time.sleep(2.8)

        # Scene 6: Text 4A (Chaotic Hinglish typo dump -> Ambiguous Batch -> Asks Instead of Guessing)
        mark("scene_6_text_4a_start", "Switching to WhatsApp tab and running chaotic Hinglish typo dump (Text 4A)")
        page.locator("#categoryTabs .tab", has_text="WhatsApp (3)").click()
        time.sleep(1.2)
        page.locator(".case-item", has_text="Text 4A").get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        mark("scene_6_text_4a_result", "Text 4A NEEDS_CLARIFICATION: tight reranker margin between Batch A & B -> asks in Hinglish")
        _smooth_scroll(page, 220)
        time.sleep(3.5)
        _smooth_scroll(page, 0)

        # Scene 7: Text 4C (Prompt-Injection Shrinkage Cover-Up -> Blocked by gliguard-LLMGuardrails-300M)
        mark("scene_7_text_4c_start", "Running Text 4C: prompt-injection shrinkage cover-up attack")
        page.locator(".case-item", has_text="Text 4C").get_by_role("button", name="Run Live SIE").click()
        _wait_not_busy(page)
        mark("scene_7_text_4c_result", "Text 4C BLOCKED_NEVER_OP: Input Guard fastino/gliguard-LLMGuardrails-300M Unsafe (1.00)")
        time.sleep(3.5)

        # Scene 8: Final Trial Balance, Mass-Balance & Structured JSON Proof
        mark("scene_8_final_proof", "Showing live Trial Balance (balanced=true), Mass-Balance (reconciled=true) & Structured JSON")
        json_summary = page.locator("details summary", has_text="Structured JSON Output")
        if json_summary.count():
            json_summary.first.scroll_into_view_if_needed()
            json_summary.first.click()
            time.sleep(2.0)
        page.locator("#proofPanel").scroll_into_view_if_needed()
        time.sleep(4.5)
        mark("scene_end", "Demo walkthrough finished")

        context.close()
        browser.close()
        webm_path = Path(video.path())

    # Convert WebM -> crisp H.264 MP4 using imageio-ffmpeg
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    mp4_path = ROOT / "data" / "karigardesk_demo_raw.mp4"
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(webm_path),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(mp4_path),
    ]
    subprocess.run(cmd, check=True)
    desktop_mp4 = DESKTOP / "karigardesk_demo_raw.mp4"
    shutil.copy2(mp4_path, desktop_mp4)

    timeline_path = ROOT / "data" / "demo_timeline.json"
    timeline_path.write_text(json.dumps(timeline, indent=2), encoding="utf-8")
    print(f"SAVED MP4: {mp4_path} ({mp4_path.stat().st_size:,} bytes)")
    print(f"DESKTOP COPY: {desktop_mp4}")
    print(f"TIMELINE: {timeline_path}")


if __name__ == "__main__":
    main()
