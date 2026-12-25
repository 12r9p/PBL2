"""Host-side tests: python -m unittest discover -s tests -v."""
import unittest

from pico.ble_receiver import PresenceDetector, get_name


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.detector = PresenceDetector(lambda now, then: now - then)

    def test_threshold_is_inclusive_and_requires_fifteen_seconds(self):
        self.detector.update(-80, 0)
        self.detector.update(-92, 1000)
        for t in range(2000, 16000, 1000):
            self.detector.update(-92, t)
        self.assertEqual(self.detector.status, "在室")
        _, _, changed = self.detector.update(-92, 16000)
        self.assertTrue(changed)
        self.assertEqual(self.detector.status, "退出")

    def test_recovery_resets_exit_timer(self):
        self.detector.update(-80, 0)
        for t in range(1000, 11000, 1000):
            self.detector.update(-95, t)
        _, notice, _ = self.detector.update(-91, 11000)
        self.assertEqual(notice, "weak_cancelled")
        for t in range(12000, 27000, 1000):
            self.detector.update(-95, t)
        self.assertEqual(self.detector.status, "在室")
        self.detector.update(-95, 27000)
        self.assertEqual(self.detector.status, "退出")

    def test_missing_packets_reset_timer(self):
        self.detector.update(-80, 0)
        self.detector.update(-95, 1000)
        self.detector.update(-95, 17000)
        self.assertEqual(self.detector.status, "在室")
        self.assertEqual(self.detector.weak_since, 17000)

    def test_startup_weak_is_unknown_until_confirmed(self):
        for t in range(0, 15000, 1000):
            self.detector.update(-95, t)
        self.assertIsNone(self.detector.status)
        self.detector.update(-95, 15000)
        self.assertEqual(self.detector.status, "退出")

    def test_exit_then_immediate_return(self):
        for t in range(0, 16000, 1000):
            self.detector.update(-95, t)
        self.assertEqual(self.detector.status, "退出")
        _, _, changed = self.detector.update(-91, 16000)
        self.assertTrue(changed)
        self.assertEqual(self.detector.status, "在室")

    def test_moving_average_uses_latest_ten(self):
        for i in range(12):
            average, _, _ = self.detector.update(-50 - i, i * 200)
        self.assertAlmostEqual(average, -56.5)
        self.assertEqual(len(self.detector.rssi_list), 10)

    def test_local_name_parsing(self):
        name = b"M5_BEACON_01"
        payload = bytes([2, 0x01, 0x06, len(name) + 1, 0x09]) + name
        self.assertEqual(get_name(payload), name)
        self.assertIsNone(get_name(b"\x14\x09abc"))
        self.assertIsNone(get_name(b"\x00"))


if __name__ == "__main__":
    unittest.main()
