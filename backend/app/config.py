"""Application settings, read once from environment variables.

Everything has a safe local-demo default so the app runs with no configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _parse_api_keys(raw: str) -> dict[str, str]:
    """Parse ``"key1:tenant1,key2:tenant2"`` into ``{key: tenant}``."""
    keys: dict[str, str] = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair:
            continue
        key, _, tenant = pair.partition(":")
        if key and tenant:
            keys[key.strip()] = tenant.strip()
    return keys


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    # Demo mode lets requests without an API key act as the "demo" tenant.
    # It exists so the local demo works out of the box; it is NOT authentication.
    demo_mode: bool
    demo_tenant: str
    api_keys: dict[str, str] = field(default_factory=dict)
    max_upload_bytes: int = 50 * 1024 * 1024
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    decision_timeout_ms: float = 25.0
    # Hosted-demo options (all off by default for local development):
    # a single shared password gating the whole site, a directory of built frontend
    # files to serve, and whether to generate the demo dataset at startup.
    site_password: str | None = None
    static_dir: Path | None = None
    seed_demo_data: bool = False


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("YI_DATA_DIR", BACKEND_ROOT / ".data"))
    static_dir = os.environ.get("YI_STATIC_DIR")
    return Settings(
        site_password=os.environ.get("KOTAN_DEMO_PASSWORD") or None,
        static_dir=Path(static_dir) if static_dir else None,
        seed_demo_data=os.environ.get("YI_SEED_DEMO", "false").lower() in ("1", "true", "yes"),
        data_dir=data_dir,
        demo_mode=os.environ.get("YI_DEMO_MODE", "true").lower() in ("1", "true", "yes"),
        demo_tenant=os.environ.get("YI_DEMO_TENANT", "demo"),
        api_keys=_parse_api_keys(os.environ.get("YI_API_KEYS", "")),
        max_upload_bytes=int(os.environ.get("YI_MAX_UPLOAD_MB", "50")) * 1024 * 1024,
        cors_origins=tuple(
            o.strip()
            for o in os.environ.get(
                "YI_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
            ).split(",")
            if o.strip()
        ),
        decision_timeout_ms=float(os.environ.get("YI_DECISION_TIMEOUT_MS", "25")),
    )
