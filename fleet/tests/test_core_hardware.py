"""Tests for fleet/core/hardware.py. No hardware: FakeHardware is tested directly, and RealHardware is checked
for import-safety and, against fake RPi/Blinka/spidev modules, for its start-safe order and all_off."""
import importlib.util
import math
import subprocess
import sys
import types
import unittest
from unittest import mock

from fleet import common as C
from fleet.core import hardware as H
from fleet.core.hardware import FakeHardware, RealHardware


class Clamping(unittest.TestCase):
    def test_every_output_is_clamped(self):
        hw = FakeHardware()
        hw.set_heater(150); hw.set_fan(-5); hw.set_spool(1e9); hw.set_extruder(99)
        self.assertEqual(hw.outputs, {"heater": 100.0, "fan": 0.0, "spool": 100.0, "extruder": 20.0})
        hw.set_heater(-1); hw.set_extruder(-3)
        self.assertEqual((hw.heater, hw.extruder), (0.0, 0.0))

    def test_nan_becomes_off(self):
        hw = FakeHardware()
        hw.set_heater(50)
        hw.set_heater(float("nan"))
        self.assertEqual(hw.heater, 0.0)

    def test_log_records_changes_only(self):
        hw = FakeHardware()
        hw.set_fan(30); hw.set_fan(30); hw.advance(2); hw.set_fan(40)
        self.assertEqual(hw.log, [(0.0, "fan", 30.0), (2.0, "fan", 40.0)])

    def test_log_uses_injected_clock(self):
        hw = FakeHardware(clock=lambda: 1234.5)
        hw.set_spool(10)
        self.assertEqual(hw.log, [(1234.5, "spool", 10.0)])


class AllOff(unittest.TestCase):
    def _run_all(self, hw):
        hw.set_heater(80); hw.set_fan(50); hw.set_spool(30); hw.set_extruder(5)

    def test_zeroes_everything(self):
        hw = FakeHardware()
        self._run_all(hw)
        hw.all_off()
        self.assertEqual(hw.outputs, {"heater": 0.0, "fan": 0.0, "spool": 0.0, "extruder": 0.0})
        self.assertEqual(hw.all_off_calls, 1)

    def test_zeroes_everything_after_each_fault(self):
        for fault in FakeHardware.FAULTS:
            with self.subTest(fault=fault):
                hw = FakeHardware()
                self._run_all(hw)
                hw.inject(fault)
                hw.all_off()
                self.assertEqual(set(hw.outputs.values()), {0.0})

    def test_close_turns_off(self):
        hw = FakeHardware()
        self._run_all(hw)
        hw.close()
        self.assertTrue(hw.closed)
        self.assertEqual(hw.heater, 0.0)
        self.assertEqual(hw.all_off_calls, 1)


class ThermalModel(unittest.TestCase):
    def test_heats_to_steady_state(self):
        hw = FakeHardware(ambient_c=22.0)
        hw.set_heater(10)
        hw.advance(10 * H.HEATER_TAU_S)
        self.assertAlmostEqual(hw.temp_c, 22.0 + 67.1, delta=0.01)

    def test_one_time_constant_is_63_percent(self):
        hw = FakeHardware(ambient_c=20.0)
        hw.set_heater(10)
        hw.advance(H.HEATER_TAU_S)
        self.assertAlmostEqual(hw.temp_c - 20.0, 67.1 * (1 - math.exp(-1)), places=6)

    def test_step_size_does_not_matter(self):
        a, b = FakeHardware(), FakeHardware()
        a.set_heater(12); b.set_heater(12)
        a.advance(100.0)
        for _ in range(1000):
            b.advance(0.1)
        self.assertAlmostEqual(a.temp_c, b.temp_c, places=6)

    def test_speedup_and_cooling(self):
        hw = FakeHardware(speedup=100.0)
        hw.set_heater(12)
        hw.advance(50)                       # 5000 model seconds: ~6 time constants
        self.assertAlmostEqual(hw.temp_c, 22.0 + 6.71 * 12, delta=0.3)
        hw.all_off()
        hw.advance(50)
        self.assertAlmostEqual(hw.temp_c, 22.0, delta=0.3)


class Volts(unittest.TestCase):
    def test_round_trip(self):
        hw = FakeHardware()
        for t in (0.0, 22.0, 65.0, 95.0, 150.0, 200.0):
            hw.temp_c = t
            self.assertAlmostEqual(C.thermistor_c(hw.read_volts()), t, places=6)

    def test_volts_in_range(self):
        v = H.volts_for_c(22.0)
        self.assertTrue(0.0001 < v < C.V_SUPPLY)
        self.assertLess(v, H.volts_for_c(95.0))   # hotter -> lower resistance -> higher volts


