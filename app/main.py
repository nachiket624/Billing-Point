"""Application entry point for Billing Point."""

from __future__ import annotations

import sys

from app.database import init_db
from app.services.system_service import configure_system_logging
from app.ui.main_window import run_app


def main() -> int:
    logger = configure_system_logging()
    logger.info("Starting Billing Point Desktop application")
    init_db()
    return run_app()


if __name__ == "__main__":
    sys.exit(main())
