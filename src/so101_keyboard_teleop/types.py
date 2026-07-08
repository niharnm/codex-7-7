from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


JOINT_NAMES = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)


@dataclass(frozen=True)
class JointConfig:
    name: str
    min: float
    max: float
    home: float
    invert: bool = False


@dataclass(frozen=True)
class KeyBinding:
    key: str
    joint: str
    direction: int


@dataclass(frozen=True)
class RobotConfig:
    type: str = "so101_follower"
    id: str = "hackathon_so101"
    port: Optional[str] = None
    baudrate: int = 1_000_000
    calibrate_on_connect: bool = False
    use_degrees: bool = True
    max_relative_target: Optional[float] = 8.0
    read_retries: int = 3
    send_retries: int = 3
    retry_delay_sec: float = 0.05


@dataclass(frozen=True)
class ControlConfig:
    hz: int = 30
    default_step_degrees: float = 3.0
    fine_step_degrees: float = 1.0
    coarse_step_degrees: float = 6.0
    default_gripper_step: float = 2.0
    speed_degs_per_sec: float = 75.0
    require_real_mode_confirmation: bool = True
    joint_deadband: float = 0.05
    gripper_deadband: float = 0.1
    gripper_endpoint_margin: float = 2.0
    gripper_min_send_interval_sec: float = 0.08


@dataclass(frozen=True)
class TeleopConfig:
    robot: RobotConfig
    control: ControlConfig
    joints: Dict[str, JointConfig]
    keybindings: Dict[str, KeyBinding]

    @property
    def joint_names(self) -> List[str]:
        return list(self.joints.keys())

    def home_positions(self) -> Dict[str, float]:
        return {name: joint.home for name, joint in self.joints.items()}


@dataclass
class ControllerState:
    mode: str
    port: Optional[str]
    robot_id: str
    connected: bool = False
    running: bool = True
    emergency_stop: bool = False
    communication_fault: bool = False
    hold: bool = False
    logging_enabled: bool = False
    help_visible: bool = False
    selected_joint_index: int = 0
    step_degrees: float = 2.0
    speed_degs_per_sec: float = 50.0
    targets: Dict[str, float] = field(default_factory=dict)
    positions: Dict[str, float] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    last_key: str = ""
    last_command: str = ""
    last_error: str = ""
    pending_home_confirmation: bool = False

    @property
    def selected_joint(self) -> str:
        names = list(self.targets.keys())
        if not names:
            return ""
        index = max(0, min(self.selected_joint_index, len(names) - 1))
        return names[index]

    @property
    def safety_status(self) -> str:
        if self.communication_fault:
            return "COMM FAULT"
        if self.emergency_stop:
            return "EMERGENCY STOP"
        if self.last_error:
            return "ERROR"
        if self.hold:
            return "HOLD"
        return "ARMED"
