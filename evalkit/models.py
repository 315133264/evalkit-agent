from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


CATEGORIES = ("development", "understanding", "image", "video", "performance", "generic")
AXES = ("delivery", "repair", "visual", "maintenance", "robustness", "understanding", "media", "performance", "custom")
SCORING_STRATEGIES = ("weighted", "count", "f1", "custom", "media")
PASS_RULES = ("all_required", "none", "threshold")
VERIFICATION_MODES = ("command", "manual", "composite")


@dataclass
class RubricItem:
    id: str
    title: str
    required: bool = False
    weight: float = 1.0
    description: str = ""
    verifier_key: str | None = None
    manual: bool = False
    kind: str = "check"  # check | quality


@dataclass
class TaskPack:
    root: Path
    spec: dict[str, Any]
    prompt: str
    rubric: dict[str, Any]
    rubric_items: list[RubricItem]
    task_hash: str

    @property
    def id(self) -> str:
        return str(self.spec["id"])

    @property
    def version(self) -> str:
        return str(self.spec.get("version", "0.1"))

    @property
    def category(self) -> str:
        return str(self.spec.get("category", "generic"))

    @property
    def axis(self) -> str:
        return str(self.spec.get("axis", self.category))

    @property
    def title(self) -> str:
        return str(self.spec.get("title", self.id))

    @property
    def repeats(self) -> int:
        return max(1, int(self.spec.get("repeats", 1)))

    @property
    def datasets(self) -> dict[str, dict[str, Any]]:
        raw = self.spec.get("datasets") or {}
        if not isinstance(raw, dict):
            return {}
        return {str(name): value for name, value in raw.items() if isinstance(value, dict)}

    @property
    def models(self) -> dict[str, str]:
        raw = self.spec.get("models") or {}
        return {str(key): str(value) for key, value in raw.items() if isinstance(value, str)}

    @property
    def reasoning_effort_overrides(self) -> dict[str, str]:
        raw = self.spec.get("reasoning_effort") or {}
        return {str(key): str(value) for key, value in raw.items() if isinstance(value, str)}

    @property
    def time_limit_seconds(self) -> int:
        return int(self.spec.get("time_limit_seconds", 0))

    @property
    def points(self) -> float:
        return float(self.spec.get("points", 0))

    @property
    def scoring(self) -> dict[str, Any]:
        merged = dict(self.spec.get("scoring", {}))
        merged.update(self.rubric.get("scoring", {}))
        return merged

    @property
    def verification(self) -> dict[str, Any]:
        return dict(self.spec.get("verification", {}))

    @property
    def media(self) -> dict[str, Any]:
        return dict(self.spec.get("media", {}))

    @property
    def media_floor(self) -> bool:
        return bool(self.spec.get("media_floor", False))

    @property
    def advanced(self) -> bool:
        return bool(self.spec.get("advanced", False))

    @property
    def scored_only(self) -> bool:
        return bool(self.spec.get("scored_only", False))


@dataclass
class AgentConfig:
    id: str
    name: str
    builtin: str | None = None
    command: list[str] | str | None = None
    prompt_mode: str = "stdin"
    shell: bool = False
    env: dict[str, str] = field(default_factory=dict)
    timeout_grace_seconds: int = 30
    version_command: list[str] | str | None = None
    model: str | None = None
    reasoning_effort: str | None = None
    reasoning_hint: str | None = None
    model_controllable: bool = True
    image_flag: str | None = None
    track: str = "current_configuration"
    isolation: dict[str, Any] = field(default_factory=dict)
    webhook: dict[str, Any] = field(default_factory=dict)
    arana: dict[str, Any] = field(default_factory=dict)
    zcode: dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    @property
    def config_id(self) -> str:
        return self.id
