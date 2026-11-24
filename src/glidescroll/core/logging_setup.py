"""Structured rotating logging setup for GlideScroll."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from glidescroll.core.config import get_app_data_dir

DEFAULT_LOG_FORMAT = "%(asctime)s [%(levelname)s] [%(name)s:%(threadName)s] %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(
    log_dir: Path | None = None,
    debug: bool = False,
    log_to_console: bool = True,
) -> logging.Logger:
    """Configure rotating file logging in app data dir and optional console handler.

    Args:
        log_dir: Directory for glidescroll.log. Defaults to get_app_data_dir().
        debug: If True, set logging level to DEBUG, else INFO.
        log_to_console: If True, attach a stream handler to stdout.

    Returns:
        The configured root or package logger.
    """
    target_dir = log_dir or get_app_data_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "glidescroll.log"

    level = logging.DEBUG if debug else logging.INFO
    formatter = logging.Formatter(DEFAULT_LOG_FORMAT, datefmt=DEFAULT_DATE_FORMAT)

    logger = logging.getLogger("glidescroll")
    logger.setLevel(level)

    # Avoid duplicate handlers on re-configuration
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()

    # Rotating file handler (max 2 MB, 3 backups)
    try:
        file_handler = RotatingFileHandler(
            str(log_file),
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except Exception as exc:
        # If file logging cannot be opened, write to stderr
        sys.stderr.write(f"Failed to initialize rotating file log at {log_file}: {exc}\n")

    # Console handler
    if log_to_console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    logger.propagate = False
    return logger
