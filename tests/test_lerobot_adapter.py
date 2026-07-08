import unittest
from dataclasses import replace

from so101_keyboard_teleop.config import load_config
from so101_keyboard_teleop.lerobot_adapter import LeRobotSO101Adapter


class LeRobotAdapterTests(unittest.TestCase):
    def test_stop_falls_back_to_last_known_positions_when_read_fails(self):
        config = load_config("configs/so101.default.yaml")
        config = replace(
            config,
            robot=replace(config.robot, read_retries=1, send_retries=1, retry_delay_sec=0.0),
        )
        adapter = LeRobotSO101Adapter(config)
        fake = FakeRobot()
        adapter._robot = fake
        adapter._connected = True
        adapter._last_known_positions = config.home_positions()

        adapter.stop()

        self.assertEqual(len(fake.actions), 1)
        self.assertEqual(fake.actions[0]["gripper.pos"], 50.0)


class FakeRobot:
    action_features = {
        "shoulder_pan.pos": float,
        "shoulder_lift.pos": float,
        "elbow_flex.pos": float,
        "wrist_flex.pos": float,
        "wrist_roll.pos": float,
        "gripper.pos": float,
    }

    def __init__(self):
        self.actions = []

    def get_observation(self):
        raise ConnectionError("read failed")

    def send_action(self, action):
        self.actions.append(dict(action))
        return action


if __name__ == "__main__":
    unittest.main()
