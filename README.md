# SO-101 Keyboard Teleop

Keyboard teleoperation for the Hugging Face / LeRobot SO-101 follower arm. It gives a hackathon operator a live terminal interface, joint-level keyboard control, conservative safety limits, dry-run simulation, JSONL action logging, and a hardware adapter isolated to one file.

The SO-101 is treated as five arm joints plus a gripper: `shoulder_pan`, `shoulder_lift`, `elbow_flex`, `wrist_flex`, `wrist_roll`, and `gripper`.

## Why It Matters

This is a demo-ready control surface for quickly proving that a laptop can command an SO-101 in real time. The logs can also become teleoperation traces for future imitation learning or replay experiments.

## Features

- Real hardware mode through LeRobot when installed.
- Dry-run mode with simulated joint motion when no arm is connected.
- Single-key terminal controls, no Enter required.
- Joint limits, inversion, home pose, speed cap, and command rate limit.
- Emergency stop with Esc or Ctrl+C.
- Soft hold with Space.
- Adjustable step size and speed during the demo.
- Startup confirmation before real hardware can move.
- JSONL logging and optional replay command.
- Bright Data-backed natural commands, for example mapping `wave` to safe simple robot controls.

## Safety Warning

Real mode moves physical hardware. Calibrate the SO-101 first, keep the arm clear of people, laptops, and fragile objects, and start from a stable pose. Keep one hand ready to cut power. This app does not automatically home on connect; it first tries to read the current pose and initializes targets from that pose.

If the current pose cannot be read, targets initialize to the configured home pose and a warning is shown. Do not send real movement commands until you understand the physical pose and calibration state.

## Install

Use Python 3.10+ for the project environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[hardware,dev]"
```

For dry-run only, this is enough:

```bash
pip install -e .
```

LeRobot SO-101 hardware setup needs Feetech support. This repo's hardware extra requests it from PyPI:

```bash
pip install -e ".[hardware]"
```

If you are installing LeRobot from a cloned LeRobot checkout instead, run this inside the LeRobot repo:

```bash
pip install -e ".[feetech]"
```

Use the LeRobot install instructions for your platform if PyPI extras do not match your local setup.

## Hardware Setup Assumptions

- The robot is a calibrated LeRobot SO-101 follower arm.
- Motor IDs and baudrate have already been configured.
- The follower USB port is known.
- The LeRobot calibration id matches `robot.id` or `--robot-id`.

Find the USB port:

```bash
lerobot-find-port
```

Calibrate the follower before real teleop:

```bash
lerobot-calibrate \
  --robot.type=so101_follower \
  --robot.port=/dev/ttyACM0 \
  --robot.id=hackathon_so101
```

On Linux, if serial permissions fail:

```bash
sudo chmod 666 /dev/ttyACM*
```

## Dry-Run Demo

After install:

```bash
python -m so101_keyboard_teleop --mode dry-run
```

For a non-interactive smoke test in CI or this coding environment:

```bash
python -m so101_keyboard_teleop --mode dry-run --status-once
```

To exercise the controller without a TTY:

```bash
python -m so101_keyboard_teleop --mode dry-run --scripted-test w,a,s,d,q,e,r,f,z,x,c,v,space
```

Natural-language dry-run through Bright Data:

```bash
export BRIGHT_DATA_API_KEY=your_bright_data_api_key
export BRIGHT_DATA_SERP_ZONE=serp_api1

python -m so101_keyboard_teleop \
  --mode dry-run \
  --natural-command "wave"
```

The app sends a SERP request through Bright Data, scores the returned search context against a whitelist of built-in motions, prints the matched plan, then executes only normal key-style commands through the existing safety controller. For demos without credentials, use the built-in matcher explicitly:

```bash
python -m so101_keyboard_teleop \
  --mode dry-run \
  --natural-command "wave" \
  --allow-offline-natural-command
```

## Real Hardware

Start with dry-run, then run real mode:

```bash
python -m so101_keyboard_teleop \
  --mode real \
  --port /dev/ttyACM0 \
  --robot-id hackathon_so101
```

To skip the typed `ARM` confirmation only when you are already physically ready:

```bash
python -m so101_keyboard_teleop \
  --mode real \
  --port /dev/ttyACM0 \
  --robot-id hackathon_so101 \
  --yes-i-know-this-moves-hardware
