import unittest
from contextlib import redirect_stdout
from io import StringIO

from so101_keyboard_teleop.cli import main


class CliTests(unittest.TestCase):
    def test_scripted_dry_run_smoke(self):
        with redirect_stdout(StringIO()):
            code = main(["--mode", "dry-run", "--scripted-test", "w,s,space"])

        self.assertEqual(code, 0)

    def test_natural_command_dry_run_smoke(self):
        with redirect_stdout(StringIO()):
            code = main(
                [
                    "--mode",
                    "dry-run",
                    "--natural-command",
                    "wave",
                    "--allow-offline-natural-command",
                    "--natural-command-pause",
                    "0",
                ]
            )

        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
