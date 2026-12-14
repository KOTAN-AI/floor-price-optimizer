"""Hosted-demo support: a shared-password gate, serving the built frontend, and demo seeding.

None of this is active locally unless configured (see ``config.py``):

* ``KOTAN_DEMO_PASSWORD`` -- when set, every page and API call requires signing in once with this
  password. A signed, time-limited cookie then keeps the visitor signed in. This keeps a public
  demo link from being used by strangers; it is not per-user authentication.
* ``YI_STATIC_DIR`` -- directory containing the built frontend (``frontend/dist``). Served at ``/``
  with a fallback to ``index.html`` so client-side routes survive a page refresh.
* ``YI_SEED_DEMO`` -- generate the default demo dataset at startup when none exists, so a fresh
  container (whose disk is wiped on restart) is never empty.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import logging
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .storage.store import Storage

log = logging.getLogger("kotan")

COOKIE = "kotan_session"
SESSION_SECONDS = 12 * 3600
# Paths reachable without signing in. /health lets the host's health checks pass.
OPEN_PATHS = {"/login", "/health", "/favicon.svg"}
API_PREFIXES = ("/api/", "/openapi.json", "/docs", "/redoc")

LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>KOTAN.ai — Sign in</title><link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
 body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#14213d;
   font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b}}
 form{{background:#fcfcfb;border-radius:10px;padding:32px;width:320px;box-shadow:0 10px 30px rgba(0,0,0,.25)}}
 .brand{{font-family:Inter,system-ui,sans-serif;font-size:22px;margin-bottom:4px}}
 .brand b{{font-weight:800}} .brand span{{font-weight:400;color:#898781}}
 p{{margin:0 0 20px;font-size:13px;color:#52514e}}
 label{{font-size:12px;font-weight:600;color:#52514e}}
 input{{display:block;width:100%;box-sizing:border-box;margin:6px 0 16px;padding:9px 10px;font-size:14px;
   border:1px solid #e1e0d9;border-radius:6px}}
 button{{width:100%;padding:10px;border:0;border-radius:6px;background:#14213d;color:#fff;font-size:14px;
   font-weight:600;cursor:pointer}}
 .err{{color:#a12929;font-size:13px;margin:-6px 0 14px}}
</style></head>
<body><form method="post" action="/login">
 <div class="brand"><b>KOTAN</b><span>.ai</span></div>
 <p>Price-Floor Optimization for Publishers &amp; SSPs — demo</p>
 <input type="hidden" name="next" value="{next}">
 <label for="pw">Access password</label>
 <input id="pw" name="password" type="password" autocomplete="current-password" autofocus required>
 {error}<button type="submit">Sign in</button>
</form></body></html>"""


def _sign(key: bytes, expires: int) -> str:
    mac = hmac.new(key, str(expires).encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{mac}"


def _valid(key: bytes, token: str | None) -> bool:
    if not token or "." not in token:
        return False
    exp, _, mac = token.partition(".")
    if not exp.isdigit() or int(exp) < time.time():
        return False
    return hmac.compare_digest(_sign(key, int(exp)), token)


def _safe_next(target: str | None) -> str:
    # Only allow same-site relative paths, to avoid open redirects.
    if not target or not target.startswith("/") or target.startswith("//"):
        return "/"
    return target


def install_password_gate(app: FastAPI, settings: Settings) -> None:
    password = settings.site_password
    if not password:
        return
    # Key derived from the password plus a per-process random value: changing the password or
    # restarting the server signs everyone out.
    key = hashlib.sha256(password.encode() + secrets.token_bytes(32)).digest()

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        if path in OPEN_PATHS or _valid(key, request.cookies.get(COOKIE)):
            return await call_next(request)
        if path.startswith(API_PREFIXES):
            return JSONResponse({"detail": "Sign in required."}, status_code=401)
        nxt = path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={nxt}", status_code=303)

    @app.get("/login", include_in_schema=False)
    async def login_form(next: str = "/", error: str | None = None) -> HTMLResponse:
        msg = '<div class="err">Incorrect password.</div>' if error else ""
        return HTMLResponse(LOGIN_PAGE.format(next=html.escape(_safe_next(next)), error=msg))

    @app.post("/login", include_in_schema=False)
    async def login_submit(request: Request) -> Response:
        form = await request.form()
        nxt = _safe_next(str(form.get("next") or "/"))
        if not hmac.compare_digest(str(form.get("password") or "").encode(), password.encode()):
            await asyncio.sleep(0.5)  # slow down guessing
            return RedirectResponse(f"/login?error=1&next={nxt}", status_code=303)
        resp = RedirectResponse(nxt, status_code=303)
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        resp.set_cookie(COOKIE, _sign(key, int(time.time()) + SESSION_SECONDS), max_age=SESSION_SECONDS,
                        httponly=True, secure=https, samesite="lax")
        return resp

    @app.get("/logout", include_in_schema=False)
    async def logout() -> Response:
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(COOKIE)
        return resp


def install_frontend(app: FastAPI, settings: Settings) -> None:
    static: Path | None = settings.static_dir
    if static is None:
        return
    index = static / "index.html"
    if not index.exists():
        log.warning("YI_STATIC_DIR=%s has no index.html; frontend not served.", static)
        return
    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if path.startswith(("api/", "openapi.json", "docs", "redoc")):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = (static / path).resolve()
        if path and candidate.is_file() and static.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)  # client-side route: let React Router handle it


def seed_demo_data(storage: Storage, settings: Settings) -> None:
    if not settings.seed_demo_data:
        return
    from .domain.synthetic import SyntheticConfig
    from .services.datasets import create_synthetic

    store = storage.for_tenant(settings.demo_tenant)
    if store.list_datasets():
        return
    meta = create_synthetic(store, SyntheticConfig())
    log.info("Seeded demo dataset %s", meta.dataset_id)
