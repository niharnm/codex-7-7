from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

from .types import JOINT_NAMES, KeyBinding, TeleopConfig


@dataclass(frozen=True)
class KeyCommand:
    kind: str
    key: str
    joint: Optional[str] = None
    direction: int = 0
    joint_index: Optional[int] = None


class KeyMap:
    def __init__(self, joint_bindings: Dict[str, KeyBinding]) -> None:
        self._joint_bindings = joint_bindings

    @classmethod
    def from_config(cls, config: TeleopConfig) -> "KeyMap":
        return cls(dict(config.keybindings))

    def resolve(self, key: str) -> KeyCommand:
        normalized = normalize_key(key)
        if normalized in self._joint_bindings:
            binding = self._joint_bindings[normalized]
            return KeyCommand(kind="move", key=normalized, joint=binding.joint, direction=binding.direction)
        if normalized == "esc" or normalized == "ctrl_c":
            return KeyCommand(kind="emergency_stop", key=normalized)
        if normalized == "space":
            return KeyCommand(kind="soft_stop", key=normalized)
        if normalized == "h":
            return KeyCommand(kind="home", key=normalized)
        if normalized in ("+", "="):
            return KeyCommand(kind="step_up", key=normalized)
        if normalized in ("-", "_"):
            return KeyCommand(kind="step_down", key=normalized)
        if normalized == "[":
            return KeyCommand(kind="speed_down", key=normalized)
        if normalized == "]":
            return KeyCommand(kind="speed_up", key=normalized)
        if normalized in ("1", "2", "3", "4", "5", "6"):
            return KeyCommand(kind="select_joint", key=normalized, joint_index=int(normalized) - 1)
        if normalized in ("up", "u"):
            return KeyCommand(kind="nudge_selected", key=normalized, direction=1)
        if normalized in ("down", "j"):
            return KeyCommand(kind="nudge_selected", key=normalized, direction=-1)
        if normalized == "t":
            return KeyCommand(kind="toggle_step_mode", key=normalized)
        if normalized == "l":
            return KeyCommand(kind="toggle_logging", key=normalized)
        if normalized == "k":
            return KeyCommand(kind="recover", key=normalized)
        if normalized == "?":
            return KeyCommand(kind="toggle_help", key=normalized)
        return KeyCommand(kind="noop", key=normalized)

    def movement_rows(self) -> List[str]:
        rows = []
        for key in sorted(self._joint_bindings):
            binding = self._joint_bindings[key]
            sign = "+" if binding.direction > 0 else "-"
            rows.append(f"{key}: {binding.joint} {sign}")
        return rows


def normalize_key(key: str) -> str:
    if key == " ":
        return "space"
    if key == "\x03":
        return "ctrl_c"
    if key == "\x1b":
        return "esc"
    if key in ("\x1b[A", "\xe0H", "\x00H"):
        return "up"
    if key in ("\x1b[B", "\xe0P", "\x00P"):
        return "down"
    if key in ("\x1b[C", "\xe0M", "\x00M"):
        return "right"
    if key in ("\x1b[D", "\xe0K", "\x00K"):
        return "left"
    if len(key) == 1:
        return key.lower()
    return key.lower()


def default_help_lines(config: TeleopConfig, movement_rows: Optional[Iterable[str]] = None) -> List[str]:
    rows = list(movement_rows or [])
    if not rows:
        rows = KeyMap.from_config(config).movement_rows()
    return [
        "Motion: W/S shoulder_lift, A/D shoulder_pan, Q/E elbow, R/F wrist_flex, Z/X wrist_roll",
        "Gripper: C/V or O/P close/open",
        "Selected joint: 1-6 selects, U/J nudges selected joint (arrow up/down also works)",
        "Safety: Space hold, Esc emergency stop and quit, Ctrl+C emergency stop",
        "T toggles fine/coarse, +/- changes step, [/] changes speed, L logging, K recover, H home, ? help",
        "Configured movement bindings: " + ", ".join(rows),
    ]


def joint_number_table() -> List[str]:
    return [f"{idx}: {name}" for idx, name in enumerate(JOINT_NAMES, start=1)]
