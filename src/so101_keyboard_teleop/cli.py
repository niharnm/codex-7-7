from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import Optional, Sequence

from .bright_data_planner import (
    NaturalCommandPlan,
    NaturalMotionPlanner,
    PlannedCommand,
    SearchResult,
)
from .config import apply_cli_overrides, load_config
from .controller import TeleopController
from .dryrun_adapter import DryRunSO101Adapter
from .keymap import KeyMap
from .lerobot_adapter import LeRobotSO101Adapter
from .recording import TeleopRecorder
from .robot_interface import RobotArmInterface
from .safety import clamp_positions
from .terminal_ui import TerminalInput, TerminalUI
from .types import TeleopConfig


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.debug, args.mode, args.port)

    try:
        config = load_config(args.config)
        config = apply_cli_overrides(
            config,
            port=args.port,
            robot_id=args.robot_id,
            hz=args.hz,
            step=args.step,
            speed=args.speed,
        )
        validate_mode(args.mode, config, args.yes_i_know_this_moves_hardware)
        keymap = KeyMap.from_config(config)
        if args.natural_command and (
            args.scripted_test or args.tiny_motion_test or args.status_once
        ):
            raise ValueError("--natural-command cannot be combined with test or status-only modes")
        if args.scripted_test:
            if args.mode != "dry-run":
                raise ValueError("--scripted-test is dry-run only; use --tiny-motion-test for explicit real movement")
            robot = build_adapter(args.mode, config, args.debug)
            return run_scripted_test(config, robot, keymap, args.scripted_test)
        if args.tiny_motion_test:
            if args.mode != "real":
                raise ValueError("--tiny-motion-test requires --mode real")
            if not args.yes_i_know_this_moves_hardware:
                raise ValueError("--tiny-motion-test requires --yes-i-know-this-moves-hardware")
            robot = build_adapter(args.mode, config, args.debug)
            run_tiny_motion_test(config, robot, args.tiny_motion_joint, args.tiny_motion_degrees)
            return 0
        if args.status_once and args.mode == "real":
            robot = build_adapter(args.mode, config, args.debug)
            run_hardware_check(robot)
            return 0
        if args.natural_command:
            robot = build_adapter(args.mode, config, args.debug)
            recorder = TeleopRecorder(args.log_file, enabled=bool(args.log_file))
            return run_natural_command(
                config=config,
                robot=robot,
                keymap=keymap,
                phrase=args.natural_command,
                recorder=recorder,
                mode=args.mode,
                allow_offline=args.allow_offline_natural_command,
                pause_override=args.natural_command_pause,
            )
        robot = build_adapter(args.mode, config, args.debug)
        recorder = TeleopRecorder(args.log_file)
        controller = TeleopController(config, robot, keymap, recorder=recorder, mode=args.mode)
        if args.mode == "real":
            print_real_preflight(config)
        controller.connect()
        if args.status_once:
            ui = TerminalUI(config, keymap)
            ui.render(controller.state, force=True)
            controller.shutdown()
            return 0
        run_interactive(controller, TerminalUI(config, keymap))
        return 0
    except KeyboardInterrupt:
        print("\nEmergency stop requested with Ctrl+C.")
        return 130
    except Exception as exc:
        if args.debug:
            raise
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Keyboard teleoperation for the SO-101 arm.")
    parser.add_argument("--mode", choices=["dry-run", "real"], default="dry-run")
    parser.add_argument("--config", help="Path to YAML config file.")
    parser.add_argument("--port", help="SO-101 serial port, for example /dev/ttyACM0.")
    parser.add_argument("--robot-id", help="LeRobot calibration/robot id.")
    parser.add_argument("--hz", type=int, help="Maximum command send rate.")
    parser.add_argument("--step", type=float, help="Default arm joint step in degrees.")
    parser.add_argument("--speed", type=float, help="Maximum command speed in degrees or gripper units per second.")
    parser.add_argument("--debug", action="store_true", help="Enable debug logs.")
    parser.add_argument(
        "--yes-i-know-this-moves-hardware",
        action="store_true",
        help="Skip the real-mode ARM confirmation prompt.",
    )
    parser.add_argument("--log-file", help="JSONL teleoperation log file.")
    parser.add_argument(
        "--status-once",
        action="store_true",
        help="Print one status screen; in real mode this connects, reads state, and disconnects without sending motion.",
    )
    parser.add_argument(
        "--scripted-test",
        nargs="?",
        const="w,a,s,d,q,e,r,f,z,x,c,v,space",
        help="Run a non-interactive dry-run smoke test with comma-separated keys.",
    )
    parser.add_argument(
        "--tiny-motion-test",
        action="store_true",
        help="Explicit real-hardware test: move one joint a tiny amount and return.",
    )
    parser.add_argument(
        "--tiny-motion-joint",
        "--joint",
        default="wrist_roll",
        help="Joint for --tiny-motion-test.",
    )
    parser.add_argument(
        "--tiny-motion-degrees",
        "--degrees",
        type=float,
        default=2.0,
        help="Max 2 degrees by default.",
    )
    parser.add_argument(
        "--natural-command",
        help="Use Bright Data SERP context to map a phrase like 'wave' to safe simple commands and execute it.",
    )
    parser.add_argument(
        "--allow-offline-natural-command",
        action="store_true",
        help="Allow built-in gesture matching when Bright Data credentials are not configured.",
    )
    parser.add_argument(
        "--natural-command-pause",
        type=float,
        help="Override the pause after each generated simple command, in seconds.",
    )
    return parser


