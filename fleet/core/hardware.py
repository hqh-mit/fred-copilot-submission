"""The machine behind fred-core: RealHardware (the FrED Pi's pins, ADC and encoder) and FakeHardware (a heater
model for tests). Both follow fleet.core.api.Hardware.

RealHardware imports RPi.GPIO, Blinka and spidev only when it is constructed, so this module imports anywhere.
Wiring is the stock app's (fred-device/extruder.py, fan.py, spooler.py); the only change is that every output
starts LOW at 0% before anything else happens, and every input is clamped.
"""
from __future__ import annotations

import importlib
import logging
import math
import threading
import time

from fleet import common as C

log = logging.getLogger("fred-core.hardware")

# ---------------------------------------------------------------- stock wiring (BCM numbers)
PIN_HEATER = 6          # extruder.py Extruder.HEATER_PIN, PWM 1 Hz
PIN_FAN = 13            # fan.py Fan.PIN, PWM 1000 Hz
PIN_SPOOL = 5           # spooler.py Spooler.PWM_PIN, PWM 1000 Hz
PIN_STEP = 20           # extruder.py stepper STEP
PIN_DIR = 16
DIR_FORWARD = 0         # DIR level while extruding. Stock drives HIGH; Hung flipped all four FrEDs on 8 Dec.
PIN_M0, PIN_M1, PIN_M2 = 17, 27, 22
PIN_ENC_SS = 1          # spooler.py SLAVE_SELECT_ENC: manual chip select for the LS7366R

HEATER_HZ = 1
FAN_HZ = 1000
SPOOL_HZ = 1000
STEPS_PER_REV = 200
PULSES_PER_REV = 4704   # spooler.py PULSES_PER_REVOLUTION
ENCODER_SPI_HZ = 50_000

# Every pin we drive. all_off() drives all of these LOW (the encoder select is idle HIGH and is not a power pin).
OUTPUT_PINS = (PIN_HEATER, PIN_FAN, PIN_SPOOL, PIN_STEP, PIN_DIR, PIN_M0, PIN_M1, PIN_M2)

LIMITS = {"heater": (0.0, 100.0), "fan": (0.0, 100.0), "spool": (0.0, 100.0), "extruder": (0.0, 20.0)}


def clamp(name: str, value) -> float:
    """Clamp an output request to its range. NaN means "don't know", so it becomes the safe low end."""
    lo, hi = LIMITS[name]
    v = float(value)
    if math.isnan(v):
        return lo
    return min(hi, max(lo, v))


