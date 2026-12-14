"""Hosted-demo features: password gate, frontend serving, demo-data seeding."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _client(tmp_path: Path, **kw) -> TestClient:
    s = Settings(data_dir=tmp_path / "data", demo_mode=True, demo_tenant="demo", **kw)
    return TestClient(create_app(s), follow_redirects=False)


def _static(tmp_path: Path) -> Path:
    d = tmp_path / "static"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html>KOTAN app</html>")
    (d / "assets" / "app.js").write_text("console.log(1)")
    (d / "favicon.svg").write_text("<svg/>")
    return d


def test_no_gate_when_password_unset(tmp_path):
    c = _client(tmp_path)
    assert c.get("/api/v1/datasets").status_code == 200
    assert c.get("/login").status_code == 404


def test_password_gate(tmp_path):
    c = _client(tmp_path, site_password="test-password", static_dir=_static(tmp_path))
    assert c.get("/health").status_code == 200  # host health checks stay open
    r = c.get("/api/v1/datasets")
    assert r.status_code == 401 and r.json()["detail"] == "Sign in required."
    r = c.get("/simulator")
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/simulator"
    assert "Access password" in c.get("/login").text

    bad = c.post("/login", data={"password": "nope", "next": "/simulator"})
    assert bad.status_code == 303 and "error=1" in bad.headers["location"]
    assert c.get("/api/v1/datasets").status_code == 401

    ok = c.post("/login", data={"password": "test-password", "next": "/simulator"})
    assert ok.status_code == 303 and ok.headers["location"] == "/simulator"
    assert "httponly" in ok.headers["set-cookie"].lower()
    assert c.get("/api/v1/datasets").status_code == 200
    assert "KOTAN app" in c.get("/simulator").text

    c.get("/logout")
    assert c.get("/api/v1/datasets").status_code == 401


def test_login_rejects_open_redirect(tmp_path):
    c = _client(tmp_path, site_password="pw")
    r = c.post("/login", data={"password": "pw", "next": "//evil.example.com"})
    assert r.headers["location"] == "/"
    assert 'value="/"' in c.get("/login?next=https://evil.example.com").text


def test_tampered_cookie_rejected(tmp_path):
    c = _client(tmp_path, site_password="pw")
    c.cookies.set("kotan_session", "99999999999.deadbeef")
    assert c.get("/api/v1/datasets").status_code == 401


def test_frontend_served_with_spa_fallback(tmp_path):
    c = _client(tmp_path, static_dir=_static(tmp_path))
    assert "KOTAN app" in c.get("/").text
    assert "KOTAN app" in c.get("/experiments").text  # client-side route survives refresh
    assert c.get("/assets/app.js").text == "console.log(1)"
    assert c.get("/favicon.svg").status_code == 200
    assert c.get("/api/v1/nope").status_code == 404  # API paths never fall back to the app
    assert c.get("/api/v1/datasets").status_code == 200
    assert "KOTAN app" in c.get("/../../etc/passwd").text  # traversal falls back to index, never a file


def test_demo_data_seeded_once(tmp_path):
    c = _client(tmp_path, seed_demo_data=True)
    ds = c.get("/api/v1/datasets").json()
    assert len(ds) == 1 and ds[0]["source_kind"] == "synthetic"
    c2 = _client(tmp_path, seed_demo_data=True)  # restart with the same disk: no duplicate
    assert len(c2.get("/api/v1/datasets").json()) == 1
