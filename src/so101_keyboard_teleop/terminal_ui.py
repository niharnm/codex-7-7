from __future__ import annotations

import os
import select
import sys
import time
from contextlib import AbstractContextManager
from typing import Optional

from .keymap import KeyMap, default_help_lines, joint_number_table
from .types import ControllerState, TeleopConfig


class TerminalInput(AbstractContextManager["TerminalInput"]):
    def __init__(self) -> None:
        self._old_settings = None
        self._is_windows = os.name == "nt"

    def __enter__(self) -> "TerminalInput":
        if self._is_windows:
            return self
        if not sys.stdin.isatty():
            raise RuntimeError(
                "Interactive keyboard control needs a TTY. Run this in a real terminal, "
                "or use --status-once for a non-interactive smoke test."
            )
        import termios
        import tty

        self._old_settings = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())
        return self

    def __exit__(self, exc_type, exc, traceback) -> Optional[bool]:
        if not self._is_windows and self._old_settings is not None:
            import termios

            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old_settings)
        return None

    def read_key(self, timeout: float) -> Optional[str]:
        if self._is_windows:
            return self._read_windows_key(timeout)
        readable, _, _ = select.select([sys.stdin], [], [], timeout)
        if not readable:
            return None
        first = sys.stdin.read(1)
        if first == "\x1b":
            time.sleep(0.001)
            sequence = first
            while True:
                more, _, _ = select.select([sys.stdin], [], [], 0)
                if not more:
                    break
                sequence += sys.stdin.read(1)
                if len(sequence) >= 3:
                    break
            return sequence
        return first

    def _read_windows_key(self, timeout: float) -> Optional[str]:
        import msvcrt  # type: ignore

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if msvcrt.kbhit():
                char = msvcrt.getwch()
                if char in ("\x00", "\xe0"):
                    return char + msvcrt.getwch()
                return char
            time.sleep(0.005)
        return None


class TerminalUI:
    def __init__(self, config: TeleopConfig, keymap: KeyMap) -> None:
        self._config = config
        self._keymap = keymap
        self._last_render = 0.0

    def render(self, state: ControllerState, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_render < 0.08:
            return
        self._last_render = now
        print("\033[2J\033[H", end="")
        print("SO-101 Keyboard Teleop")
        print("======================")
        print(
            f"Mode: {state.mode} | Connected: {state.connected} | "
            f"Robot ID: {state.robot_id} | Port: {state.port or 'not set'}"
        )
        print(
            f"Safety: {state.safety_status} | Step: {state.step_degrees:.2f} | "
            f"Speed cap: {state.speed_degs_per_sec:.1f}/s | Selected: {state.selected_joint}"
        )
        print(f"Logging: {'on' if state.logging_enabled else 'off'}")
        print(f"Last key: {state.last_key or '-'} | Last command: {state.last_command or '-'}")
        if state.last_error:
            print(f"ERROR: {state.last_error}")
        if state.communication_fault:
            print("COMMUNICATION FAULT: release keys, press K to retry connection or Esc to quit.")
        for warning in state.warnings[-3:]:
            print(f"WARNING: {warning}")
        print()
        print("Joint                 Position      Target      Limits")
        print("------------------------------------------------------")
        for index, (name, joint) in enumerate(self._config.joints.items(), start=1):
            selected = ">" if state.selected_joint == name else " "
            position = state.positions.get(name, float("nan"))
            target = state.targets.get(name, float("nan"))
            print(
                f"{selected}{index}. {name:<16} {position:>8.2f}   {target:>8.2f}   "
                f"[{joint.min:>6.1f}, {joint.max:>6.1f}]"
            )
        print()
        print("Keys: W/S lift, A/D pan, Q/E elbow, R/F wrist flex, Z/X wrist roll, C/V gripper")
        print("      1-6 select joint, U/J nudge, H home, Space hold, Esc emergency quit")
        print("      +/- step, [/] speed, T fine/coarse, L logging, K recover, ? help")
        if state.help_visible:
            print()
            print("Help")
            print("----")
            for line in default_help_lines(self._config, self._keymap.movement_rows()):
                print(line)
            print("Joint numbers: " + ", ".join(joint_number_table()))
        sys.stdout.flush()
