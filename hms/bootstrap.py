"""Create the first administrator if none exists.

Usage:
  python -m hms.bootstrap --email admin@example.com --password 'a-long-password'
"""

from __future__ import annotations

import argparse
import sys

from hms.config import load_settings
from hms.db import init_db, make_session_factory
from hms.errors import HMSError
from hms.services.auth import bootstrap_admin


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap the first HMS administrator.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    args = parser.parse_args(argv)
    settings = load_settings()
    engine = init_db()
    factory = make_session_factory(engine)
    with factory() as session:
        try:
            user = bootstrap_admin(session, args.email, args.password)
            session.commit()
        except HMSError as exc:
            session.rollback()
            print(str(exc), file=sys.stderr)
            return 1
    print(f"Administrator created with user id {user.id}. Store the password securely; it cannot be recovered.")
    _ = settings
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
