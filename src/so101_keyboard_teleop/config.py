from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .types import (
    ControlConfig,
    JOINT_NAMES,
    JointConfig,
    KeyBinding,
    RobotConfig,
    TeleopConfig,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "configs" / "so101.default.yaml"
MAX_CONTROL_HZ = 50
MAX_SPEED_UNITS_PER_SEC = 120.0

DEFAULT_CONFIG: Dict[str, Any] = {
    "robot": {
        "type": "so101_follower",
        "id": "hackathon_so101",
        "port": None,
        "baudrate": 1_000_000,
        "calibrate_on_connect": False,
        "use_degrees": True,
        "max_relative_target": 8.0,
        "read_retries": 3,
        "send_retries": 3,
        "retry_delay_sec": 0.05,
    },
    "control": {
        "hz": 30,
        "default_step_degrees": 3.0,
        "fine_step_degrees": 1.0,
        "coarse_step_degrees": 6.0,
        "default_gripper_step": 2.0,
        "speed_degs_per_sec": 75.0,
        "require_real_mode_confirmation": True,
        "joint_deadband": 0.05,
        "gripper_deadband": 0.1,
        "gripper_endpoint_margin": 2.0,
        "gripper_min_send_interval_sec": 0.08,
    },
    "joints": {
        "shoulder_pan": {"min": -100, "max": 100, "home": 0, "invert": False},
        "shoulder_lift": {"min": -90, "max": 90, "home": 0, "invert": False},
        "elbow_flex": {"min": -120, "max": 120, "home": 0, "invert": False},
        "wrist_flex": {"min": -100, "max": 100, "home": 0, "invert": False},
        "wrist_roll": {"min": -180, "max": 180, "home": 0, "invert": False},
        "gripper": {"min": 0, "max": 100, "home": 50, "invert": False},
    },
    "keybindings": {
        "w": {"joint": "shoulder_lift", "direction": 1},
        "s": {"joint": "shoulder_lift", "direction": -1},
        "a": {"joint": "shoulder_pan", "direction": -1},
        "d": {"joint": "shoulder_pan", "direction": 1},
        "q": {"joint": "elbow_flex", "direction": 1},
        "e": {"joint": "elbow_flex", "direction": -1},
        "r": {"joint": "wrist_flex", "direction": 1},
        "f": {"joint": "wrist_flex", "direction": -1},
        "z": {"joint": "wrist_roll", "direction": -1},
        "x": {"joint": "wrist_roll", "direction": 1},
        "c": {"joint": "gripper", "direction": -1},
        "v": {"joint": "gripper", "direction": 1},
        "o": {"joint": "gripper", "direction": -1},
        "p": {"joint": "gripper", "direction": 1},
    },
}


def load_config(path: Optional[str] = None) -> TeleopConfig:
    data = copy.deepcopy(DEFAULT_CONFIG)
    if path:
        override = _load_mapping(Path(path))
        _deep_update(data, override)
    return config_from_mapping(data)


def config_from_mapping(data: Mapping[str, Any]) -> TeleopConfig:
    robot_map = dict(data.get("robot", {}))
    control_map = dict(data.get("control", {}))
    joints_map = dict(data.get("joints", {}))
    keybindings_map = dict(data.get("keybindings", {}))

    robot = RobotConfig(
        type=str(robot_map.get("type", "so101_follower")),
        id=str(robot_map.get("id", "hackathon_so101")),
        port=_none_or_str(robot_map.get("port")),
        baudrate=int(robot_map.get("baudrate", 1_000_000)),
        calibrate_on_connect=bool(robot_map.get("calibrate_on_connect", False)),
        use_degrees=bool(robot_map.get("use_degrees", True)),
        max_relative_target=_none_or_float(robot_map.get("max_relative_target", 8.0)),
        read_retries=int(robot_map.get("read_retries", 3)),
        send_retries=int(robot_map.get("send_retries", 3)),
        retry_delay_sec=float(robot_map.get("retry_delay_sec", 0.05)),
    )
    if robot.read_retries <= 0 or robot.send_retries <= 0:
        raise ValueError("robot.read_retries and robot.send_retries must be positive")
    if robot.retry_delay_sec < 0:
        raise ValueError("robot.retry_delay_sec must be non-negative")

    hz = int(control_map.get("hz", 30))
    speed = float(control_map.get("speed_degs_per_sec", 50.0))
    _validate_control_limits(hz, speed)
    control = ControlConfig(
        hz=hz,
        default_step_degrees=float(control_map.get("default_step_degrees", 2.0)),
        fine_step_degrees=float(control_map.get("fine_step_degrees", 0.5)),
        coarse_step_degrees=float(control_map.get("coarse_step_degrees", 5.0)),
        default_gripper_step=float(control_map.get("default_gripper_step", 2.0)),
        speed_degs_per_sec=speed,
        require_real_mode_confirmation=bool(control_map.get("require_real_mode_confirmation", True)),
        joint_deadband=float(control_map.get("joint_deadband", 0.05)),
        gripper_deadband=float(control_map.get("gripper_deadband", 0.1)),
        gripper_endpoint_margin=float(control_map.get("gripper_endpoint_margin", 2.0)),
        gripper_min_send_interval_sec=float(control_map.get("gripper_min_send_interval_sec", 0.08)),
    )
    if control.default_step_degrees <= 0 or control.fine_step_degrees <= 0 or control.coarse_step_degrees <= 0:
        raise ValueError("control step sizes must be positive")
    if control.joint_deadband < 0 or control.gripper_deadband < 0:
        raise ValueError("control deadbands must be non-negative")
    if control.gripper_endpoint_margin < 0:
        raise ValueError("control.gripper_endpoint_margin must be non-negative")
    if control.gripper_min_send_interval_sec < 0:
        raise ValueError("control.gripper_min_send_interval_sec must be non-negative")

    joints: Dict[str, JointConfig] = {}
    for name in JOINT_NAMES:
        if name not in joints_map:
            raise ValueError(f"Missing joint config for {name!r}")
        raw = dict(joints_map[name])
        joint = JointConfig(
            name=name,
            min=float(raw["min"]),
            max=float(raw["max"]),
            home=float(raw["home"]),
            invert=bool(raw.get("invert", False)),
        )
        if joint.min >= joint.max:
            raise ValueError(f"Joint {name!r} must have min < max")
        if not joint.min <= joint.home <= joint.max:
            raise ValueError(f"Joint {name!r} home must be inside min/max limits")
        joints[name] = joint

    keybindings: Dict[str, KeyBinding] = {}
    for key, raw_binding in keybindings_map.items():
        raw = dict(raw_binding)
        joint_name = str(raw["joint"])
        if joint_name not in joints:
            raise ValueError(f"Key {key!r} references unknown joint {joint_name!r}")
        direction = int(raw["direction"])
        if direction not in (-1, 1):
            raise ValueError(f"Key {key!r} direction must be -1 or 1")
        keybindings[str(key).lower()] = KeyBinding(key=str(key).lower(), joint=joint_name, direction=direction)

    return TeleopConfig(robot=robot, control=control, joints=joints, keybindings=keybindings)


def apply_cli_overrides(
    config: TeleopConfig,
    port: Optional[str] = None,
    robot_id: Optional[str] = None,
    hz: Optional[int] = None,
    step: Optional[float] = None,
    speed: Optional[float] = None,
) -> TeleopConfig:
    resolved_hz = hz if hz is not None else config.control.hz
    resolved_speed = speed if speed is not None else config.control.speed_degs_per_sec
    _validate_control_limits(resolved_hz, resolved_speed)
    robot = RobotConfig(
        type=config.robot.type,
        id=robot_id if robot_id is not None else config.robot.id,
        port=port if port is not None else config.robot.port,
        baudrate=config.robot.baudrate,
        calibrate_on_connect=config.robot.calibrate_on_connect,
        use_degrees=config.robot.use_degrees,
        max_relative_target=config.robot.max_relative_target,
        read_retries=config.robot.read_retries,
        send_retries=config.robot.send_retries,
        retry_delay_sec=config.robot.retry_delay_sec,
    )
    control = ControlConfig(
        hz=resolved_hz,
        default_step_degrees=step if step is not None else config.control.default_step_degrees,
        fine_step_degrees=config.control.fine_step_degrees,
        coarse_step_degrees=config.control.coarse_step_degrees,
        default_gripper_step=config.control.default_gripper_step,
        speed_degs_per_sec=resolved_speed,
        require_real_mode_confirmation=config.control.require_real_mode_confirmation,
        joint_deadband=config.control.joint_deadband,
        gripper_deadband=config.control.gripper_deadband,
        gripper_endpoint_margin=config.control.gripper_endpoint_margin,
        gripper_min_send_interval_sec=config.control.gripper_min_send_interval_sec,
    )
    return TeleopConfig(robot=robot, control=control, joints=config.joints, keybindings=config.keybindings)


def _load_mapping(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
    except ModuleNotFoundError:
        loaded = _parse_simple_yaml(text)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Config root must be a mapping: {path}")
    return loaded


def _validate_control_limits(hz: int, speed: float) -> None:
    if hz <= 0:
        raise ValueError("control.hz must be positive")
    if hz > MAX_CONTROL_HZ:
        raise ValueError(f"control.hz must be <= {MAX_CONTROL_HZ} for live hardware safety")
    if speed <= 0:
        raise ValueError("control.speed_degs_per_sec must be positive")
    if speed > MAX_SPEED_UNITS_PER_SEC:
        raise ValueError(
            f"control.speed_degs_per_sec must be <= {MAX_SPEED_UNITS_PER_SEC:.1f} for live hardware safety"
        )


def _parse_simple_yaml(text: str) -> Dict[str, Any]:
    root: Dict[str, Any] = {}
    stack = [(-1, root)]
    for line_number, original in enumerate(text.splitlines(), start=1):
        without_comment = original.split("#", 1)[0].rstrip()
        if not without_comment.strip():
            continue
        indent = len(without_comment) - len(without_comment.lstrip(" "))
        stripped = without_comment.strip()
        if ":" not in stripped:
            raise ValueError(f"Unsupported YAML syntax on line {line_number}: {original}")
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        while indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value == "":
            child: Dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _parse_scalar(value)
    return root


def _parse_scalar(value: str) -> Any:
    lowered = value.lower()
    if lowered in ("null", "none", "~"):
        return None
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        return value[1:-1]
    try:
        if any(ch in value for ch in (".", "e", "E")):
            return float(value)
        return int(value)
    except ValueError:
        return value


def _deep_update(base: Dict[str, Any], override: Mapping[str, Any]) -> None:
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)  # type: ignore[index]
        else:
            base[key] = value


def _none_or_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if text else None


def _none_or_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    return float(value)
