"""FastAPI application factory.

Run locally:  uvicorn app.main:app --reload --port 8000   (from backend/)
OpenAPI docs: http://localhost:8000/docs
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.routes import API_VERSION, router, v1
from .config import Settings, load_settings
from .domain.ingestion import IngestionError
from .services.simulation import SimulationUnsupported
from .storage.store import NotFound, Storage
from .web import install_frontend, install_password_gate, seed_demo_data

log = logging.getLogger("kotan")

DESCRIPTION = """
KOTAN.ai — Price-Floor Optimization for Publishers & SSPs (demo API).

**Demo mode:** without an `X-API-Key` header, requests act as the `demo` tenant. This is a local
convenience, not authentication; do not expose this service publicly.

Units: prices are CPM in the dataset currency; revenue is in the dataset currency.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="KOTAN.ai API", version=API_VERSION, description=DESCRIPTION)
    app.state.settings = settings
    app.state.storage = Storage(settings.data_dir)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["*"],
                       allow_headers=["*"])

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(IngestionError)
    async def _ingestion(_: Request, exc: IngestionError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(SimulationUnsupported)
    async def _unsupported(_: Request, exc: SimulationUnsupported) -> JSONResponse:
        return JSONResponse({"detail": str(exc), "requires": exc.requires}, status_code=422)

    @app.exception_handler(ValueError)
    async def _value(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, HTTPException):
            raise exc
        # Log the error type and path only -- never request bodies, which may contain customer data.
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Internal error. See server logs."}, status_code=500)

    app.include_router(router)
    app.include_router(v1)
    # Hosted-demo features; each is a no-op unless configured (see web.py).
    install_password_gate(app, settings)
    install_frontend(app, settings)  # registered last: its catch-all route must not shadow the API
    seed_demo_data(app.state.storage, settings)
    return app


app = create_app()
