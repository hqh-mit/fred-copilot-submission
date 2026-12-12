"""The fleet agent's thermistor reading must not leak the SPI device file (fleet/agent/fred_agent.py read_ch0_volts).

Live on 4 Dec 2026 every FrED agent held 1017 open /dev/spidev0.0 files and reported "ADC read failed: Too many open
files": Blinka's SPI.deinit() drops its object but never closes the file Adafruit_PureIO opened with os.open().
These tests stand in fake Blinka modules (no hardware) and check the file is closed after every reading.
"""
import os
import sys
import types
import unittest

from fleet.agent import fred_agent


class FakePureIO:
    """Like Adafruit_PureIO.spi.SPI: opens a file in __init__ and has no close()."""
    def __init__(self):
        self.handle = os.open(os.devnull, os.O_RDWR)


def fake_modules(volts=1.5, fail=False):
    opened = []

    class LinuxSPI:
        def __init__(self):
            self._spi = FakePureIO()
            opened.append(self._spi)

    class SPI:
        def __init__(self, clock=None, MISO=None, MOSI=None):
            self._spi = LinuxSPI()

        def deinit(self):
            self._spi = None            # what Blinka does: drop it, never close it

    class DigitalInOut:
        def __init__(self, pin):
            self.pin = pin

        def deinit(self):
            pass

    class MCP3008:
        def __init__(self, spi, cs):
            if fail:
                raise OSError("SPI went away")

    class AnalogIn:
        def __init__(self, mcp, pin):
            self.voltage = volts

    mods = {
        "board": types.SimpleNamespace(SCK=11, MISO=9, MOSI=10, D8=8),
        "busio": types.SimpleNamespace(SPI=SPI),
        "digitalio": types.SimpleNamespace(DigitalInOut=DigitalInOut),
        "adafruit_mcp3xxx": types.ModuleType("adafruit_mcp3xxx"),
        "adafruit_mcp3xxx.mcp3008": types.SimpleNamespace(MCP3008=MCP3008, P0=0),
        "adafruit_mcp3xxx.analog_in": types.SimpleNamespace(AnalogIn=AnalogIn),
    }
    return mods, opened


def is_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


class AdcFileIsClosed(unittest.TestCase):
    def read(self, **kw):
        mods, opened = fake_modules(**kw)
        saved = {k: sys.modules.get(k) for k in mods}
        sys.modules.update(mods)
        try:
            hw = fred_agent.Hardware.__new__(fred_agent.Hardware)     # no __init__: no GPIO, no files
            try:
                return hw.read_ch0_volts(), opened
            except OSError:
                return None, opened
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def test_reading_closes_the_spi_file(self):
        v, opened = self.read(volts=1.47)
        self.assertAlmostEqual(v, 1.47)
        self.assertEqual(len(opened), 1)
        self.assertFalse(is_open(opened[0].handle) if opened[0].handle >= 0 else False)
        self.assertEqual(opened[0].handle, -1)

    def test_a_failed_reading_closes_it_too(self):
        v, opened = self.read(fail=True)
        self.assertIsNone(v)
        self.assertEqual(opened[0].handle, -1)

    def test_many_readings_hold_no_files(self):
        before = len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else None
        for _ in range(50):
            self.read()
        if before is not None:
            self.assertLessEqual(len(os.listdir("/proc/self/fd")), before + 1)

    def test_close_spi_file_never_raises(self):
        fred_agent.close_spi_file(None)
        fred_agent.close_spi_file(object())
        bad = types.SimpleNamespace(_spi=types.SimpleNamespace(_spi=types.SimpleNamespace(handle=999999)))
        fred_agent.close_spi_file(bad)          # not an open file: ignored


if __name__ == "__main__":
    unittest.main()
