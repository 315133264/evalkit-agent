"""Configuration for the evald service."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ServiceConfig:
    root: Path
    db_path: Path
    host: str = "127.0.0.1"
    port: int = 8780
    tasks_dir: Path | None = None
    suites_dir: Path | None = None
    agents_config: Path | None = None
    tiers_config: Path | None = None
    worker: dict[str, Any] = field(default_factory=dict)
    scheduler: dict[str, Any] = field(default_factory=dict)
    calibration_url: str = "http://127.0.0.1:8770"
    calibration_dir: Path | None = None
    logging: dict[str, Any] = field(default_factory=dict)

    @property
    def execution_agents_config(self) -> Path:
        return self._resolve(self.worker.get("agent_config") or self.agents_config, self.root)

    @property
    def inputs_dir(self) -> Path:
        return self.db_path.parent / "manifests" / "inputs"

    def __post_init__(self) -> None:
        root = self.root.resolve()
        object.__setattr__(self, "root", root)
        object.__setattr__(self, "db_path", self._resolve(self.db_path, root))
        object.__setattr__(self, "tasks_dir", self._resolve(self.tasks_dir or root / "tasks", root))
        object.__setattr__(self, "suites_dir", self._resolve(self.suites_dir or root / "suites", root))
        object.__setattr__(self, "agents_config", self._resolve(self.agents_config or root / "configs" / "agents.json", root))
        object.__setattr__(self, "tiers_config", self._resolve(self.tiers_config or root / "configs" / "tiers.json", root))
        object.__setattr__(self, "calibration_dir", self._resolve(self.calibration_dir or root / "reports" / "v1" / "calibration", root))

    @staticmethod
    def _resolve(path: Path | str, root: Path) -> Path:
        value = Path(path)
        return value.resolve() if value.is_absolute() else (root / value).resolve()

    @classmethod
    def from_file(cls, path: Path | str) -> "ServiceConfig":
        config_path = Path(path).resolve()
        data = json.loads(config_path.read_text(encoding="utf-8"))
        base = config_path.parent.parent if config_path.parent.name == "configs" else config_path.parent
        root = Path(data.get("root", base))
        if not root.is_absolute():
            root = (base / root).resolve()
        return cls(
            root=root,
            db_path=Path(data.get("db_path", "var/evald.db")),
            host=str(data.get("host", "127.0.0.1")),
            port=int(data.get("port", 8780)),
            tasks_dir=Path(data["tasks_dir"]) if data.get("tasks_dir") else None,
            suites_dir=Path(data["suites_dir"]) if data.get("suites_dir") else None,
            agents_config=Path(data["agents_config"]) if data.get("agents_config") else None,
            tiers_config=Path(data["tiers_config"]) if data.get("tiers_config") else None,
            worker=dict(data.get("worker") or {}),
            scheduler=dict(data.get("scheduler") or {}),
            calibration_url=str(data.get("calibration_url") or "http://127.0.0.1:8770"),
            calibration_dir=Path(data["calibration_dir"]) if data.get("calibration_dir") else None,
            logging=dict(data.get("logging") or {}),
        )