```

Config-file mode:

```bash
python -m so101_keyboard_teleop --config configs/so101.default.yaml --mode dry-run
```

Safe connection-only hardware check. This connects, reads the current joint state, prints LeRobot action/observation keys, and disconnects without sending a motion command:

```bash
python -m so101_keyboard_teleop \
  --mode real \
  --port /dev/tty.usbmodemXXXX \
  --robot-id hackathon_so101 \
  --status-once \
  --yes-i-know-this-moves-hardware
```

Optional tiny movement test. Run this only with the arm clear and your hand ready to cut power:

```bash
python -m so101_keyboard_teleop \
  --mode real \
  --port /dev/tty.usbmodemXXXX \
  --robot-id hackathon_so101 \
  --tiny-motion-test \
  --tiny-motion-joint wrist_roll \
  --tiny-motion-degrees 2 \
  --yes-i-know-this-moves-hardware
```

Natural commands can also run on real hardware, but they still require the normal real-mode confirmation:

```bash
python -m so101_keyboard_teleop \
  --mode real \
  --port /dev/tty.usbmodemXXXX \
  --robot-id hackathon_so101 \
  --natural-command "wave" \
  --yes-i-know-this-moves-hardware
```

## Keybindings

| Key | Action |
| --- | --- |
| W / S | shoulder_lift up / down |
| A / D | shoulder_pan left / right |
| Q / E | elbow_flex up / down |
| R / F | wrist_flex up / down |
| Z / X | wrist_roll left / right |
| C / V | gripper close / open |
| O / P | gripper close / open alias |
| 1-6 | select a joint |
| U / J | nudge selected joint up / down |
| Arrow Up / Down | nudge selected joint alias |
| H | move toward configured home pose |
| Space | soft stop / hold current target |
| Esc | emergency stop and quit |
| Ctrl+C | emergency stop path |
| +/- | increase / decrease joint step size |
| [ / ] | decrease / increase speed cap |
| T | toggle fine/coarse step |
| L | toggle JSONL logging |
| ? | show/hide help |

## Logging and Replay

Press `L` during teleop to save JSONL rows under `logs/session-*.jsonl`, or provide a specific path:

```bash
python -m so101_keyboard_teleop --mode dry-run --log-file logs/demo.jsonl
```

Replay in dry-run:

```bash
python -m so101_keyboard_teleop.replay --log-file logs/demo.jsonl --mode dry-run
```

Replay on real hardware also requires the normal real-mode confirmation:

```bash
python -m so101_keyboard_teleop.replay \
  --log-file logs/demo.jsonl \
  --mode real \
  --port /dev/ttyACM0 \
  --robot-id hackathon_so101
```

## Configuration

Edit `configs/so101.default.yaml` for ports, limits, home pose, inversion, speed, and keybindings. The conservative joint limits are placeholders for a hackathon table setup; tighten them to match your calibrated arm, workspace, and end effector.

LeRobot-specific hardware code is isolated in:

```text
src/so101_keyboard_teleop/lerobot_adapter.py
```

If your installed LeRobot API differs, update only that file first.

## 60-Second Hackathon Demo Script

1. Start dry-run: `python -m so101_keyboard_teleop --mode dry-run`.
2. Show the live joint table, keybindings, selected joint, and safety state.
3. Connect the SO-101 and find the port with `lerobot-find-port`.
4. Run real mode with `--port` and `--robot-id`.
5. Press W/A/S/D to move shoulder and base.
6. Press Q/E for elbow.
7. Press R/F and Z/X for wrist motion.
8. Press C/V for the gripper.
9. Press +/- and [/] to show precision and speed control.
10. Press L to turn logging on.
11. Press Space to hold.
12. Press Esc for emergency stop, then show the saved log for replay/training.

## Troubleshooting

- `LeRobot SO-101 API not found or changed`: install LeRobot with Feetech support, then check `lerobot_adapter.py`.
- `Real mode requires --port`: run `lerobot-find-port`, then pass the detected follower port.
- Serial permission denied on Linux: try `sudo chmod 666 /dev/ttyACM*`.
- Arm moves the wrong direction: flip `invert: true` for that joint in the config.
- Arm reaches a risky area: tighten that joint's min/max in the config before continuing.
- Keyboard requires Enter: make sure you are running in a real terminal, not an IDE output pane.
- No calibration found: calibrate with LeRobot before using this app.

## Future Upgrades

- Cartesian jog mode with a verified SO-101 kinematics model.
- Web UI or gamepad teleop using the same controller and adapter interfaces.
- Dataset export directly to LeRobotDataset format.
- Per-joint speed caps and workspace-aware collision limits.
