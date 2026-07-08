from __future__ import annotations

from typing import Dict, Mapping

from .types import JointConfig


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def apply_inversion(direction: int, joint: JointConfig) -> int:
    if direction not in (-1, 1):
        raise ValueError("direction must be -1 or 1")
    return -direction if joint.invert else direction


def clamp_positions(
    targets: Mapping[str, float],
    joints: Mapping[str, JointConfig],
    gripper_endpoint_margin: float = 0.0,
) -> Dict[str, float]:
    clamped: Dict[str, float] = {}
    for name, value in targets.items():
        joint = joints[name]
        lower = joint.min
        upper = joint.max
        if name == "gripper" and gripper_endpoint_margin > 0:
            lower = min(joint.max, joint.min + gripper_endpoint_margin)
            upper = max(joint.min, joint.max - gripper_endpoint_margin)
        clamped[name] = clamp(float(value), lower, upper)
    return clamped


def rate_limit_positions(
    previous: Mapping[str, float],
    desired: Mapping[str, float],
    speed_units_per_sec: float,
    elapsed_sec: float,
    joints: Mapping[str, JointConfig],
) -> Dict[str, float]:
    if speed_units_per_sec <= 0:
        raise ValueError("speed_units_per_sec must be positive")
    max_delta = speed_units_per_sec * max(0.0, elapsed_sec)
    limited: Dict[str, float] = {}
    for name, desired_value in desired.items():
        start = float(previous.get(name, desired_value))
        delta = float(desired_value) - start
        if abs(delta) > max_delta:
            desired_value = start + max_delta * (1 if delta > 0 else -1)
        joint = joints[name]
        limited[name] = clamp(float(desired_value), joint.min, joint.max)
    return limited


def positions_close(
    a: Mapping[str, float],
    b: Mapping[str, float],
    tolerance: float = 0.01,
    gripper_tolerance: float | None = None,
) -> bool:
    for key, a_value in a.items():
        if key not in b:
            return False
        allowed = gripper_tolerance if key == "gripper" and gripper_tolerance is not None else tolerance
        if abs(float(a_value) - float(b[key])) > allowed:
            return False
    return True
