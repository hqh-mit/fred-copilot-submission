"""The INA219 current sensor for the spool motor (I2C bus 1, address 0x40; docs/WIRING.md). It drives nothing.

It reads on its own thread, so a slow or stuck I2C bus can never delay the temperature loop. The spool motor is
switched by 1 kHz PWM, so the sensor is set to average 128 samples for each reading.

mA assumes the breakout's usual 0.1 ohm resistor. Not yet checked against a meter.
"""
from __future__ import annotations

import fcntl
import logging
import math
import os
import threading
import time

log = logging.getLogger("fred-core.current")

I2C_BUS = "/dev/i2c-1"
I2C_SLAVE = 0x0703              # ioctl: which address this file handle talks to
ADDRESS = 0x40
REG_CONFIG, REG_SHUNT, REG_BUS = 0x00, 0x01, 0x02
CONFIG = 0x3FFF                 # 32 V bus, +-320 mV shunt, 128-sample averaging on both, continuous
SHUNT_OHM = 0.1
PERIOD_S = 0.25
RETRY_S = 5.0                   # after a failed read
STALE_S = 2.0                   # an older reading is not shown


def decode(shunt_raw: int, bus_raw: int) -> tuple[float, float]:
    """(mA, volts) from the shunt register (signed, 10 uV a step) and the bus register (4 mV a step, from bit 3)."""
    signed = shunt_raw - 0x10000 if shunt_raw & 0x8000 else shunt_raw
    return signed * 0.01 / SHUNT_OHM, (bus_raw >> 3) * 0.004


class LinuxI2C:
    """Two-byte register reads and writes through the kernel's I2C device: no extra library."""

    def __init__(self, path: str = I2C_BUS, address: int = ADDRESS):
        self.fd = os.open(path, os.O_RDWR)
        try:
            fcntl.ioctl(self.fd, I2C_SLAVE, address)
        except OSError:
            os.close(self.fd)
            raise

    def read(self, reg: int) -> int:
        os.write(self.fd, bytes([reg]))
        return int.from_bytes(os.read(self.fd, 2), "big")

    def write(self, reg: int, value: int) -> None:
        os.write(self.fd, bytes([reg]) + value.to_bytes(2, "big"))

    def close(self) -> None:
        os.close(self.fd)


class SpoolCurrent:
    """The latest reading from the sensor. latest() never blocks and never raises."""

    def __init__(self, open_bus=LinuxI2C, clock=time.monotonic):
        self._open_bus = open_bus
        self._clock = clock
        self._bus = None
        self._latest = (None, None, -math.inf)     # (mA, volts, when): swapped whole
        self._stop = threading.Event()
        self._failing = False

    def poll(self) -> bool:
        """One reading. False when the sensor couldn't be reached."""
        try:
            if self._bus is None:
                self._bus = self._open_bus()
            if self._bus.read(REG_CONFIG) != CONFIG:       # first time, or the sensor lost power
                self._bus.write(REG_CONFIG, CONFIG)
                return True                                # its first averaged reading is not ready yet
            ma, volts = decode(self._bus.read(REG_SHUNT), self._bus.read(REG_BUS))
        except OSError as e:
            if not self._failing:
                log.warning("current sensor not answering: %s", e)
            self._failing = True
            self._drop()
            return False
        self._failing = False
        self._latest = (ma, volts, self._clock())
        return True

    def latest(self) -> tuple[float | None, float | None]:
        ma, volts, at = self._latest
        return (ma, volts) if self._clock() - at <= STALE_S else (None, None)

    def sample(self) -> tuple[float, float] | None:
        """(mA, when it was read), or None if stale. The time lets the jam stop count separate readings."""
        ma, _volts, at = self._latest
        return (ma, at) if self._clock() - at <= STALE_S else None

    def _drop(self) -> None:
        bus, self._bus = self._bus, None
        if bus is not None:
            try:
                bus.close()
            except OSError:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(PERIOD_S if self.poll() else RETRY_S)
        self._drop()

    def start(self) -> None:
        threading.Thread(target=self._run, name="spool-current", daemon=True).start()

    def close(self) -> None:
        self._stop.set()
