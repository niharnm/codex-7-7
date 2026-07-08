from __future__ import annotations

import dataclasses
import importlib
import inspect
import logging
import time
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from .robot_interface import RobotArmInterface, RobotCommunicationError, RobotInterfaceError
from .types import TeleopConfig


LOGGER = logging.getLogger(__name__)


class LeRobotSO101Adapter(RobotArmInterface):
    """Adapter for LeRobot's SO-101 follower robot.

    The current upstream API exposes:
    - lerobot.robots.so101_follower.SO101FollowerConfig
    - lerobot.robots.so101_follower.SO101Follower
    - robot.connect(), robot.get_observation(), robot.send_action()

    This adapter keeps those details isolated so dry-run and tests do not depend
    on LeRobot being installed.
    """

    def __init__(self, config: TeleopConfig, debug: bool = False) -> None:
        self._config = config
        self._debug = debug
        self._robot: Any = None
        self._connected = False
        self._observation_keys: Tuple[str, ...] = ()
        self._action_keys: Tuple[str, ...] = ()
        self._last_known_positions: Dict[str, float] = {}
        self._last_sent_targets: Dict[str, float] = {}
        self._bus_faulted = False

    def connect(self) -> None:
        robot_cls, config_cls = self._load_lerobot_classes()
        if not self._config.robot.port:
            raise RobotInterfaceError("Real mode requires --port or robot.port in the config file.")
        robot_config = self._build_lerobot_config(config_cls)
        self._robot = self._make_lerobot_robot(robot_config, robot_cls)
        try:
            connect_signature = inspect.signature(self._robot.connect)
            if "calibrate" in connect_signature.parameters:
                self._robot.connect(calibrate=self._config.robot.calibrate_on_connect)
            else:
                self._robot.connect()
        except Exception as exc:  # pragma: no cover - hardware dependent
            if isinstance(exc, RobotInterfaceError):
                raise
            self._disconnect_quietly()
            original = self._format_exception(exc)
            message = (
                "Failed to connect to SO-101 through LeRobot. "
                f"Original error: {original}."
            )
            if self._looks_like_calibration_error(exc):
                message += (
                    " Calibration may be missing or invalid. Run: "
                    f"lerobot-calibrate --robot.type=so101_follower --robot.port={self._config.robot.port} "
                    f"--robot.id={self._config.robot.id}"
                )
            else:
                message += " Check the port, USB cable, power, and whether another process has the serial bus open."
            LOGGER.debug("LeRobot connect failed with %s", original, exc_info=True)
            raise RobotInterfaceError(message) from exc
        self._connected = True
        self._bus_faulted = False
        self._refresh_action_keys()

    def disconnect(self) -> None:
        if self._robot is None or not self._connected:
            self._connected = False
            return
        try:
            self._robot.disconnect()
        except Exception as exc:  # pragma: no cover - hardware dependent
            LOGGER.warning("LeRobot disconnect failed; USB bus may already be down: %s", exc, exc_info=True)
        finally:
            self._connected = False

    def get_joint_positions(self) -> Dict[str, float]:
        self._require_connected()
        observation = self._with_retries(
            operation="read joint positions",
            attempts=self._config.robot.read_retries,
            func=self._robot.get_observation,
        )
        if not isinstance(observation, Mapping):
            raise RobotInterfaceError("LeRobot observation was not a mapping; update lerobot_adapter.py.")
        self._observation_keys = tuple(str(key) for key in observation.keys())
        if self._debug:
            LOGGER.debug("LeRobot observation keys: %s", sorted(self._observation_keys))
        positions: Dict[str, float] = {}
        for joint in self._config.joints:
            key = self._find_key_for_joint(joint, observation.keys())
            if key is not None:
                positions[joint] = float(observation[key])
        if not positions:
            raise RobotInterfaceError(
                "LeRobot observation did not contain any configured SO-101 joints. "
                f"Available keys: {sorted(self._observation_keys)}. Update joint mapping in lerobot_adapter.py."
            )
        self._last_known_positions = dict(positions)
        return positions

    def send_joint_positions(self, targets: Dict[str, float]) -> None:
        self._require_connected()
        action = self._build_action(targets)
        if self._debug:
            LOGGER.debug("LeRobot action: %s", action)
        sent = self._with_retries(
            operation="send joint target",
            attempts=self._config.robot.send_retries,
            func=lambda: self._robot.send_action(action),
        )
        if isinstance(sent, Mapping):
            self._last_sent_targets = self._logical_positions_from_mapping(sent) or dict(targets)
        else:
            self._last_sent_targets = dict(targets)
        self._last_known_positions.update(self._last_sent_targets)

    def stop(self) -> None:
        if self._robot is None or not self._connected:
            return
        if self._bus_faulted:
            LOGGER.warning("Skipping hardware hold during stop because the bus is already faulted")
            return
        current: Dict[str, float] = {}
        try:
            current = self.get_joint_positions()
        except RobotInterfaceError as exc:
            current = dict(self._last_known_positions or self._last_sent_targets)
            LOGGER.warning("Stop read failed; falling back to last known target: %s", exc, exc_info=True)
        if not current:
            LOGGER.warning("No known SO-101 target available for stop/hold")
            return
        try:
            self.send_joint_positions(current)
        except RobotInterfaceError as exc:
            LOGGER.warning("Failed to hold current LeRobot position during stop: %s", exc, exc_info=True)

    def is_connected(self) -> bool:
        if self._robot is None:
            return False
        robot_connected = getattr(self._robot, "is_connected", self._connected)
        if callable(robot_connected):
            robot_connected = robot_connected()
        return bool(robot_connected)

    def diagnostics(self) -> Dict[str, Any]:
        robot = self._robot
        return {
            "adapter": self.__class__.__name__,
            "connected": self.is_connected(),
            "robot_class": robot.__class__.__name__ if robot is not None else None,
            "robot_type": getattr(robot, "robot_type", None),
            "robot_id": getattr(robot, "id", self._config.robot.id),
            "port": self._config.robot.port,
            "calibration_file": str(getattr(robot, "calibration_fpath", "")) if robot is not None else "",
            "calibration_status": "accepted_by_connect",
            "observation_keys": sorted(self._observation_keys),
            "action_keys": sorted(self._action_keys),
            "last_known_positions": dict(self._last_known_positions),
            "bus_faulted": self._bus_faulted,
        }

    def recover(self) -> Dict[str, float]:
        LOGGER.warning("Attempting SO-101 communication recovery by reconnecting; no home command will be sent")
        self._disconnect_quietly()
        self._robot = None
        self._connected = False
        self._bus_faulted = False
        self.connect()
        return self.get_joint_positions()

    def _load_lerobot_classes(self) -> Tuple[Any, Any]:
        try:
            module = importlib.import_module("lerobot.robots.so_follower")
            robot_cls = getattr(module, "SO101Follower")
            config_cls = getattr(module, "SO101FollowerConfig")
            return robot_cls, config_cls
        except Exception as current_exc:
            LOGGER.debug("Current LeRobot SO follower import failed: %s", current_exc)
        try:
            module = importlib.import_module("lerobot.robots.so101_follower")
            robot_cls = getattr(module, "SO101Follower")
            config_cls = getattr(module, "SO101FollowerConfig")
            return robot_cls, config_cls
        except Exception as first_exc:
            try:
                robot_module = importlib.import_module("lerobot.robots.so101_follower.so101_follower")
                config_module = importlib.import_module("lerobot.robots.so101_follower.config_so101_follower")
                return getattr(robot_module, "SO101Follower"), getattr(config_module, "SO101FollowerConfig")
            except Exception as second_exc:
                raise RobotInterfaceError(
                    "LeRobot SO-101 API not found or changed. Dry-run works. To enable hardware, "
                    "install LeRobot with Feetech support and update src/so101_keyboard_teleop/"
                    "lerobot_adapter.py if your installed API differs."
                ) from second_exc or first_exc

    def _build_lerobot_config(self, config_cls: Any) -> Any:
        requested = {
            "id": self._config.robot.id,
            "port": self._config.robot.port,
            "max_relative_target": self._config.robot.max_relative_target,
            "use_degrees": self._config.robot.use_degrees,
            "calibration_dir": None,
        }
        accepted = self._accepted_init_fields(config_cls)
        kwargs = {key: value for key, value in requested.items() if key in accepted}
        ignored = sorted(set(requested) - set(kwargs))
        if ignored and self._debug:
            LOGGER.debug("LeRobot config does not accept fields: %s", ignored)
        try:
            return config_cls(**kwargs)
        except TypeError as exc:
            raise RobotInterfaceError(
                "Could not construct LeRobot SO101FollowerConfig. "
                "Update src/so101_keyboard_teleop/lerobot_adapter.py for your installed LeRobot version."
            ) from exc

    def _make_lerobot_robot(self, robot_config: Any, robot_cls: Any) -> Any:
        try:
            module = importlib.import_module("lerobot.robots.utils")
            make_robot_from_config = getattr(module, "make_robot_from_config")
            return make_robot_from_config(robot_config)
        except Exception as exc:
            LOGGER.debug("LeRobot factory path failed; falling back to direct SO101Follower: %s", exc, exc_info=True)
            return robot_cls(robot_config)

    def _accepted_init_fields(self, config_cls: Any) -> Iterable[str]:
        if dataclasses.is_dataclass(config_cls):
            return [field.name for field in dataclasses.fields(config_cls) if field.init]
        signature = inspect.signature(config_cls)
        return signature.parameters.keys()

    def _refresh_action_keys(self) -> None:
        features = getattr(self._robot, "action_features", None)
        if isinstance(features, Mapping):
            self._action_keys = tuple(str(key) for key in features.keys())
            if self._debug:
                LOGGER.debug("LeRobot action keys: %s", sorted(self._action_keys))
        elif features is not None:
            try:
                self._action_keys = tuple(str(key) for key in features)
            except TypeError:
                self._action_keys = ()

    def _disconnect_quietly(self) -> None:
        if self._robot is None:
            return
        try:
            if self.is_connected():
                self._robot.disconnect()
        except Exception:
            LOGGER.debug("Ignoring disconnect failure during LeRobot cleanup", exc_info=True)
        finally:
            self._connected = False

    def _build_action(self, targets: Mapping[str, float]) -> Dict[str, float]:
        action: Dict[str, float] = {}
        available = set(self._action_keys)
        for joint, value in targets.items():
            key = self._preferred_action_key(joint, available)
            action[key] = float(value)
        return action

    def _logical_positions_from_mapping(self, payload: Mapping[Any, Any]) -> Dict[str, float]:
        positions: Dict[str, float] = {}
        for joint in self._config.joints:
            key = self._find_key_for_joint(joint, payload.keys())
            if key is not None:
                positions[joint] = float(payload[key])
        return positions

    def _preferred_action_key(self, joint: str, available: set[str]) -> str:
        dotted = f"{joint}.pos"
        if dotted in available:
            return dotted
        if joint in available:
            return joint
        if not available:
            return dotted
        match = self._find_key_for_joint(joint, available)
        if match is not None:
            return str(match)
        raise RobotInterfaceError(
            f"Could not map joint {joint!r} to LeRobot action keys {sorted(available)}. "
            "Update src/so101_keyboard_teleop/lerobot_adapter.py."
        )

    def _find_key_for_joint(self, joint: str, keys: Iterable[Any]) -> Optional[Any]:
        keys_list = list(keys)
        dotted = f"{joint}.pos"
        for key in keys_list:
            if str(key) == dotted:
                return key
        for key in keys_list:
            if str(key) == joint:
                return key
        for key in keys_list:
            text = str(key)
            if joint in text and text.endswith(".pos"):
                return key
        return None

    def _require_connected(self) -> None:
        if self._robot is None or not self._connected:
            raise RobotInterfaceError("LeRobot SO-101 adapter is not connected")

    def _with_retries(self, operation: str, attempts: int, func: Any) -> Any:
        attempts = max(1, int(attempts))
        last_exc: Optional[Exception] = None
        for attempt in range(1, attempts + 1):
            try:
                result = func()
                if attempt > 1:
                    LOGGER.info("LeRobot %s succeeded on retry %d/%d", operation, attempt, attempts)
                self._bus_faulted = False
                return result
            except Exception as exc:  # pragma: no cover - hardware dependent
                last_exc = exc
                LOGGER.warning(
                    "LeRobot %s failed on attempt %d/%d: %s",
                    operation,
                    attempt,
                    attempts,
                    self._format_exception(exc),
                    exc_info=True,
                )
                if attempt < attempts:
                    time.sleep(max(0.0, self._config.robot.retry_delay_sec))
        self._bus_faulted = True
        original = self._format_exception(last_exc) if last_exc is not None else "unknown error"
        raise RobotCommunicationError(
            f"LeRobot {operation} failed after {attempts} attempt(s). Original error: {original}. "
            "This is a read/write bus failure, not a calibration validation failure."
        ) from last_exc

    def _format_exception(self, exc: BaseException) -> str:
        return f"{exc.__class__.__name__}: {exc}"

    def _looks_like_calibration_error(self, exc: BaseException) -> bool:
        text = self._format_exception(exc).lower()
        return "calibration" in text or "calibrat" in text
