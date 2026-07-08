import unittest

from so101_keyboard_teleop.config import load_config
from so101_keyboard_teleop.safety import apply_inversion, clamp, clamp_positions, rate_limit_positions


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config("configs/so101.default.yaml")

    def test_clamp(self):
        self.assertEqual(clamp(5, 0, 10), 5)
        self.assertEqual(clamp(-5, 0, 10), 0)
        self.assertEqual(clamp(15, 0, 10), 10)

    def test_clamp_positions(self):
        targets = {"shoulder_pan": 999, "gripper": -10}
        clamped = clamp_positions(targets, self.config.joints)

        self.assertEqual(clamped["shoulder_pan"], self.config.joints["shoulder_pan"].max)
        self.assertEqual(clamped["gripper"], 0)

    def test_inversion(self):
        joint = self.config.joints["shoulder_pan"]
        self.assertEqual(apply_inversion(1, joint), 1)

    def test_rate_limit(self):
        previous = {"shoulder_lift": 0.0}
        desired = {"shoulder_lift": 20.0}
        limited = rate_limit_positions(previous, desired, 10.0, 0.5, self.config.joints)

        self.assertEqual(limited["shoulder_lift"], 5.0)


if __name__ == "__main__":
    unittest.main()
