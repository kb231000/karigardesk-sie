"""Offline FastAPI route & 12-fixture availability tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.server import app


def test_web_ui_and_12_fixture_routes():
    with TestClient(app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "KarigarDesk" in r_home.text

        r_state = client.get("/api/state")
        assert r_state.status_code == 200
        data = r_state.json()
        assert len(data["demo_cases"]) == 13
        assert len(data["karigars"]) == 5
        assert len(data["challans"]) == 7
        assert data["trial_balance"]["balanced"] is True

        for case in data["demo_cases"]:
            rf = client.get(f"/api/fixtures/{case['filename']}")
            assert rf.status_code == 200, f"Missing fixture {case['filename']}"
            assert len(rf.content) > 50

        r_reset = client.post("/api/reset")
        assert r_reset.status_code == 200
        assert r_reset.json()["ok"] is True
