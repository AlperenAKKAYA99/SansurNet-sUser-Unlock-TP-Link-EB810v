from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from pathlib import Path

LogCallback = Callable[[dict[str, str]], None]


class CallbackLogHandler(logging.Handler):
    """Forward structured log records to an in-process UI callback."""

    def __init__(self, callback: LogCallback) -> None:
        super().__init__(level=logging.DEBUG)
        self.callback = callback
        self.setFormatter(logging.Formatter("%(asctime)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.callback(
                {
                    "time": self.formatTime(record, "%H:%M:%S"),
                    "level": record.levelname,
                    "message": record.getMessage(),
                }
            )
        except Exception:
            pass


def setup_logging(
    log_file: str | None = None,
    verbose: bool = False,
    on_log: LogCallback | None = None,
) -> logging.Logger:
    logger = logging.getLogger("suser_unlock")
    logger.setLevel(logging.DEBUG)
    for handler in list(logger.handlers):
        try:
            handler.close()
        except Exception:
            pass
        logger.removeHandler(handler)
    logger.propagate = False

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")

    if sys.stdout is not None:
        console = logging.StreamHandler(sys.stdout)
        console.setLevel(logging.DEBUG if verbose else logging.INFO)
        console.setFormatter(fmt)
        logger.addHandler(console)

    if log_file:
        target = Path(log_file)
        if target.parent and str(target.parent) not in ("", "."):
            target.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(target, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)

    if on_log is not None:
        logger.addHandler(CallbackLogHandler(on_log))

    return logger


def close_logging(logger: logging.Logger) -> None:
    """Flush and close all handlers attached to the logger."""

    for handler in list(logger.handlers):
        try:
            handler.flush()
            handler.close()
        except Exception:
            pass
        logger.removeHandler(handler)
