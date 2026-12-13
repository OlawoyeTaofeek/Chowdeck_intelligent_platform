"""Logging setup shared by the command-line jobs (ingestion, bronze, ...)."""

from __future__ import annotations

import logging
import sys

PACKAGE_LOGGER = "chowdeck_intelligent_platform"


def configure_logging(level: int = logging.INFO) -> None:
    """Send this project's logs to stderr through its own handler.

    Not logging.basicConfig(): creating a dlt pipeline imports Airflow (installed in this venv),
    and Airflow's logging setup redirects the ROOT handler into memory, which silently
    swallowed every log line, errors included. A handler on our package logger is not touched.

    Modules must log through a fixed name under the package (not __name__, which is
    "__main__" under `python -m`), e.g. logging.getLogger("chowdeck_intelligent_platform.lakehouse.bronze").
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    package_logger = logging.getLogger(PACKAGE_LOGGER)
    package_logger.handlers[:] = [handler]
    package_logger.setLevel(level)
    package_logger.propagate = False