def configure_logging(debug: bool, mode: str, port: Optional[str]) -> None:
    log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s mode=%(mode)s port=%(port)s: %(message)s"
    )

    file_handler = logging.FileHandler(log_dir / "runtime.log", encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_ContextFilter(mode, port))
    root.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG if debug else logging.CRITICAL)
    console_handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(console_handler)


class _ContextFilter(logging.Filter):
    def __init__(self, mode: str, port: Optional[str]) -> None:
        super().__init__()
        self._mode = mode
        self._port = port or ""

    def filter(self, record: logging.LogRecord) -> bool:
        record.mode = self._mode
        record.port = self._port
        return True


def validate_mode(mode: str, config: TeleopConfig, confirmed: bool) -> None:
    if mode != "real":
        return
    if config.robot.type != "so101_follower":
        raise ValueError(f"This app is built for robot.type=so101_follower, got {config.robot.type!r}")
    if not config.robot.port:
        raise ValueError("Real mode requires --port or robot.port in the config file.")
    if config.control.require_real_mode_confirmation and not confirmed:
        print("REAL HARDWARE MODE")
        print("The SO-101 will move. Keep the arm clear of people, laptops, and fragile objects.")
        print("Start from a stable pose and keep one hand ready to cut power.")
        response = input("Type ARM to enable real hardware mode: ")
        if response.strip() != "ARM":
            raise ValueError("Real hardware mode was not confirmed.")


def build_adapter(mode: str, config: TeleopConfig, debug: bool = False) -> RobotArmInterface:
    if mode == "dry-run":
        return DryRunSO101Adapter(
            joints=config.joints,
            home_positions=config.home_positions(),
            speed_units_per_sec=config.control.speed_degs_per_sec,
        )
    return LeRobotSO101Adapter(config, debug=debug)


def print_real_preflight(config: TeleopConfig) -> None:
    print("SO-101 REAL MODE PREFLIGHT")
    print(f"- Port: {config.robot.port}")
    print(f"- Robot ID: {config.robot.id}")
    print("- Keep arm clear. Start with small taps.")
    print("- Esc = emergency quit. If movement freezes, release keys and press Esc.")


def run_interactive(controller: TeleopController, ui: TerminalUI) -> None:
    interval = 1.0 / controller.config.control.hz
    try:
        with TerminalInput() as keyboard:
            ui.render(controller.state, force=True)
            while controller.state.running:
                key = keyboard.read_key(timeout=interval)
                if key is not None:
                    controller.handle_key(key)
                controller.tick()
                ui.render(controller.state)
    finally:
        controller.shutdown()


def run_hardware_check(robot: RobotArmInterface) -> None:
    robot.connect()
    try:
        positions = robot.get_joint_positions()
        diagnostics = getattr(robot, "diagnostics", lambda: {})()
        print("SO-101 hardware check: connected and read state without sending motion.")
        for key, value in diagnostics.items():
            print(f"{key}: {value}")
        print("joint_positions:")
        for joint, value in sorted(positions.items()):
            print(f"  {joint}: {value:.3f}")
    finally:
        robot.disconnect()


