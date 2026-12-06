"""Offline FastAPI route & fixture tests (no live SIE network calls required)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.server import app


def test_web_ui_and_fixture_routes():
    with TestClient(app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "KarigarDesk" in r_home.text

        r_state = client.get("/api/state")
        assert r_state.status_code == 200
        data = r_state.json()
        assert len(data["demo_cases"]) == 5
        assert len(data["karigars"]) == 4
        assert len(data["challans"]) == 5
        assert data["trial_balance"]["balanced"] is True

        for fname in (
            "case1_marathi_voice.mp3",
            "case2_handwritten_parchi.png",
            "case4_surat_gst_bill.pdf",
        ):
            rf = client.get(f"/api/fixtures/{fname}")
            assert rf.status_code == 200
            assert len(rf.content) > 1000

        r_reset = client.post("/api/reset")
        assert r_reset.status_code == 200
        assert r_reset.json()["ok"] is True