# ---------------------------------------------------------------- the real Pi
class RealHardware:
    """The FrED Pi's heater, fan, spool motor, stepper, thermistor ADC, spool encoder and start button.

    One lock serialises the ADC and the encoder: in the stock wiring both sit on SPI0 and share CE0/GPIO8.
    Pass spi_lock if anything else in the process touches that bus.
    """

    def __init__(self, spi_lock: threading.Lock | None = None):
        try:
            GPIO = importlib.import_module("RPi.GPIO")
        except ImportError as e:
            raise RuntimeError("RealHardware needs RPi.GPIO: run it on a FrED Pi inside the FrED venv. "
                               "Tests use FakeHardware.") from e
        self._gpio = GPIO
        self._lock = spi_lock or threading.Lock()
        self._heater_pwm = self._fan_pwm = self._spool_pwm = self._step_pwm = None
        self._spi = self._cs = self._busio_spi = self._chan = None
        self._step_running = False
        self._rpm = 0.0
        self._dir = DIR_FORWARD
        self._closed = False

        # 1. Start safe: every output LOW and every PWM at 0% before anything else (Blinka included).
        GPIO.setwarnings(False)
        GPIO.setmode(GPIO.BCM)
        for pin in OUTPUT_PINS:
            GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(PIN_ENC_SS, GPIO.OUT, initial=GPIO.HIGH)   # HIGH = encoder not selected
        self._heater_pwm = GPIO.PWM(PIN_HEATER, HEATER_HZ)
        self._heater_pwm.start(0)
        self._fan_pwm = GPIO.PWM(PIN_FAN, FAN_HZ)
        self._fan_pwm.start(0)
        self._spool_pwm = GPIO.PWM(PIN_SPOOL, SPOOL_HZ)
        self._spool_pwm.start(0)
        self._step_pwm = GPIO.PWM(PIN_STEP, 1)                # not started: stepper stopped
        # Full steps = M0..M2 LOW (already LOW).
        GPIO.output(PIN_DIR, DIR_FORWARD)

        # 2. Sensors. If they fail, leave the outputs LOW (no GPIO.cleanup, which would let the pins float).
        try:
            self._open_adc()
            self._open_encoder()
        except Exception as e:
            self.all_off()
            raise RuntimeError(f"FrED sensors did not start: {e}") from e

    def _open_adc(self) -> None:
        """MCP3008 CH0 via Blinka, CS on D8, as extruder.py Thermistor."""
        board = importlib.import_module("board")
        busio = importlib.import_module("busio")
        digitalio = importlib.import_module("digitalio")
        MCP = importlib.import_module("adafruit_mcp3xxx.mcp3008")
        AnalogIn = importlib.import_module("adafruit_mcp3xxx.analog_in").AnalogIn
        with self._lock:
            self._busio_spi = busio.SPI(clock=board.SCK, MISO=board.MISO, MOSI=board.MOSI)
            self._cs = digitalio.DigitalInOut(board.D8)
            self._chan = AnalogIn(MCP.MCP3008(self._busio_spi, self._cs), MCP.P0)

    def _open_encoder(self) -> None:
        """LS7366R on spidev(0, 0) at 50 kHz with a manual select on GPIO1, as spooler.py initialize_encoder."""
        spidev = importlib.import_module("spidev")
        with self._lock:
            self._spi = spidev.SpiDev()
            self._spi.open(0, 0)
            self._spi.max_speed_hz = ENCODER_SPI_HZ
            self._encoder_xfer([0x88, 0x03])                    # MDR0: x4 quadrature, free-running
            self._encoder_xfer([0x98, 0x00, 0x00, 0x00, 0x00])  # DTR = 0
            time.sleep(0.0001)
            self._encoder_xfer([0xE0])                          # CNTR = DTR (clear the count)

    def _encoder_xfer(self, data: list[int]) -> None:
        GPIO = self._gpio
        GPIO.output(PIN_ENC_SS, GPIO.LOW)
        try:
            self._spi.xfer2(list(data))
        finally:
            GPIO.output(PIN_ENC_SS, GPIO.HIGH)

    # --- inputs
    def read_volts(self) -> float:
        """MCP3008 CH0 volts. Raises (OSError or similar) if the SPI read fails."""
        with self._lock:
            return float(self._chan.voltage)

    def read_encoder(self) -> int:
        """Spool encoder count, 32 bits, as spooler.py read_encoder (0x60 then four single-byte reads)."""
        GPIO = self._gpio
        with self._lock:
            GPIO.output(PIN_ENC_SS, GPIO.LOW)
            try:
                self._spi.xfer2([0x60])
                b = [self._spi.xfer2([0x00])[0] for _ in range(4)]
            finally:
                GPIO.output(PIN_ENC_SS, GPIO.HIGH)
        return (b[0] << 24) | (b[1] << 16) | (b[2] << 8) | b[3]

    # --- outputs
    def set_heater(self, duty_pct: float) -> None:
        self._heater_pwm.ChangeDutyCycle(clamp("heater", duty_pct))

    def set_fan(self, duty_pct: float) -> None:
        self._fan_pwm.ChangeDutyCycle(clamp("fan", duty_pct))

    def set_spool(self, duty_pct: float) -> None:
        self._spool_pwm.ChangeDutyCycle(clamp("spool", duty_pct))

    def set_extruder_flipped(self, flipped: bool) -> None:
        """Which way the next start turns. Touches no pin now."""
        self._dir = 1 - DIR_FORWARD if flipped else DIR_FORWARD

    def set_extruder(self, rpm: float) -> None:
        """Stepper as stock StepperMotor.set_speed: square wave at rpm*200/60 Hz, 50% duty; 0 rpm stops it."""
        rpm = clamp("extruder", rpm)
        if rpm == self._rpm and (rpm > 0) == self._step_running:
            return
        if rpm > 0.0:
            self._step_pwm.ChangeFrequency(rpm * STEPS_PER_REV / 60.0)
            if not self._step_running:
                self._gpio.output(PIN_DIR, self._dir)
                self._step_pwm.start(50)
                self._step_running = True
            else:
                self._step_pwm.ChangeDutyCycle(50)
        else:
            self._step_pwm.stop()
            self._step_running = False
        self._rpm = rpm

    def all_off(self) -> None:
        """Heater first, then the motors; then every output pin LOW. Each step on its own, so this never raises."""
        steps = [("heater", lambda: self._heater_pwm.ChangeDutyCycle(0)),
                 ("fan", lambda: self._fan_pwm.ChangeDutyCycle(0)),
                 ("spool", lambda: self._spool_pwm.ChangeDutyCycle(0)),
                 ("extruder", self._step_pwm.stop if self._step_pwm else None)]
        for name, fn in steps:
            try:
                if fn is not None:
                    fn()
            except Exception:
                log.exception("all_off: %s PWM", name)
        self._step_running = False
        self._rpm = 0.0
        for pin in OUTPUT_PINS:
            try:
                self._gpio.output(pin, self._gpio.LOW)
            except Exception:
                log.exception("all_off: GPIO%d LOW", pin)

    def close(self) -> None:
        """All off, then release the SPI devices. Safe to call twice.
        No GPIO.cleanup(): it turns the pins into inputs, which float, and a floating heater gate may turn on.
        The pins stay outputs driven LOW (all_off), and the service's ExecStopPost drives them LOW again."""
        if self._closed:
            return
        self._closed = True
        self.all_off()
        for obj, how in ((self._spi, "close"), (self._cs, "deinit"), (self._busio_spi, "deinit")):
            try:
                if obj is not None:
                    getattr(obj, how)()
            except Exception:
                log.exception("close: %s", how)


