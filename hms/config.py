from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    upload_dir: Path
    secret_key: str
    max_upload_bytes: int
    allowed_image_exts: frozenset[str]
    tesseract_cmd: str | None
    bootstrap_admin_email: str | None
    bootstrap_admin_password: str | None
    local_token_display: bool = False
    environment: str = "development"


def load_settings() -> Settings:
    upload = Path(os.getenv("HMS_UPLOAD_DIR", str(ROOT_DIR / "data" / "uploads")))
    if not upload.is_absolute():
        upload = (ROOT_DIR / upload).resolve()
    max_mb = int(os.getenv("HMS_MAX_UPLOAD_MB", "10"))
    exts = os.getenv("HMS_ALLOWED_IMAGE_EXTS", "png,jpg,jpeg,tif,tiff,webp")
    tess = os.getenv("HMS_TESSERACT_CMD", "").strip() or None
    email = os.getenv("HMS_BOOTSTRAP_ADMIN_EMAIL", "").strip() or None
    password = os.getenv("HMS_BOOTSTRAP_ADMIN_PASSWORD", "").strip() or None
    default_db = "sqlite:///" + (ROOT_DIR / "data" / "hms.db").as_posix()
    environment = os.getenv("HMS_ENVIRONMENT", "development").strip().lower()
    requested_token_display = _bool("HMS_LOCAL_TOKEN_DISPLAY", False)
    return Settings(
        database_url=os.getenv("HMS_DATABASE_URL", default_db),
        upload_dir=upload,
        secret_key=os.getenv("HMS_SECRET_KEY", "dev-only-change-me"),
        max_upload_bytes=max(1, max_mb) * 1024 * 1024,
        allowed_image_exts=frozenset(e.strip().lower() for e in exts.split(",") if e.strip()),
        tesseract_cmd=tess,
        bootstrap_admin_email=email,
        bootstrap_admin_password=password,
        local_token_display=requested_token_display and environment in {"development", "test"},
        environment=environment,
    )
