"""Optional Chrome smoke test. Route every request to a temporary in-process test app."""

import json
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import create_app
from karigardesk.models import SettlementProposal
from karigardesk.review import Correction, recalculate
from tests.helpers import pending

playwright = pytest.importorskip("playwright.sync_api")


@contextmanager
def workbench(tmp_path, width):
    app = create_app(tmp_path / "browser.db")
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        except playwright.Error:
            pytest.skip("Chrome unavailable")
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def route_to_test_app(route):
            request = route.request
            response = client.request(
                request.method,
                request.url,
                content=request.post_data_buffer,
                headers={
                    "content-type": request.headers.get(
                        "content-type", "application/json"
                    )
                },
            )
            route.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type", "text/plain"),
            )

        page.route("http://testserver/**", route_to_test_app)
        try:
            yield app, client, page
            assert not errors
        finally:
            browser.close()


@pytest.mark.parametrize("width", [390, 1400])
def test_workbench(tmp_path, width, monkeypatch):
    with workbench(tmp_path, width) as (app, client, page):
        pending(app.state.db, rate=None)
        page.goto("http://testserver/")
        page.get_by_role("heading", name="Overview").wait_for()
        assert page.locator(".schedule .entry").count() == 5
        page.locator(".mix select").select_option("weight")
        assert "kg" in page.locator("#legend").inner_text()
        page.locator(".schedule .entry").first.click()
        assert "JWC-2025-011" in page.locator("#modalTitle").inner_text()
        page.keyboard.press("Escape")
        page.keyboard.press("Control+k")
        page.locator("#query").fill("Rajeshwar")
        assert page.locator("#results .hit").count() >= 2
        page.keyboard.press("Escape")
        page.get_by_role("button", name="New settlement").click()
        page.locator("#formats").get_by_text("Photo").click()
        assert page.locator("#customFile").get_attribute("accept") == ".jpg,.jpeg,.png"
        page.keyboard.press("Escape")
        page.get_by_text("Try a demo").click()
        page.locator("#categoryTabs").get_by_text("Photos (").click()
        photos = [
            item
            for item in client.get("/api/state").json()["demo_cases"]
            if item["input_format"] == "photo"
        ]
        assert page.locator(".case-item").count() == len(photos)
        originals = sum(item["title"].startswith("Original photo ·") for item in photos)
        assert page.locator('.case-item img[alt="Original photo"]').count() == originals
        assert page.locator(".case-item b").filter(has_text="(simulated)").count() == 3

        def go(section):
            if width < 1021:
                page.locator("#menuButton").click()
            page.locator(f'nav a[href="#{section}"]').click()
            page.locator(f'nav a[href="#{section}"][aria-current]').wait_for(
                state="attached"
            )

        go("challans")
        page.locator("#filter").select_option("overdue")
        assert page.locator("#records .entry").count() == 1
        go("karigars")
        page.locator("#search").fill("Rajeshwar")
        assert page.locator("#records .entry").count() == 1
        go("settlements")
        page.locator("#records .entry").first.click()
        page.locator("#approve").wait_for()
        assert not page.locator("#edit").is_visible()
        page.get_by_text("Edit details").click()
        assert page.locator("#approve").is_disabled()
        page.locator("[name=labour_rate_per_unit]").fill("47")
        page.locator("[name=reason]").fill("Corrected bill")
        page.get_by_text("Save & recalculate").click()
        page.get_by_text("Correction history (2)").wait_for()
        assert "8,460.00" in page.locator(".breakdown").inner_text()
        assert page.locator("#approve").is_disabled()
        page.locator("#confirmPricing").check()
        page.locator("#approve").click()
        page.locator("#finalApproval").wait_for()
        assert "8,460.00" in page.locator("#finalApproval").inner_text()
        assert page.locator("#confirmPost").is_disabled()
        assert page.locator("#modal").evaluate("d => d.scrollWidth <= d.clientWidth")
        page.locator("#backToReview").click()
        assert app.state.db.trial_balance()["vouchers_posted"] == 0
        page.locator("#approve").click()
        page.locator("#verifiedSource").check()
        page.locator("#confirmPost").click()
        page.get_by_text("Download Tally XML").wait_for()
        assert app.state.db.trial_balance()["vouchers_posted"] == 1
        with page.expect_download() as download:
            page.get_by_text("Download Tally XML").click()
        assert "<VOUCHER " in download.value.path().read_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#theme").click()
        assert page.locator("html").get_attribute("class") == "dark"
        assert page.locator(".breakdown").count() == 1
        go("ledger")
        page.locator("#proofPanel").wait_for()
        assert "NaN" not in page.locator("#proofPanel").inner_text()
        assert "8,460.00" in page.locator("#proofPanel").inner_text()
        learned = page.locator("#learnedCorrections")
        assert "Labour rate" in learned.inner_text()
        assert "47.0" in learned.inner_text()
        learned.locator("a").first.click()
        page.get_by_text("Download Tally XML").wait_for()

        # Submit via the real queue and review UI, with an offline substitute for inference.
        class OfflinePipeline:
            def close(self):
                pass

        def submitted(agent, **payload):
            assert payload["input_format"] == "text"
            assert payload["text_content"] == "Test return"
            return pending(agent.db, key="offline-review", rate=None)

        monkeypatch.setattr("app.server.SIEPipeline", OfflinePipeline)
        monkeypatch.setattr("app.server.KarigarDeskAgent.process_submission", submitted)
        page.get_by_role("button", name="New settlement").click()
        page.locator("#formats").get_by_text("Message").click()
        page.locator("#customText").fill("Test return")
        page.locator("#customBtn").click()
        page.wait_for_url("**/#review/offline-review")
        page.locator("#activeProposalCard").wait_for()
        assert "offline-review" in page.locator("#activeProposalCard").inner_text()
        assert "47.0" in page.locator("#pastCorrections").inner_text()
        assert page.locator("[name=labour_rate_per_unit]").input_value() == ""
        assert app.state.db.trial_balance()["vouchers_posted"] == 1
        go("overview")
        assert "Unit rate corrected" in page.locator(".recent").inner_text()
        assert "1 of 2 posted" in page.locator(".outcome-total").inner_text()
        # The dashboard shows net payable, including GST and less withheld tax.
        assert "8,798.40" in page.locator(".outcome-total").inner_text()


