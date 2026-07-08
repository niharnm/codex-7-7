import unittest

from so101_keyboard_teleop.bright_data_planner import (
    NaturalMotionPlanner,
    SearchResult,
)
from so101_keyboard_teleop.config import load_config


class FakeSearchClient:
    def __init__(self):
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        return (
            SearchResult(
                title="How robot arms wave",
                url="https://example.com/robot-wave",
                description="A wave gesture moves a hand side to side and back and forth.",
            ),
        )


class NaturalMotionPlannerTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config("configs/so101.default.yaml")

    def test_wave_uses_bright_data_context_and_whitelisted_keys(self):
        search_client = FakeSearchClient()
        planner = NaturalMotionPlanner(self.config, search_client=search_client)

        plan = planner.plan("wave")

        self.assertTrue(plan.used_bright_data)
        self.assertEqual(plan.matched_motion, "wave")
        self.assertIn("wave robot arm gesture", search_client.queries[0])
        self.assertIn("x", plan.key_names)
        self.assertIn("z", plan.key_names)
        self.assertEqual(plan.key_names[-1], "space")

    def test_offline_fallback_can_open_gripper(self):
        planner = NaturalMotionPlanner(self.config, allow_offline=True)

        plan = planner.plan("open gripper")

        self.assertFalse(plan.used_bright_data)
        self.assertEqual(plan.matched_motion, "open_gripper")
        self.assertIn("v", plan.key_names)

    def test_unknown_motion_is_rejected(self):
        planner = NaturalMotionPlanner(self.config, allow_offline=True)

        with self.assertRaises(ValueError):
            planner.plan("make coffee")


if __name__ == "__main__":
    unittest.main()
