"""Logging: console + rotating file + in-memory ring for the dashboard, always redacted."""

from __future__ import annotations

import logging
import logging.handlers
import time
import warnings
from collections import deque
from pathlib import Path
from typing import Any

from .security.redact import redact_text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001  # pragma: no cover
            return True
        record.msg = redact_text(msg)
        record.args = ()
        return True


class RingHandler(logging.Handler):
    """Keeps recent log records in memory for the Logs page and `jarvis logs`."""

    def __init__(self, capacity: int = 2000):
        super().__init__()
        self.records: deque[dict[str, Any]] = deque(maxlen=capacity)
        self.sink = None  # optional callable(record_dict) for persistence of warnings+

    def emit(self, record: logging.LogRecord) -> None:
        item = {
            "ts": record.created,
            "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created)),
            "level": record.levelname,
            "source": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            item["message"] += " | " + redact_text(logging.Formatter().formatException(record.exc_info)).splitlines()[-1]
        self.records.append(item)
        if self.sink and record.levelno >= logging.WARNING:
            try:
                self.sink(item)
            except Exception:  # noqa: BLE001  # pragma: no cover
                pass

    def query(self, level: str | None = None, source: str | None = None, search: str | None = None,
              limit: int = 200) -> list[dict[str, Any]]:
        levels = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
        min_level = levels.get((level or "DEBUG").upper(), 10)
        out = [r for r in self.records
               if levels.get(r["level"], 0) >= min_level
               and (not source or r["source"].startswith(source))
               and (not search or search.lower() in r["message"].lower())]
        return out[-limit:]


RING = RingHandler()
_configured = False


def configure_logging(log_dir: Path | None = None, level: str = "INFO") -> RingHandler:
    global _configured
    root = logging.getLogger()
    if _configured:
        root.setLevel(level)
        return RING
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    redactor = RedactingFilter()
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console.addFilter(redactor)
    root.addHandler(console)
    RING.addFilter(redactor)
    root.addHandler(RING)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(log_dir / "jarvis.log", maxBytes=2_000_000, backupCount=5,
                                                  encoding="utf-8")
        fh.setFormatter(fmt)
        fh.addFilter(redactor)
        root.addHandler(fh)
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic", "uvicorn.access", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # Harmless start-up chatter from the speech libraries: onnxruntime probes for a GPU, and the
    # model hub suggests a token that public models don't need.
    logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", message=".*CUDAExecutionProvider.*")
    warnings.filterwarnings("ignore", message=".*unauthenticated requests to the HF Hub.*")
    _configured = True
    return RING
