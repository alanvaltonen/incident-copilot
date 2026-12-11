"""The page works without the server: recorded runs, static build, offline ZIP, CORS."""
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import config, main
from scripts import build_static

STATIC = main.STATIC_DIR


def test_page_loads_classic_scripts_with_relative_paths():
    """Modules and absolute paths break when index.html is opened as a file."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'type="module"' not in html and 'src="/' not in html and 'href="/' not in html
    for name in ("static/config.js", "static/demo-data.js", "static/app.js"):
        assert f'src="{name}"' in html
    assert html.index("config.js") < html.index("demo-data.js") < html.index("app.js")


def test_demo_data_has_no_secrets_or_logs_and_matches_the_api():
    data = build_static.demo_data()
    client = TestClient(main.app)
    assert data["incidents"] == client.get("/api/incidents").json()
    blob = json.dumps(data)
    assert "You are Incident Copilot" not in blob          # no system prompt
    assert "ANTHROPIC_API_KEY" not in blob and "sk-ant" not in blob
    for inc_id, detail in data["details"].items():
        assert "logs" not in detail and "truth" not in detail
        assert data["answer_keys"][inc_id]["severity"].startswith("SEV")


def test_recordings_are_complete_real_runs():
    recs = sorted(build_static.RECORDINGS.glob("*.json"))
    if not recs:
        pytest.skip("no recordings yet (scripts/record_demo.py)")
    for path in recs:
        rec = json.loads(path.read_text(encoding="utf-8"))
        types = [e["event"]["type"] for e in rec["events"]]
        assert types[0] == "triage_start" and types[1] == "triage" and types[-1] == "final", path.name
        final = rec["events"][-1]["event"]
        assert "transcript" not in final and final["investigation"]["severity"].startswith("SEV")
        times = [e["t"] for e in rec["events"]]
        assert times == sorted(times)


def test_static_site_and_offline_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(build_static, "ROOT", tmp_path)
    static = tmp_path / "static-src"          # a copy, so the test never writes into app/static
    static.mkdir()
    for name in ("index.html", "styles.css", "app.js", "favicon.svg", "ops.html", "ops.js"):
        (static / name).write_bytes((STATIC / name).read_bytes())
    (static / "demo-data.js").write_text("window.DEMO_DATA = null;", encoding="utf-8")
    monkeypatch.setattr(build_static, "STATIC", static)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "x.md").write_text("doc", encoding="utf-8")
    build_static.build_copy(tmp_path / "site", "https://api.example.test", "https://example.test/repo")
    cfg = (tmp_path / "site/static/config.js").read_text(encoding="utf-8")
    assert '"apiBase": "https://api.example.test"' in cfg
    html = (tmp_path / "site/index.html").read_text(encoding="utf-8")
    assert "connect-src 'self' https://api.example.test" in html
    assert 'src="static/app.js?v=' in html and 'href="static/styles.css?v=' in html   # cache busting

    z = build_static.build_zip(None)
    names = zipfile.ZipFile(z).namelist()
    assert {"incident-copilot/index.html", "incident-copilot/static/app.js", "incident-copilot/static/demo-data.js",
            "incident-copilot/OPEN-ME.txt", "incident-copilot/docs/x.md"} <= set(names)
    cfg = zipfile.ZipFile(z).read("incident-copilot/static/config.js").decode()
    assert '"apiBase": null' in cfg                      # offline copy never calls a server


def test_cors_only_for_listed_origin(monkeypatch):
    from importlib import reload
    monkeypatch.setenv("CORS_ORIGINS", "https://demo.example.test")
    reload(config)
    try:
        app = reload(main).app
        c = TestClient(app)
        ok = c.options("/api/limits", headers={"Origin": "https://demo.example.test", "Access-Control-Request-Method": "GET"})
        assert ok.headers.get("access-control-allow-origin") == "https://demo.example.test"
        bad = c.get("/api/limits", headers={"Origin": "https://evil.example.test"})
        assert "access-control-allow-origin" not in bad.headers
    finally:
        monkeypatch.delenv("CORS_ORIGINS")
        reload(config)
        reload(main)
