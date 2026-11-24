"""Local logging setup for evald: rotating file + optional stderr, with redaction."""
from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import ServiceConfig

_SECRET_RE = re.compile(
    r"(?i)\b(token|authorization|api[_-]?key|secret|password)\b(\s*[:=]\s*)(?:bearer\s+)?([^\s,;]+)"
)
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")


def redact(text: str) -> str:
    text = _SECRET_RE.sub(r"\1\2***", text)
    return _BEARER_RE.sub(r"\1***", text)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        record.msg = redact(message)
        record.args = ()
        return True


def log_dir(config: ServiceConfig) -> Path:
    raw = str((config.logging or {}).get("dir") or "var/logs")
    path = Path(raw)
    return path.resolve() if path.is_absolute() else (config.root / path).resolve()


def setup_logging(config: ServiceConfig, *, console: bool = True) -> Path:
    directory = log_dir(config)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "evald.log"
    level_name = str((config.logging or {}).get("level") or "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    max_bytes = int((config.logging or {}).get("max_bytes") or 10 * 1024 * 1024)
    backup_count = int((config.logging or {}).get("backup_count") or 5)

    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_evald_handler", False):
            root.removeHandler(handler)
            handler.close()

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    file_handler = RotatingFileHandler(
        path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(RedactingFilter())
    file_handler._evald_handler = True  # type: ignore[attr-defined]
    root.addHandler(file_handler)

    if console:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        stream.addFilter(RedactingFilter())
        stream._evald_handler = True  # type: ignore[attr-defined]
        root.addHandler(stream)

    root.setLevel(level)
    return path
