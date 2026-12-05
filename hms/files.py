from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from hms.config import Settings
from hms.errors import ValidationError

SIGNATURES = {
    b"%PDF": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"II*\x00": "image/tiff",
    b"MM\x00*": "image/tiff",
    b"RIFF": "image/webp",
}

EXT_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
}


def sniff_mime(data: bytes) -> str | None:
    for sig, mime in SIGNATURES.items():
        if data.startswith(sig):
            if mime == "image/webp" and b"WEBP" not in data[:16]:
                return None
            return mime
    return None


def validate_upload(settings: Settings, filename: str, data: bytes) -> str:
    if not data:
        raise ValidationError("The uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise ValidationError("The file exceeds the configured size limit.")
    ext = Path(filename).suffix.lower()
    expected = EXT_MIME.get(ext)
    if expected is None:
        raise ValidationError("Unsupported file type.")
    if ext != ".pdf" and ext.lstrip(".") not in settings.allowed_image_exts:
        raise ValidationError("This image format is not allowed.")
    sniffed = sniff_mime(data)
    if sniffed is None:
        raise ValidationError("The file signature is not recognized.")
    if sniffed != expected and not (expected == "image/jpeg" and sniffed == "image/jpeg"):
        if not (ext in {".jpg", ".jpeg"} and sniffed == "image/jpeg"):
            raise ValidationError("File content does not match the file extension.")
    return sniffed


def safe_storage_name(original: str) -> str:
    ext = Path(original).suffix.lower()
    if ext not in EXT_MIME:
        ext = ""
    return f"{uuid.uuid4().hex}{ext}"


def store_file(settings: Settings, patient_id: int, original: str, data: bytes) -> tuple[Path, str, str]:
    mime = validate_upload(settings, original, data)
    digest = hashlib.sha256(data).hexdigest()
    folder = settings.upload_dir / f"patient_{patient_id}"
    folder.mkdir(parents=True, exist_ok=True)
    name = safe_storage_name(original)
    dest = folder / name
    if dest.exists():
        name = safe_storage_name(original)
        dest = folder / name
    dest.write_bytes(data)
    stored = dest.resolve()
    upload_root = settings.upload_dir.resolve()
    if upload_root not in stored.parents and stored != upload_root:
        dest.unlink(missing_ok=True)
        raise ValidationError("Invalid storage path.")
    return stored, mime, digest


def sanitize_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", Path(name).name)[:180]