class Faults(unittest.TestCase):
    def test_open_and_short(self):
        hw = FakeHardware()
        hw.inject("open")
        self.assertEqual(hw.read_volts(), 0.0)
        self.assertIsNone(C.thermistor_c(hw.read_volts()))
        hw.clear_faults(); hw.inject("short")
        self.assertEqual(hw.read_volts(), 3.3)
        self.assertIsNone(C.thermistor_c(hw.read_volts()))
        hw.clear_faults()
        self.assertAlmostEqual(C.thermistor_c(hw.read_volts()), 22.0, places=6)

    def test_spi_failure_raises_oserror(self):
        hw = FakeHardware()
        hw.inject("spi")
        self.assertRaises(OSError, hw.read_volts)
        self.assertRaises(OSError, hw.read_encoder)

    def test_stuck_heater_keeps_heating(self):
        hw = FakeHardware(speedup=100.0)
        hw.inject("stuck_heater")
        hw.set_heater(0)
        hw.all_off()
        self.assertEqual(hw.heater, 0.0)                 # the command is off...
        self.assertEqual(hw.heater_actual, 100.0)        # ...but the heater is not
        hw.advance(10)
        self.assertGreater(hw.temp_c, 150.0)

    def test_forced_temperature(self):
        hw = FakeHardware()
        hw.force_temp(170.0)
        self.assertAlmostEqual(C.thermistor_c(hw.read_volts()), 170.0, places=6)
        self.assertEqual(hw.temp_c, 22.0)               # the model is untouched
        hw.force_temp(None)
        self.assertAlmostEqual(C.thermistor_c(hw.read_volts()), 22.0, places=6)

    def test_unknown_fault(self):
        self.assertRaises(ValueError, FakeHardware().inject, "gremlins")


class Encoder(unittest.TestCase):
    def test_counts_follow_spool_duty(self):
        hw = FakeHardware()
        hw.advance(10)
        self.assertEqual(hw.read_encoder(), 0)
        hw.set_spool(50)                      # 30 rpm = 0.5 rev/s
        hw.advance(2.0)
        self.assertEqual(hw.read_encoder(), H.PULSES_PER_REV)

    def test_fractional_pulses_accumulate(self):
        hw = FakeHardware()
        hw.set_spool(50)
        for _ in range(200):
            hw.advance(0.01)
        self.assertEqual(hw.read_encoder(), H.PULSES_PER_REV)

    def test_wraps_at_2_to_32(self):
        hw = FakeHardware()
        hw.encoder_count = 2**32 - 100
        hw.set_spool(50)
        hw.advance(1.0)                       # +2352 pulses
        self.assertEqual(hw.read_encoder(), 2352 - 100)
        # a consumer's wrap-safe delta
        self.assertEqual((hw.read_encoder() - (2**32 - 100)) & 0xFFFFFFFF, 2352)


# ---------------------------------------------------------------- RealHardware without a Pi
class FakeGPIO(types.ModuleType):
    """Just enough RPi.GPIO to record what RealHardware does, in order."""
    BCM, OUT, IN, LOW, HIGH, PUD_UP = "BCM", "OUT", "IN", 0, 1, "PUD_UP"

    def __init__(self):
        super().__init__("RPi.GPIO")
        self.calls = []
        self.levels = {}
        self.fail_pwm = set()

    def setwarnings(self, flag): self.calls.append(("setwarnings", flag))
    def setmode(self, mode): self.calls.append(("setmode", mode))

    def setup(self, pin, mode, initial=None, pull_up_down=None):
        self.calls.append(("setup", pin, mode, initial))
        if initial is not None:
            self.levels[pin] = initial

    def output(self, pin, level):
        self.calls.append(("output", pin, level))
        self.levels[pin] = level

    def input(self, pin): return self.levels.get(pin, 1)
    def cleanup(self): self.calls.append(("cleanup",))

    def PWM(self, pin, hz):
        gpio = self

        class P:
            def start(self, d): gpio.calls.append(("pwm_start", pin, d))
            def stop(self): gpio.calls.append(("pwm_stop", pin))
            def ChangeFrequency(self, f): gpio.calls.append(("pwm_freq", pin, f))

            def ChangeDutyCycle(self, d):
                if pin in gpio.fail_pwm:
                    raise RuntimeError("broken PWM")
                gpio.calls.append(("pwm_duty", pin, d))
        gpio.calls.append(("pwm_new", pin, hz))
        return P()


def fake_pi_modules(gpio, volts=1.5, encoder_bytes=(0, 0, 0x12, 0x60)):
    """sys.modules entries standing in for RPi.GPIO, Blinka, the MCP3008 driver and spidev."""
    rpi = types.ModuleType("RPi"); rpi.GPIO = gpio
    board = types.ModuleType("board")
    board.SCK = board.MISO = board.MOSI = board.D8 = object()
    busio = types.ModuleType("busio")
    busio.SPI = lambda **kw: mock.MagicMock()
    digitalio = types.ModuleType("digitalio")
    digitalio.DigitalInOut = lambda pin: (gpio.calls.append(("blinka_cs",)), mock.MagicMock())[1]
    mcp = types.ModuleType("adafruit_mcp3xxx.mcp3008")
    mcp.MCP3008 = lambda spi, cs: object(); mcp.P0 = 0
    ain = types.ModuleType("adafruit_mcp3xxx.analog_in")
    ain.AnalogIn = lambda m, ch: types.SimpleNamespace(voltage=volts)
    spidev = types.ModuleType("spidev")
    spi = mock.MagicMock()
    replies = iter([[b] for b in encoder_bytes])
    spi.xfer2.side_effect = lambda data: next(replies) if data == [0x00] else [0] * len(data)
    spidev.SpiDev = lambda: spi
    return {"RPi": rpi, "RPi.GPIO": gpio, "board": board, "busio": busio, "digitalio": digitalio,
            "adafruit_mcp3xxx": types.ModuleType("adafruit_mcp3xxx"), "adafruit_mcp3xxx.mcp3008": mcp,
            "adafruit_mcp3xxx.analog_in": ain, "spidev": spidev}, spi


