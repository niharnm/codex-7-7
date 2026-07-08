from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict


class RobotInterfaceError(RuntimeError):
    """Raised when a robot adapter cannot safely complete an operation."""


class RobotCommunicationError(RobotInterfaceError):
    """Raised when the robot bus temporarily or permanently stops responding."""


class RobotArmInterface(ABC):
    @abstractmethod
    def connect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def disconnect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_joint_positions(self) -> Dict[str, float]:
        raise NotImplementedError

    @abstractmethod
    def send_joint_positions(self, targets: Dict[str, float]) -> None:
        raise NotImplementedError

    @abstractmethod
    def stop(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def is_connected(self) -> bool:
        raise NotImplementedError
