import unittest

from so101_keyboard_teleop.config import load_config
from so101_keyboard_teleop.types import JOINT_NAMES


class ConfigTests(unittest.TestCase):
    def test_load_default_config_file(self):
        config = load_config("configs/so101.default.yaml")

        self.assertEqual(config.robot.type, "so101_follower")
        self.assertEqual(config.robot.id, "hackathon_so101")
        self.assertEqual(list(config.joints.keys()), list(JOINT_NAMES))
        self.assertIn("w", config.keybindings)
        self.assertEqual(config.keybindings["w"].joint, "shoulder_lift")
        self.assertEqual(config.control.hz, 30)
        self.assertEqual(config.control.default_step_degrees, 3.0)
        self.assertEqual(config.control.fine_step_degrees, 1.0)
        self.assertEqual(config.control.coarse_step_degrees, 6.0)
        self.assertEqual(config.control.speed_degs_per_sec, 75.0)
        self.assertEqual(config.control.gripper_endpoint_margin, 2.0)


if __name__ == "__main__":
    unittest.main()