class RealHardwareWithoutPi(unittest.TestCase):
    @unittest.skipIf(importlib.util.find_spec("RPi") is not None, "RPi.GPIO is installed here")
    def test_clear_error_without_rpi(self):
        with self.assertRaises(RuntimeError) as cm:
            RealHardware()
        self.assertIn("RPi.GPIO", str(cm.exception))

    def test_module_has_no_hardware_imports(self):
        code = ("import sys, fleet.core.hardware; "
                "print([m for m in ('RPi', 'board', 'busio', 'digitalio', 'spidev') if m in sys.modules])")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "[]")

    def _make(self):
        gpio = FakeGPIO()
        mods, spi = fake_pi_modules(gpio)
        with mock.patch.dict(sys.modules, mods):
            hw = RealHardware()
        return hw, gpio, spi

    def test_outputs_low_before_anything_else(self):
        hw, gpio, _ = self._make()
        first_pwm = next(i for i, c in enumerate(gpio.calls) if c[0].startswith("pwm"))
        first_blinka = gpio.calls.index(("blinka_cs",))
        setups = [c for c in gpio.calls[:first_pwm] if c[0] == "setup"]
        for pin in H.OUTPUT_PINS:
            self.assertIn(("setup", pin, "OUT", 0), setups)
        self.assertLess(first_pwm, first_blinka)
        starts = [c for c in gpio.calls if c[0] == "pwm_start"]
        self.assertEqual(starts, [("pwm_start", 6, 0), ("pwm_start", 13, 0), ("pwm_start", 5, 0)])
        self.assertIn(("pwm_new", 6, 1), gpio.calls)
        self.assertIn(("pwm_new", 13, 1000), gpio.calls)
        self.assertIn(("pwm_new", 5, 1000), gpio.calls)

    def test_clamp_stepper_and_reads(self):
        hw, gpio, spi = self._make()
        hw.set_heater(250)
        self.assertEqual(gpio.calls[-1], ("pwm_duty", 6, 100.0))
        hw.set_extruder(30)                                   # clamped to 20 rpm -> 66.7 Hz
        self.assertEqual(gpio.calls[-3:], [("pwm_freq", 20, 20 * 200 / 60), ("output", H.PIN_DIR, 0),
                                           ("pwm_start", 20, 50)])
        hw.set_extruder(0)
        self.assertEqual(gpio.calls[-1], ("pwm_stop", 20))
        before = len(gpio.calls)
        hw.set_extruder_flipped(True)
        self.assertEqual(len(gpio.calls), before)             # choosing a direction touches no pin
        hw.set_extruder(5)
        self.assertIn(("output", H.PIN_DIR, 1), gpio.calls[before:])
        hw.set_extruder(0)
        self.assertEqual(hw.read_volts(), 1.5)
        self.assertEqual(hw.read_encoder(), 0x1260)
        self.assertEqual(gpio.levels[H.PIN_ENC_SS], 1)        # deselected again after the read

    def test_all_off_survives_a_broken_pwm(self):
        hw, gpio, _ = self._make()
        hw.set_fan(60); hw.set_extruder(5)
        gpio.fail_pwm.add(6)                                  # the heater PWM raises
        with self.assertLogs("fred-core.hardware", "ERROR"):
            hw.all_off()
        self.assertIn(("pwm_duty", 13, 0), gpio.calls)
        self.assertIn(("pwm_stop", 20), gpio.calls)
        for pin in H.OUTPUT_PINS:
            self.assertEqual(gpio.levels[pin], 0, pin)
        with self.assertLogs("fred-core.hardware", "ERROR"):
            hw.close()
        self.assertNotIn(("cleanup",), gpio.calls)

    def test_close_leaves_outputs_driven_low(self):
        # GPIO.cleanup() would turn the pins into floating inputs: a floating heater gate may turn on.
        hw, gpio, spi = self._make()
        hw.set_heater(80); hw.set_fan(60); hw.set_spool(40); hw.set_extruder(5)
        hw.close()
        hw.close()                                            # twice is fine
        self.assertNotIn(("cleanup",), gpio.calls)
        for pin in H.OUTPUT_PINS:
            self.assertEqual(gpio.levels[pin], 0, pin)
        for pin in (H.PIN_HEATER, H.PIN_FAN, H.PIN_SPOOL):
            self.assertIn(("pwm_duty", pin, 0), gpio.calls)
        spi.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
