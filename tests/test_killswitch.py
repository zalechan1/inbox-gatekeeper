"""Kill switch tests."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.killswitch import KillSwitch, KillSwitchTriggered


class TestKillSwitch(unittest.TestCase):
    def test_not_triggered_by_default(self):
        ks = KillSwitch()
        self.assertFalse(ks.is_triggered)
        ks.check()  # must not raise

    def test_trigger_halts(self):
        ks = KillSwitch()
        ks.trigger("demo stop")
        self.assertTrue(ks.is_triggered)
        with self.assertRaises(KillSwitchTriggered):
            ks.check()
        self.assertEqual(ks.reason, "demo stop")

    def test_file_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            kill_file = os.path.join(tmp, "STOP")
            ks = KillSwitch(kill_file=kill_file)
            self.assertFalse(ks.is_triggered)
            open(kill_file, "w").close()
            self.assertTrue(ks.is_triggered)
            with self.assertRaises(KillSwitchTriggered):
                ks.check()

    def test_reset(self):
        ks = KillSwitch()
        ks.trigger("x")
        ks.reset()
        self.assertFalse(ks.is_triggered)


if __name__ == "__main__":
    unittest.main()
