"""Offline availability of the baseline cases and additional photographic examples."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.server import create_app
from karigardesk.fixtures import DEMO_CASES, FIXTURES_DIR, local_photos


def test_web_ui_and_fixture_routes(tmp_path):
    app = create_app(tmp_path / 'demo.db', allow_reset=True)
    with TestClient(app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "KarigarDesk" in r_home.text

        r_state = client.get("/api/state")
        assert r_state.status_code == 200
        data = r_state.json()
        assert len(DEMO_CASES) == 13
        assert data["demo_cases"] == local_photos(FIXTURES_DIR) + DEMO_CASES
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


def test_local_photos_are_opt_in_and_confined(tmp_path):
    folder = tmp_path / "fixtures"
    folder.mkdir()
    (folder / "real_sample.jpg").touch()
    (tmp_path / "real_other.jpg").touch()
    assert local_photos(folder) == []
    names = ["real_sample.jpg", "real_missing.png", "../real_other.jpg", "real_sample.jpg", "unlisted.txt"]
    (folder / "photos.local.json").write_text(json.dumps([{"filename": n} for n in names]))
    assert [item["filename"] for item in local_photos(folder)] == ["real_sample.jpg"]
    assert all(not item["id"].startswith("real-") for item in DEMO_CASES)
