from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional


class TeleopRecorder:
    def __init__(self, log_file: Optional[str] = None, enabled: bool = False) -> None:
        self._requested_log_file = log_file
        self._log_file: Optional[Path] = Path(log_file) if log_file else None
        self.enabled = enabled

    @property
    def log_file(self) -> Optional[Path]:
        return self._log_file

    def toggle(self) -> bool:
        self.enabled = not self.enabled
        if self.enabled:
            self._ensure_log_file()
        return self.enabled

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if enabled:
            self._ensure_log_file()

    def record(
        self,
        key: str,
        command: str,
        targets: Dict[str, float],
        mode: str,
        safety_state: str,
    ) -> None:
        if not self.enabled:
            return
        log_file = self._ensure_log_file()
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "key": key,
            "command": command,
            "targets": targets,
            "mode": mode,
            "safety_state": safety_state,
        }
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, sort_keys=True) + "\n")

    def _ensure_log_file(self) -> Path:
        if self._log_file is None:
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            self._log_file = Path("logs") / f"session-{timestamp}.jsonl"
        self._log_file.parent.mkdir(parents=True, exist_ok=True)
        return self._log_file
