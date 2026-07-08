import time
import unittest
from dataclasses import replace

from so101_keyboard_teleop.config import apply_cli_overrides, load_config
from so101_keyboard_teleop.controller import TeleopController
from so101_keyboard_teleop.dryrun_adapter import DryRunSO101Adapter
from so101_keyboard_teleop.keymap import KeyMap
from so101_keyboard_teleop.robot_interface import RobotArmInterface, RobotCommunicationError


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config("configs/so101.default.yaml")
        self.adapter = DryRunSO101Adapter(
            self.config.joints,
            self.config.home_positions(),
            speed_units_per_sec=200.0,
        )
        self.controller = TeleopController(
            self.config,
            self.adapter,
            KeyMap.from_config(self.config),
            mode="dry-run",
        )
        self.controller.connect()

    def tearDown(self):
        self.controller.shutdown()

    def test_keypress_updates_target(self):
        start = self.controller.state.targets["shoulder_lift"]

        self.controller.handle_key("w")

        self.assertGreater(self.controller.state.targets["shoulder_lift"], start)

    def test_emergency_stop_blocks_movement(self):
        self.controller.emergency_stop("test stop")
        before = dict(self.controller.state.targets)

        self.controller.handle_key("w")

        self.assertEqual(self.controller.state.targets, before)
        self.assertTrue(self.controller.state.emergency_stop)

    def test_home_command_moves_target_toward_home(self):
        self.controller.handle_key("w")
        self.controller.handle_key("w")
        moved = self.controller.state.targets["shoulder_lift"]

        self.controller.handle_key("h")
        self.controller.tick()

        self.assertLess(self.controller.state.targets["shoulder_lift"], moved)

    def test_real_home_requires_second_press_for_large_move(self):
        controller = TeleopController(
            self.config,
            self.adapter,
            KeyMap.from_config(self.config),
            mode="real",
        )
        controller.state.targets["shoulder_lift"] = 20.0

        controller.handle_key("h")

        self.assertTrue(controller.state.pending_home_confirmation)
        self.assertIsNone(controller._active_goal)

    def test_dry_run_adapter_updates_state(self):
        self.adapter.send_joint_positions({"shoulder_lift": 20.0})
        time.sleep(0.03)
        observed = self.adapter.get_joint_positions()

        self.assertGreater(observed["shoulder_lift"], 0.0)

    def test_deadband_avoids_duplicate_sends(self):
        config = apply_cli_overrides(self.config, speed=120.0)
        adapter = CountingAdapter(config.home_positions())
        controller = TeleopController(config, adapter, KeyMap.from_config(config), mode="dry-run")
        controller.connect()

        controller.handle_key("w")
        controller.tick()
        first_count = len(adapter.sent)
        controller._last_send_time = 0.0
        controller.tick()

        self.assertEqual(first_count, 1)
        self.assertEqual(len(adapter.sent), 1)

    def test_communication_fault_blocks_movement(self):
        config = apply_cli_overrides(self.config, speed=120.0)
        adapter = CountingAdapter(config.home_positions(), fail_send=True)
        controller = TeleopController(config, adapter, KeyMap.from_config(config), mode="real")
        controller.connect()

        controller.handle_key("w")
        controller.tick()
        before = dict(controller.state.targets)
        controller.handle_key("w")

        self.assertTrue(controller.state.communication_fault)
        self.assertTrue(controller.state.running)
        self.assertEqual(controller.state.targets, before)

    def test_gripper_endpoint_margin_clamps_target(self):
        for _ in range(40):
            self.controller.handle_key("v")

        self.assertEqual(self.controller.state.targets["gripper"], 98.0)


class CountingAdapter(RobotArmInterface):
    def __init__(self, positions, fail_send=False):
        self.positions = dict(positions)
        self.fail_send = fail_send
        self.connected = False
        self.sent = []

    def connect(self):
        self.connected = True

    def disconnect(self):
        self.connected = False

    def get_joint_positions(self):
        return dict(self.positions)

    def send_joint_positions(self, targets):
        if self.fail_send:
            raise RobotCommunicationError("temporary bus failure")
        self.positions.update(targets)
        self.sent.append(dict(targets))

    def stop(self):
        pass

    def is_connected(self):
        return self.connected


if __name__ == "__main__":
    unittest.main()