# ---------------------------------------------------------------- the fake, for tests
HEATER_GAIN_C_PER_PCT = 6.71   # steady-state rise above ambient per % duty (sim/ heater fit)
HEATER_TAU_S = 842.0           # first-order time constant (sim/ heater fit)
SPOOL_RPM_PER_PCT = 0.6        # fake spool speed per % duty (a guess; stock runs the spool open loop)


def volts_for_c(temp_c: float) -> float:
    """Inverse of fleet.common.thermistor_c: the CH0 volts the divider gives at temp_c."""
    r = C.R_REF_OHM * math.exp(C.BETA_K * (1.0 / (temp_c + 273.15) - 1.0 / C.T_REF_K))
    return C.V_SUPPLY * C.R_FIXED_OHM / (r + C.R_FIXED_OHM)


class FakeHardware:
    """A FrED without the FrED. Time moves only when a test calls advance(dt).

    Heater: dT/dt = (ambient + 6.71 * duty - T) / 842 s, solved exactly per step; `speedup` multiplies time
    for the heater only. Faults: inject("open" | "short" | "spi" | "stuck_heater"), force_temp(c), clear_faults().
    Every output change is appended to .log as (time, name, value).
    """

    FAULTS = ("open", "short", "spi", "stuck_heater")

    def __init__(self, ambient_c: float = 22.0, clock=None, speedup: float = 1.0, stuck_heater_pct: float = 100.0):
        self.ambient_c = ambient_c
        self.temp_c = ambient_c          # model temperature; tests may set it to write a starting state
        self.speedup = speedup
        self.stuck_heater_pct = stuck_heater_pct
        self.t = 0.0                     # simulated seconds since construction
        self._clock = clock
        self.log: list[tuple[float, str, float]] = []
        self.all_off_calls = 0
        self.extruder_flipped = False
        self.closed = False
        self.faults: set[str] = set()
        self.forced_c: float | None = None
        self.encoder_count = 0           # tests may set it, e.g. near 2**32 to check the wrap
        self._enc_frac = 0.0
        self._out = {"heater": 0.0, "fan": 0.0, "spool": 0.0, "extruder": 0.0}

    # --- time and physics
    def now(self) -> float:
        return self._clock() if self._clock else self.t

    @property
    def heater_actual(self) -> float:
        """Duty the heater really gets: the command, or stuck_heater_pct while the stuck-on fault is in."""
        return self.stuck_heater_pct if "stuck_heater" in self.faults else self._out["heater"]

    @property
    def steady_c(self) -> float:
        return self.ambient_c + HEATER_GAIN_C_PER_PCT * self.heater_actual

    def advance(self, dt: float) -> None:
        """Move simulated time on by dt seconds: heat the model and turn the spool."""
        if dt <= 0:
            return
        self.t += dt
        k = 1.0 - math.exp(-dt * self.speedup / HEATER_TAU_S)
        self.temp_c += (self.steady_c - self.temp_c) * k
        pulses = self._out["spool"] * SPOOL_RPM_PER_PCT / 60.0 * PULSES_PER_REV * dt + self._enc_frac
        whole = math.floor(pulses + 1e-9)    # so float rounding in many small steps never loses a pulse
        self._enc_frac = pulses - whole
        self.encoder_count = (self.encoder_count + whole) & 0xFFFFFFFF

    # --- faults
    def inject(self, fault: str) -> None:
        if fault not in self.FAULTS:
            raise ValueError(f"unknown fault {fault!r}; one of {self.FAULTS}")
        self.faults.add(fault)

    def clear_faults(self) -> None:
        self.faults.clear()
        self.forced_c = None

    def force_temp(self, temp_c: float | None) -> None:
        """Make the thermistor read temp_c whatever the model says (None to stop)."""
        self.forced_c = temp_c

    # --- inputs
    def read_volts(self) -> float:
        if "spi" in self.faults:
            raise OSError("fake SPI failure")
        if "open" in self.faults:
            return 0.0
        if "short" in self.faults:
            return C.V_SUPPLY
        return volts_for_c(self.forced_c if self.forced_c is not None else self.temp_c)

    def read_encoder(self) -> int:
        if "spi" in self.faults:
            raise OSError("fake SPI failure")
        return self.encoder_count

    # --- outputs
    def _set(self, name: str, value) -> None:
        v = clamp(name, value)
        if v != self._out[name]:
            self._out[name] = v
            self.log.append((self.now(), name, v))

    def set_heater(self, duty_pct: float) -> None:
        self._set("heater", duty_pct)

    def set_fan(self, duty_pct: float) -> None:
        self._set("fan", duty_pct)

    def set_spool(self, duty_pct: float) -> None:
        self._set("spool", duty_pct)

    def set_extruder(self, rpm: float) -> None:
        self._set("extruder", rpm)

    def set_extruder_flipped(self, flipped: bool) -> None:
        self.extruder_flipped = bool(flipped)

    def all_off(self) -> None:
        self.all_off_calls += 1
        for name in self._out:
            self._set(name, 0.0)

    def close(self) -> None:
        self.all_off()
        self.closed = True

    @property
    def heater(self) -> float:
        return self._out["heater"]

    @property
    def fan(self) -> float:
        return self._out["fan"]

    @property
    def spool(self) -> float:
        return self._out["spool"]

    @property
    def extruder(self) -> float:
        return self._out["extruder"]

    @property
    def outputs(self) -> dict:
        return dict(self._out)
