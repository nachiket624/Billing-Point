"""Application entry point for Billing Point."""

from __future__ import annotations

import sys

from app.database import init_db
from app.ui.main_window import run_app


def main() -> int:
    init_db()
    return run_app()


if __name__ == "__main__":
    sys.exit(main())
