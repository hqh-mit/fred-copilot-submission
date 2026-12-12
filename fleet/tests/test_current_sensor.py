"""The spool current sensor, on a fake I2C bus: decoding, set-up, a dead sensor, and what reaches telemetry."""
import unittest

from fleet.core import current_sensor as S
from fleet.core.fred_core import Core
from fleet.core.hardware import FakeHardware


class FakeBus:
    def __init__(self):
        self.regs = {S.REG_CONFIG: 0x399F, S.REG_SHUNT: 1234, S.REG_BUS: 3000 << 3}
        self.dead = False
        self.closed = False

    def read(self, reg):
        if self.dead:
            raise OSError("no answer")
        return self.regs[reg]

    def write(self, reg, value):
        self.regs[reg] = value

    def close(self):
        self.closed = True


class Decode(unittest.TestCase):
    def test_current_and_volts(self):
        ma, volts = S.decode(1234, 3000 << 3)      # 12.34 mV over 0.1 ohm; 3000 x 4 mV
        self.assertAlmostEqual(ma, 123.4)
        self.assertAlmostEqual(volts, 12.0)

    def test_negative_shunt(self):
        self.assertAlmostEqual(S.decode(0x10000 - 500, 0)[0], -50.0)


class Reading(unittest.TestCase):
    def setUp(self):
        self.t = 100.0
        self.bus = FakeBus()
        self.sensor = S.SpoolCurrent(open_bus=lambda: self.bus, clock=lambda: self.t)

    def test_sets_up_then_reads(self):
        self.assertTrue(self.sensor.poll())
        self.assertEqual(self.bus.regs[S.REG_CONFIG], S.CONFIG)
        self.assertEqual(self.sensor.latest(), (None, None))     # nothing averaged yet
        self.assertTrue(self.sensor.poll())
        self.assertAlmostEqual(self.sensor.latest()[0], 123.4)

    def test_old_reading_is_dropped(self):
        self.sensor.poll()
        self.sensor.poll()
        self.t += S.STALE_S + 0.1
        self.assertEqual(self.sensor.latest(), (None, None))

    def test_sample_carries_the_time_it_was_read(self):
        self.assertIsNone(self.sensor.sample())
        self.sensor.poll()
        self.sensor.poll()
        read_at = self.t
        self.t += 1.0
        self.assertEqual(self.sensor.sample()[1], read_at)
        self.t += S.STALE_S
        self.assertIsNone(self.sensor.sample())

    def test_dead_sensor_then_back(self):
        self.bus.dead = True
        with self.assertLogs("fred-core.current", "WARNING"):
            self.assertFalse(self.sensor.poll())
        self.assertTrue(self.bus.closed)
        self.assertFalse(self.sensor.poll())
        self.bus.dead = False
        self.sensor.poll()
        self.sensor.poll()
        self.assertAlmostEqual(self.sensor.latest()[0], 123.4)

    def test_reaches_telemetry(self):
        self.sensor.poll()
        self.sensor.poll()
        core = Core("test-pi", FakeHardware(), lambda *a: None, clock=lambda: self.t, current=self.sensor)
        t = core.telemetry()
        self.assertEqual((t["spool_ma"], t["spool_bus_v"]), (123.4, 12.0))

    def test_no_sensor(self):
        t = Core("test-pi", FakeHardware(), lambda *a: None, clock=lambda: self.t).telemetry()
        self.assertEqual((t["spool_ma"], t["spool_bus_v"]), (None, None))


if __name__ == "__main__":
    unittest.main()
