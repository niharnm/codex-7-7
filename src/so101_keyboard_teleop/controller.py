from __future__ import annotations

import logging
import time
from typing import Dict, Optional

from .keymap import KeyCommand, KeyMap
from .recording import TeleopRecorder
from .robot_interface import RobotArmInterface, RobotCommunicationError, RobotInterfaceError
from .safety import apply_inversion, clamp_positions, positions_close, rate_limit_positions
from .types import ControllerState, TeleopConfig


LOGGER = logging.getLogger(__name__)


class TeleopController:
    def __init__(
        self,
        config: TeleopConfig,
        robot: RobotArmInterface,
        keymap: KeyMap,
        recorder: Optional[TeleopRecorder] = None,
        mode: str = "dry-run",
    ) -> None:
        self.config = config
        self.robot = robot
        self.keymap = keymap
        self.recorder = recorder or TeleopRecorder()
        self.state = ControllerState(
            mode=mode,
            port=config.robot.port,
            robot_id=config.robot.id,
            step_degrees=config.control.default_step_degrees,
            speed_degs_per_sec=config.control.speed_degs_per_sec,
            targets=config.home_positions(),
            positions=config.home_positions(),
        )
        self._sent_targets = dict(self.state.targets)
        self._active_goal: Optional[Dict[str, float]] = None
        self._last_send_time = 0.0
        self._last_gripper_send_time = 0.0
        self._last_tick_time = time.monotonic()

    def connect(self) -> None:
        self.robot.connect()
        self.state.connected = self.robot.is_connected()
        self.initialize_targets_from_robot()

    def initialize_targets_from_robot(self) -> None:
        try:
            observed = self.robot.get_joint_positions()
        except RobotInterfaceError as exc:
            self.state.warnings.append(
                "Current pose unavailable; initialized targets to configured home. "
                "Do not move real hardware until you understand its physical pose."
            )
            LOGGER.debug("Could not read initial joint positions: %s", exc)
            observed = {}
        targets = self.config.home_positions()
        targets.update({name: value for name, value in observed.items() if name in targets})
        targets = self._clamp_targets(targets)
        self.state.targets = dict(targets)
        self.state.positions = dict(targets)
        self.state.positions.update({name: value for name, value in observed.items() if name in targets})
        self._sent_targets = dict(targets)

    def handle_key(self, key: str) -> None:
        command = self.keymap.resolve(key)
        self.state.last_key = command.key
        if command.kind == "noop":
            self.state.last_command = "unmapped key"
            return

        if command.kind == "emergency_stop":
            self.emergency_stop("emergency stop")
            self.state.running = False
            self._record(command)
            return

        if command.kind != "home":
            self.state.pending_home_confirmation = False

        if self.state.emergency_stop:
            self.state.last_command = "ignored: emergency stop is active"
            self._record(command)
            return

        if self.state.communication_fault and command.kind != "recover":
            self.state.last_command = "ignored: robot communication fault; press Esc to quit or K to retry connect"
            self._record(command)
            return

        handlers = {
            "move": self._handle_move,
            "nudge_selected": self._handle_nudge_selected,
            "home": self._handle_home,
            "soft_stop": self._handle_soft_stop,
            "step_up": self._handle_step_up,
            "step_down": self._handle_step_down,
            "speed_up": self._handle_speed_up,
            "speed_down": self._handle_speed_down,
            "select_joint": self._handle_select_joint,
            "toggle_step_mode": self._handle_toggle_step_mode,
            "toggle_logging": self._handle_toggle_logging,
            "toggle_help": self._handle_toggle_help,
            "recover": self._handle_recover,
        }
        handler = handlers.get(command.kind)
        if handler is None:
            self.state.last_command = f"unhandled command: {command.kind}"
        else:
            handler(command)
        self._record(command)

    def tick(self) -> None:
        now = time.monotonic()
        elapsed = max(0.0, now - self._last_tick_time)
        self._last_tick_time = now
        if self.state.emergency_stop or self.state.communication_fault:
            return
        self._refresh_positions()
        if self._active_goal is not None:
            if positions_close(self.state.targets, self._active_goal, tolerance=0.02):
                self._active_goal = None
                self.state.last_command = "home reached"
            else:
                next_target = rate_limit_positions(
                    previous=self.state.targets,
                    desired=self._active_goal,
                    speed_units_per_sec=self.state.speed_degs_per_sec,
                    elapsed_sec=max(elapsed, 1.0 / self.config.control.hz),
                    joints=self.config.joints,
                )
                self.state.targets = next_target
                self._send_targets(now)
        else:
            self._send_targets(now)

    def shutdown(self) -> None:
        try:
            if not self.state.communication_fault:
                self.robot.stop()
        finally:
            self.robot.disconnect()
            self.state.connected = False

    def emergency_stop(self, reason: str) -> None:
        self.state.emergency_stop = True
        self.state.hold = True
        self.state.last_command = reason
        self._active_goal = None
        try:
            if not self.state.communication_fault:
                self.robot.stop()
        except Exception as exc:  # pragma: no cover - defensive cleanup
            self.state.last_error = f"stop failed: {exc}"

    def _handle_move(self, command: KeyCommand) -> None:
        if command.joint is None:
            return
        self._active_goal = None
        self.state.hold = False
        self._nudge_joint(command.joint, command.direction)

    def _handle_nudge_selected(self, command: KeyCommand) -> None:
        selected = self.state.selected_joint
        if not selected:
            return
        self._active_goal = None
        self.state.hold = False
        self._nudge_joint(selected, command.direction)

    def _handle_home(self, command: KeyCommand) -> None:
        home = self._clamp_targets(self.config.home_positions())
        if self.state.mode == "real":
            max_delta = max(abs(home[name] - self.state.targets[name]) for name in home)
            if max_delta > self.state.step_degrees and not self.state.pending_home_confirmation:
                self.state.pending_home_confirmation = True
                self.state.last_command = (
                    f"home needs confirmation: press H again to move up to {max_delta:.1f} units"
                )
                return
            self.state.pending_home_confirmation = False
        self.state.hold = False
        self._active_goal = home
        self.state.last_command = "moving toward home"

    def _handle_soft_stop(self, command: KeyCommand) -> None:
        self._active_goal = None
        self.state.hold = True
        self.state.last_command = "hold current position"
        if self.state.communication_fault:
            return
        try:
            self.robot.stop()
        except RobotInterfaceError as exc:
            self._enter_communication_fault(str(exc))

    def _handle_step_up(self, command: KeyCommand) -> None:
        self.state.step_degrees = min(
            self.config.control.coarse_step_degrees,
            self.state.step_degrees + self.config.control.fine_step_degrees,
        )
        self.state.last_command = f"step {self.state.step_degrees:.2f}"

    def _handle_step_down(self, command: KeyCommand) -> None:
        self.state.step_degrees = max(
            self.config.control.fine_step_degrees,
            self.state.step_degrees - self.config.control.fine_step_degrees,
        )
        self.state.last_command = f"step {self.state.step_degrees:.2f}"

    def _handle_speed_up(self, command: KeyCommand) -> None:
        self.state.speed_degs_per_sec = min(120.0, self.state.speed_degs_per_sec + 5.0)
        self.state.last_command = f"speed {self.state.speed_degs_per_sec:.1f}"

    def _handle_speed_down(self, command: KeyCommand) -> None:
        self.state.speed_degs_per_sec = max(5.0, self.state.speed_degs_per_sec - 5.0)
        self.state.last_command = f"speed {self.state.speed_degs_per_sec:.1f}"

    def _handle_select_joint(self, command: KeyCommand) -> None:
        if command.joint_index is None:
            return
        self.state.selected_joint_index = max(0, min(command.joint_index, len(self.config.joints) - 1))
        self.state.last_command = f"selected {self.state.selected_joint}"

    def _handle_toggle_step_mode(self, command: KeyCommand) -> None:
        midpoint = (self.config.control.fine_step_degrees + self.config.control.coarse_step_degrees) / 2.0
        if self.state.step_degrees > midpoint:
            self.state.step_degrees = self.config.control.fine_step_degrees
            label = "fine"
        else:
            self.state.step_degrees = self.config.control.coarse_step_degrees
            label = "coarse"
        self.state.last_command = f"{label} step {self.state.step_degrees:.2f}"

    def _handle_toggle_logging(self, command: KeyCommand) -> None:
        enabled = self.recorder.toggle()
        self.state.logging_enabled = enabled
        suffix = f" -> {self.recorder.log_file}" if enabled and self.recorder.log_file else ""
        self.state.last_command = f"logging {'on' if enabled else 'off'}{suffix}"

    def _handle_toggle_help(self, command: KeyCommand) -> None:
        self.state.help_visible = not self.state.help_visible
        self.state.last_command = "help shown" if self.state.help_visible else "help hidden"

    def _handle_recover(self, command: KeyCommand) -> None:
        if not self.state.communication_fault:
            self.state.last_command = "no communication fault to recover"
            return
        recover = getattr(self.robot, "recover", None)
        if not callable(recover):
            self.state.last_command = "recover unavailable; press Esc, check USB/power, restart app"
            return
        self.state.last_command = "trying robot communication recovery"
        try:
            observed = recover()
        except RobotInterfaceError as exc:
            self.state.last_error = str(exc)
            self.state.last_command = "recover failed; press Esc, check USB/power, restart app"
            return
        if observed:
            targets = self._clamp_targets(self.config.home_positions() | observed)
            self.state.targets = dict(targets)
            self.state.positions = dict(targets)
            self._sent_targets = dict(targets)
        self.state.communication_fault = False
        self.state.hold = True
        self.state.last_error = ""
        self.state.last_command = "recovered; tap Space then small movement keys"

    def _nudge_joint(self, joint_name: str, direction: int) -> None:
        joint = self.config.joints[joint_name]
        direction = apply_inversion(direction, joint)
        step = self.config.control.default_gripper_step if joint_name == "gripper" else self.state.step_degrees
        desired = dict(self.state.targets)
        desired[joint_name] = desired[joint_name] + direction * step
        self.state.targets = self._clamp_targets(desired)
        self.state.last_command = f"{joint_name} {'+' if direction > 0 else '-'}{step:.2f}"

    def _send_targets(self, now: Optional[float] = None) -> None:
        if self.state.hold or self.state.emergency_stop or self.state.communication_fault:
            return
        now = now if now is not None else time.monotonic()
        min_interval = 1.0 / self.config.control.hz
        if now - self._last_send_time < min_interval:
            return
        elapsed = max(min_interval, now - self._last_send_time) if self._last_send_time else min_interval
        outgoing = rate_limit_positions(
            previous=self._sent_targets,
            desired=self.state.targets,
            speed_units_per_sec=self.state.speed_degs_per_sec,
            elapsed_sec=elapsed,
            joints=self.config.joints,
        )
        outgoing = self._clamp_targets(outgoing)
        if self._targets_close(outgoing, self._sent_targets):
            return
        if self._only_gripper_changed(outgoing) and now - self._last_gripper_send_time < self.config.control.gripper_min_send_interval_sec:
            return
        try:
            self.robot.send_joint_positions(outgoing)
        except (RobotCommunicationError, RobotInterfaceError) as exc:
            self._enter_communication_fault(str(exc))
            return
        if not self._targets_close({"gripper": outgoing["gripper"]}, {"gripper": self._sent_targets["gripper"]}):
            self._last_gripper_send_time = now
        self._sent_targets = dict(outgoing)
        self._last_send_time = now

    def _refresh_positions(self) -> None:
        if self.state.communication_fault:
            return
        try:
            observed = self.robot.get_joint_positions()
        except (RobotCommunicationError, RobotInterfaceError) as exc:
            LOGGER.debug("Position refresh failed: %s", exc)
            return
        if observed:
            merged = dict(self.state.positions)
            merged.update({name: value for name, value in observed.items() if name in merged})
            self.state.positions = merged

    def _enter_communication_fault(self, message: str) -> None:
        self.state.communication_fault = True
        self.state.hold = True
        self._active_goal = None
        self.state.last_error = (
            "Robot communication lost. Release keys. Press Esc to quit. "
            "Check USB/power. Restart app if needed."
        )
        self.state.last_command = "communication fault"
        LOGGER.warning("Robot communication fault: %s", message)

    def _clamp_targets(self, targets: Dict[str, float]) -> Dict[str, float]:
        return clamp_positions(
            targets,
            self.config.joints,
            gripper_endpoint_margin=self.config.control.gripper_endpoint_margin,
        )

    def _targets_close(self, a: Dict[str, float], b: Dict[str, float]) -> bool:
        return positions_close(
            a,
            b,
            tolerance=self.config.control.joint_deadband,
            gripper_tolerance=self.config.control.gripper_deadband,
        )

    def _only_gripper_changed(self, outgoing: Dict[str, float]) -> bool:
        for joint, value in outgoing.items():
            if joint == "gripper":
                continue
            if abs(value - self._sent_targets.get(joint, value)) > self.config.control.joint_deadband:
                return False
        return abs(outgoing["gripper"] - self._sent_targets.get("gripper", outgoing["gripper"])) > self.config.control.gripper_deadband

    def _record(self, command: KeyCommand) -> None:
        self.recorder.record(
            key=command.key,
            command=self.state.last_command,
            targets=dict(self.state.targets),
            mode=self.state.mode,
            safety_state=self.state.safety_status,
        )
