"""Logging setup (rotating file + console) without third-party dependencies."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_CONFIGURED = False
_LOG_FILE: Path | None = None


def setup_logging(log_file: Path | None = None, level: int = logging.INFO) -> None:
    global _CONFIGURED, _LOG_FILE
    if _CONFIGURED:
        target = log_file.resolve() if log_file is not None else None
        if target == _LOG_FILE:
            return
        # Tests (and embedded use) may open a second data directory in the
        # same process.  Rebind the rotating file handler to the new location
        # instead of silently keeping the first directory's log.
        root = logging.getLogger()
        for handler in list(root.handlers):
            if isinstance(handler, RotatingFileHandler):
                root.removeHandler(handler)
                handler.close()
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            formatter = logging.Formatter(_LOG_FORMAT)
            file_handler = RotatingFileHandler(
                target, maxBytes=1_500_000, backupCount=4, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            file_handler.setLevel(level)
            root.addHandler(file_handler)
        _LOG_FILE = target
        return
    root = logging.getLogger()
    root.setLevel(level)
    formatter = logging.Formatter(_LOG_FORMAT)

    console = logging.StreamHandler(stream=sys.stderr)
    console.setFormatter(formatter)
    console.setLevel(logging.WARNING)
    root.addHandler(console)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_file, maxBytes=1_500_000, backupCount=4, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        root.addHandler(file_handler)
        _LOG_FILE = log_file.resolve()
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
