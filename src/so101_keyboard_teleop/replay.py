from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from typing import Dict, Iterable, Optional, Sequence

from .cli import build_adapter, validate_mode
from .config import apply_cli_overrides, load_config


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Replay a SO-101 keyboard teleop JSONL log.")
    parser.add_argument("--log-file", required=True)
    parser.add_argument("--mode", choices=["dry-run", "real"], default="dry-run")
    parser.add_argument("--config")
    parser.add_argument("--port")
    parser.add_argument("--robot-id")
    parser.add_argument("--speed-scale", type=float, default=1.0)
    parser.add_argument("--yes-i-know-this-moves-hardware", action="store_true")
    parser.add_argument("--debug", action="store_true")
    try:
        args = parser.parse_args(argv)
        config = load_config(args.config)
        config = apply_cli_overrides(config, port=args.port, robot_id=args.robot_id)
        validate_mode(args.mode, config, args.yes_i_know_this_moves_hardware)
        events = list(_read_events(args.log_file))
        robot = build_adapter(args.mode, config, args.debug)
        robot.connect()
        previous_time: Optional[datetime] = None
        for event_time, targets in events:
            if previous_time is not None:
                delay = max(0.0, (event_time - previous_time).total_seconds())
                time.sleep(delay / max(args.speed_scale, 0.01))
            robot.send_joint_positions(targets)
            previous_time = event_time
        robot.stop()
        robot.disconnect()
        print(f"Replayed {len(events)} target frames in {args.mode} mode.")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def _read_events(path: str) -> Iterable[tuple[datetime, Dict[str, float]]]:
    with open(path, "r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            payload = json.loads(line)
            timestamp = payload.get("timestamp")
            targets = payload.get("targets")
            if not timestamp or not isinstance(targets, dict):
                raise ValueError(f"Invalid replay row {line_number}: missing timestamp or targets")
            yield datetime.fromisoformat(timestamp), {str(key): float(value) for key, value in targets.items()}


if __name__ == "__main__":
    raise SystemExit(main())
