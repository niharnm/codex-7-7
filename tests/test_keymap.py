import unittest

from so101_keyboard_teleop.config import load_config
from so101_keyboard_teleop.keymap import KeyMap, normalize_key


class KeyMapTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config("configs/so101.default.yaml")
        self.keymap = KeyMap.from_config(self.config)

    def test_joint_key_mapping(self):
        command = self.keymap.resolve("w")

        self.assertEqual(command.kind, "move")
        self.assertEqual(command.joint, "shoulder_lift")
        self.assertEqual(command.direction, 1)

    def test_special_key_mapping(self):
        self.assertEqual(self.keymap.resolve(" ").kind, "soft_stop")
        self.assertEqual(self.keymap.resolve("\x1b").kind, "emergency_stop")
        self.assertEqual(self.keymap.resolve("1").joint_index, 0)
        self.assertEqual(self.keymap.resolve("\x1b[A").kind, "nudge_selected")
        self.assertEqual(self.keymap.resolve("u").direction, 1)
        self.assertEqual(self.keymap.resolve("j").direction, -1)
        self.assertEqual(self.keymap.resolve("k").kind, "recover")

    def test_normalize_keys(self):
        self.assertEqual(normalize_key("W"), "w")
        self.assertEqual(normalize_key("\x03"), "ctrl_c")
        self.assertEqual(normalize_key("\x1b[B"), "down")


if __name__ == "__main__":
    unittest.main()
