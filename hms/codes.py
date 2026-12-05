from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session


def unique_code(session: Session, model, field: str, prefix: str, nbytes: int = 4) -> str:
    column = getattr(model, field)
    for _ in range(20):
        code = f"{prefix}-{secrets.token_hex(nbytes).upper()}"
        if session.scalar(select(model).where(column == code)) is None:
            return code
    raise RuntimeError("Unable to allocate a unique code")