def run_scripted_test(
    config: TeleopConfig,
    robot: RobotArmInterface,
    keymap: KeyMap,
    keys_csv: str,
) -> int:
    keys = [_decode_script_key(key.strip()) for key in keys_csv.split(",") if key.strip()]
    recorder = TeleopRecorder()
    controller = TeleopController(config, robot, keymap, recorder=recorder, mode="dry-run")
    controller.connect()
    try:
        for key in keys:
            controller.handle_key(key)
            controller.tick()
            time.sleep(1.0 / config.control.hz)
            controller.tick()
        print("scripted dry-run smoke test passed")
        print(f"keys: {keys_csv}")
        print(f"safety: {controller.state.safety_status}")
        print(f"last_command: {controller.state.last_command}")
        for joint, target in controller.state.targets.items():
            print(f"{joint}: {target:.3f}")
        return 0
    finally:
        controller.shutdown()


def run_natural_command(
    config: TeleopConfig,
    robot: RobotArmInterface,
    keymap: KeyMap,
    phrase: str,
    recorder: TeleopRecorder,
    mode: str,
    allow_offline: bool,
    pause_override: Optional[float],
) -> int:
    if pause_override is not None and pause_override < 0:
        raise ValueError("--natural-command-pause must be non-negative")
    planner = NaturalMotionPlanner.from_env(config, allow_offline=allow_offline)
    plan = planner.plan(phrase)
    print_natural_plan(plan)
    controller = TeleopController(config, robot, keymap, recorder=recorder, mode=mode)
    if mode == "real":
        print_real_preflight(config)
    controller.connect()
    try:
        execute_planned_commands(controller, plan.commands, pause_override=pause_override)
        print(f"natural command complete: {controller.state.last_command}")
        print(f"safety: {controller.state.safety_status}")
        for joint, target in controller.state.targets.items():
            print(f"{joint}: {target:.3f}")
        return 0
    finally:
        controller.shutdown()


def execute_planned_commands(
    controller: TeleopController,
    commands: Sequence[PlannedCommand],
    pause_override: Optional[float] = None,
) -> None:
    interval = 1.0 / controller.config.control.hz
    for command in commands:
        if controller.state.emergency_stop or controller.state.communication_fault:
            break
        controller.handle_key(_decode_script_key(command.key))
        pause_sec = pause_override if pause_override is not None else command.pause_sec
        deadline = time.monotonic() + max(0.0, pause_sec)
        while controller.state.running and time.monotonic() < deadline:
            controller.tick()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))
    controller.tick()


def print_natural_plan(plan: NaturalCommandPlan) -> None:
    source_label = "Bright Data" if plan.used_bright_data else "offline matcher"
    print(f"Natural command plan from {source_label}")
    print(f"- Request: {plan.user_request}")
    print(f"- Matched motion: {plan.matched_motion}")
    print(f"- Rationale: {plan.rationale}")
    print(f"- Simple commands: {', '.join(plan.key_names)}")
    if plan.sources:
        print("- Bright Data sources:")
        for source in plan.sources[:3]:
            print(f"  {_format_source(source)}")


def _format_source(source: SearchResult) -> str:
    title = source.title or source.description or "Untitled result"
    if source.url:
        return f"{title} ({source.url})"
    return title


def run_tiny_motion_test(
    config: TeleopConfig,
    robot: RobotArmInterface,
    joint: str,
    degrees: float,
) -> None:
    if joint not in config.joints:
        raise ValueError(f"Unknown joint {joint!r}; choose one of {', '.join(config.joints)}")
    magnitude = min(abs(degrees), 2.0)
    if magnitude <= 0:
        raise ValueError("--tiny-motion-degrees must be positive")
    print(
        f"TINY MOTION TEST: {joint} will move +{magnitude:.2f}, pause, then return. "
        "Keep the arm clear and be ready to cut power."
    )
    robot.connect()
    try:
        current = robot.get_joint_positions()
        if joint not in current:
            raise ValueError(f"Current observation did not include {joint!r}")
        target = dict(current)
        target[joint] = target[joint] + magnitude
        target = clamp_positions(
            target,
            config.joints,
            gripper_endpoint_margin=config.control.gripper_endpoint_margin,
        )
        print(f"current {joint}: {current[joint]:.3f}")
        print(f"test target {joint}: {target[joint]:.3f}")
        robot.send_joint_positions(target)
        time.sleep(0.75)
        robot.send_joint_positions(current)
        time.sleep(0.75)
        robot.stop()
        print("Tiny motion test complete; returned to starting target.")
    finally:
        robot.disconnect()


def _decode_script_key(key: str) -> str:
    aliases = {
        "space": " ",
        "esc": "\x1b",
        "ctrl_c": "\x03",
        "up": "\x1b[A",
        "down": "\x1b[B",
    }
    return aliases.get(key.lower(), key)
