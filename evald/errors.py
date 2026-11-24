"""Generic error classification for agent runs.

No agent names live here. Adapters/records provide an outcome and text; the
policy maps them to a standard error class, retry/blocked behavior and cooldown.
Agent-specific wording can be added in configs/error_policy.json without code
changes.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CLASSES: dict[str, dict[str, Any]] = {
    "quota": {
        "patterns": [
            r"usage limit",
            r"\bquota\b",
            r"rate limit",
            r"too many requests",
            r"\b429\b",
            r"5[- ]hour",
            r"weekly.*limit",
        ],
        "state": "blocked",
        "error_class": "blocked_quota",
        "retryable": True,
        "cooldown_seconds": 18000,
        "requires_action": False,
    },
    "auth": {
        "patterns": [
            r"token.*rejected",
            r"re-?login",
            r"unauthorized",
            r"\b401\b",
            r"\b403\b",
            r"authentication",
            r"invalid.*token",
            r"expired.*token",
        ],
        "state": "blocked",
        "error_class": "blocked_auth",
        "retryable": False,
        "cooldown_seconds": 0,
        "requires_action": True,
    },
    "network": {
        "patterns": [
            r"connection refused",
            r"connection reset",
            r"network is unreachable",
            r"\bdns\b",
            r"econn",
            r"timed out",
        ],
        "state": "blocked",
        "error_class": "blocked_network",
        "retryable": True,
        "cooldown_seconds": 300,
        "requires_action": False,
    },
    "evaluator": {
        "patterns": [
            r"invalid_evaluator",
            r"verifier.*error",
            r"evaluation error",
        ],
        "state": "failed",
        "error_class": "invalid_evaluator",
        "retryable": False,
        "cooldown_seconds": 0,
        "requires_action": False,
    },
    "crash": {
        "patterns": [
            r"segmentation",
            r"crashed",
            r"exit code",
            r"command not found",
        ],
        "state": "failed",
        "error_class": "agent_crash",
        "retryable": True,
        "cooldown_seconds": 60,
        "requires_action": False,
    },
    "service": {
        "patterns": [],
        "state": "blocked",
        "error_class": "service_unavailable",
        "retryable": True,
        "cooldown_seconds": 300,
        "requires_action": False,
    },
}

CLASS_ORDER = ("quota", "auth", "network", "evaluator", "crash")


@dataclass(frozen=True)
class ErrorInfo:
    code: str
    state: str  # scored | blocked | failed
    error_class: str | None
    retryable: bool
    cooldown_seconds: int
    requires_action: bool
    message: str


class ErrorPolicy:
    def __init__(self, classes: dict[str, dict[str, Any]] | None = None):
        self.classes: dict[str, dict[str, Any]] = {}
        for name, cfg in DEFAULT_CLASSES.items():
            override = (classes or {}).get(name) or {}
            self.classes[name] = {**cfg, **override}
        for name, cfg in (classes or {}).items():
            if name not in self.classes:
                self.classes[name] = dict(cfg)

    @classmethod
    def from_file(cls, path: Path | str | None) -> "ErrorPolicy":
        if not path:
            return cls()
        file_path = Path(path)
        if not file_path.is_file():
            return cls()
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        return cls(data.get("classes") if isinstance(data, dict) else None)

    def classify(self, outcome: str | None, text: str = "") -> ErrorInfo:
        outcome = str(outcome or "")
        message = text or ""
        if outcome == "timeout":
            return ErrorInfo(
                code="timeout",
                state="scored",
                error_class=None,
                retryable=False,
                cooldown_seconds=0,
                requires_action=False,
                message=message,
            )
        haystack = f"{outcome} {message}".lower()
        for name in CLASS_ORDER:
            cfg = self.classes[name]
            for pattern in cfg.get("patterns") or []:
                if re.search(pattern, haystack, re.I):
                    return self._info(name, cfg, message)
        if outcome == "invalid_evaluator":
            return self._info("evaluator", self.classes["evaluator"], message)
        if outcome in {"service_error", "agent_error", "error"}:
            return self._info("service", self.classes["service"], message)
        return ErrorInfo("ok", "scored", None, False, 0, False, message)

    @staticmethod
    def _info(name: str, cfg: dict[str, Any], message: str) -> ErrorInfo:
        return ErrorInfo(
            code=name,
            state=str(cfg.get("state", "failed")),
            error_class=(str(cfg["error_class"]) if cfg.get("error_class") else None),
            retryable=bool(cfg.get("retryable", False)),
            cooldown_seconds=int(cfg.get("cooldown_seconds", 0) or 0),
            requires_action=bool(cfg.get("requires_action", False)),
            message=message,
        )