def test_dashboard_outcomes_and_filtered_totals(tmp_path):
    source = Path(__file__).resolve().parents[1] / "examples" / "demo_run_output.json"
    cases = json.loads(source.read_text(encoding="utf-8"))["cases"]
    with workbench(tmp_path, 1300) as (app, _, page):
        db = app.state.db
        for prefix, edits in [
            ("case4a_", None),
            ("case3b_", None),
            ("case1a_", {"finished_qty": 180}),
            ("case3a_", {}),
            ("case2d_", {"claimed_labour_total": 28047}),
        ]:
            raw = next(c for c in cases if c["source_name"].startswith(prefix))
            p = SettlementProposal.model_validate(raw)
            if edits is not None:
                p.decision = "AWAITING_APPROVAL"
                p.posted_voucher_no = p.trial_balance_proof = p.tally_xml = None
            db.save_proposal(p)
            if edits:
                p = recalculate(
                    db,
                    p,
                    Correction(
                        revision=0,
                        challan_no=p.challan_resolution.matched_id,
                        reason="Checked against original",
                        **edits,
                    ),
                )
            if edits is not None:
                db.post_approved_settlement(p, confirm_pricing=True)

        page.goto("http://testserver/")
        panel = page.locator(".recent")
        panel.wait_for()
        assert panel.locator(".entry").count() == 5
        for title, detail, amount in [
            ("Cotton Grey", "Reply drafted", "—"),
            ("Brass Rod", "45 kg excess", "—"),
            ("Poplin", "118 → 180 pcs", "₹8,424.00"),
            ("Surat", "Approved without edits", "₹40,480.00"),
            ("Erode", "₹28,047", "₹27,766.53"),
        ]:
            row = panel.locator(".entry").filter(has_text=title)
            assert detail in row.locator(".outcome").inner_text()
            assert row.locator(".amount").inner_text().startswith(amount)
        assert "3 of 5 posted" in panel.inner_text()
        assert "₹76,670.53" in panel.locator(".outcome-total").inner_text()
        for width in (1300, 801, 681, 390, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert panel.evaluate("e => e.scrollWidth <= e.clientWidth")
        panel.locator(".entry").filter(has_text="Brass Rod").click()
        page.get_by_text("Posting is on hold").wait_for()
        assert not page.locator("#approve").count()
        page.locator('.reviewtop a[href="#settlements"]').click()
        page.locator("#filter").select_option("HELD_BY_RULE")
        assert "₹0.00" in page.locator(".outcome-total").inner_text()
        page.locator("#filter").select_option("APPROVED_AND_POSTED")
        page.locator("#search").fill("Surat")
        assert "₹40,480.00" in page.locator(".outcome-total").inner_text()
