from __future__ import annotations

import time
from typing import Dict, Mapping

from .robot_interface import RobotArmInterface, RobotInterfaceError
from .safety import clamp_positions, rate_limit_positions
from .types import JointConfig


class DryRunSO101Adapter(RobotArmInterface):
    def __init__(
        self,
        joints: Mapping[str, JointConfig],
        home_positions: Mapping[str, float],
        speed_units_per_sec: float = 50.0,
    ) -> None:
        self._joints = dict(joints)
        self._positions = clamp_positions(home_positions, self._joints)
        self._goal = dict(self._positions)
        self._speed = float(speed_units_per_sec)
        self._connected = False
        self._last_update = time.monotonic()

    def connect(self) -> None:
        self._connected = True
        self._last_update = time.monotonic()

    def disconnect(self) -> None:
        self._connected = False

    def get_joint_positions(self) -> Dict[str, float]:
        self._require_connected()
        self._advance()
        return dict(self._positions)

    def send_joint_positions(self, targets: Dict[str, float]) -> None:
        self._require_connected()
        self._advance()
        merged = dict(self._goal)
        merged.update(targets)
        self._goal = clamp_positions(merged, self._joints)

    def stop(self) -> None:
        if not self._connected:
            return
        self._advance()
        self._goal = dict(self._positions)

    def is_connected(self) -> bool:
        return self._connected

    def _advance(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_update
        self._positions = rate_limit_positions(
            previous=self._positions,
            desired=self._goal,
            speed_units_per_sec=self._speed,
            elapsed_sec=elapsed,
            joints=self._joints,
        )
        self._last_update = now

    def _require_connected(self) -> None:
        if not self._connected:
            raise RobotInterfaceError("Dry-run adapter is not connected")
