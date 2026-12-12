"""Control maths for fred-core: the heater PID, its input filter, the spool speed from the encoder, and a loop-period
timer. Pure logic: no hardware, no clock, no threads. The caller passes `now` (seconds, monotonic) into every call.
"""
from __future__ import annotations

import math
from collections import deque

from fleet.core.api import CONTROL_PERIOD_S

HEATER_MIN_PCT = 0.0
HEATER_MAX_PCT = 100.0
FILTER_TAU_S = 5 * CONTROL_PERIOD_S       # stock: LowPassFilter(tau=Extruder.SAMPLE_TIME*5)
PULSES_PER_REVOLUTION = 4704              # stock spooler.py: 4 * 12 * 98 encoder counts per spool turn
SPOOL_RPM_MAX = 60.0                      # stock open-loop path clamps the measured rpm to 0..60
MAX_DT_S = 1.0                            # a longer gap between ticks counts as this long (no integral windup)
_WRAP = 1 << 32                           # the LS7366R counter is 32 bits wide


# PID and LowPassFilter are copied from fred-device/controller.py with the same behaviour, so a run under
# fred-core is directly comparable with a run under the stock app. Only the unused moving-average helper
# (which needs the stock Database) is left out. fleet/tests/test_core_guard.py checks they match.
# One change: PID bounds its integral (anti-windup, see update()). Until the bound is reached the sums are the same.
class PID:
    """Discrete PID controller with output limits and derivative on measurement (stock fred-device/controller.py)."""

    def __init__(self, kp, ki, kd, dt, output_limits=(None, None), tau=0.0):
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.dt = dt
        self.min_out, self.max_out = output_limits
        self.tau = tau  # derivative filter time constant
        self.integral = 0.0
        self.prev_measurement = 0.0
        self.d_state = 0.0

    def reset(self):
        self.integral = 0.0
        self.prev_measurement = 0.0
        self.d_state = 0.0

    def update(self, setpoint, measurement, dt, kp, ki, kd) -> float:
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.dt = dt
        error = setpoint - measurement
        p = self.kp * error
        self.integral += error * self.dt
        # Anti-windup (not in stock, whose only limit is the output clamp below). Bound the integral so the
        # integral term alone is at most full heater duty (max_out) either way: ki * |integral| <= max_out.
        # Unbounded, a long cold start (or a thermistor that reads low) builds an integral that keeps the heater
        # on long after the setpoint is reached. Applied with the ki of this call, so a raised ki takes effect at once.
        if self.ki > 0 and self.max_out is not None:
            bound = self.max_out / self.ki
            self.integral = max(-bound, min(bound, self.integral))
        i = self.ki * self.integral
        # Derivative on the measurement, not the error, so a setpoint change doesn't cause a kick.
        d_raw = -(measurement - self.prev_measurement) / self.dt
        if self.tau > 0.0:
            self.d_state += (self.dt / (self.tau + self.dt)) * (d_raw - self.d_state)
            d = self.kd * self.d_state
        else:
            d = self.kd * d_raw
        u = p + i + d
        if self.min_out is not None:
            u = max(self.min_out, u)
        if self.max_out is not None:
            u = min(self.max_out, u)
        self.prev_measurement = measurement
        return u


class LowPassFilter:
    """First-order low-pass filter (stock fred-device/controller.py)."""

    def __init__(self, tau, dt, initial=0.0):
        self.tau = tau
        self.alpha = dt / (tau + dt)
        self.y = initial

    def update(self, x):
        self.y += self.alpha * (x - self.y)
        return self.y

    def update_dynamic(self, x, dt):
        self.alpha = dt / (self.tau + dt)
        self.y += self.alpha * (x - self.y)
        return self.y


def _bad(x) -> bool:
    return x is None or not math.isfinite(x)


class TemperatureLoop:
    """The stock heater loop: low-pass filter the thermistor reading, run the PID on the filtered value, and return
    the heater duty 0..100 %.

    One difference from stock, on purpose: on the first good reading after start or reset() the filter and the
    PID's last measurement are set to that reading. Stock starts both at 0 °C, so for the first second or two the
    filtered temperature reads far too low and the derivative term gets a large kick.
    """

    def __init__(self, period_s: float = CONTROL_PERIOD_S):
        self.period_s = period_s
        self.pid = PID(kp=0.0, ki=0.0, kd=0.0, dt=period_s,
                       output_limits=(HEATER_MIN_PCT, HEATER_MAX_PCT), tau=0.0)
        self.lpf = LowPassFilter(tau=FILTER_TAU_S, dt=period_s)
        self.filtered: float | None = None   # last filtered temperature, None until the first good reading
        self.output = 0.0                    # last heater duty returned
        self._last_now: float | None = None

    def reset(self) -> None:
        """Forget all history. Call when the machine stops or starts, so an old integral can't carry over."""
        self.pid.reset()
        self.lpf.y = 0.0
        self.filtered = None
        self.output = 0.0
        self._last_now = None

    def step(self, now: float, temp_c, setpoint_c: float, kp: float, ki: float, kd: float) -> float:
        """One loop tick. Returns the heater duty 0..100. An unreadable temperature (None, NaN) gives 0 and leaves
        the filter and the integrator untouched."""
        if _bad(temp_c):
            self._last_now = now
            self.output = 0.0
            return 0.0
        if self.filtered is None or self._last_now is None:
            dt = self.period_s
        else:
            dt = now - self._last_now
            if dt <= 0:
                # Called twice for the same instant (or the clock went back): the PID would divide by zero or
                # wind backwards, so repeat the last answer and count from this instant.
                self._last_now = now
                return self.output
            # A stalled loop or a clock jump must not add hours of error to the integral at once.
            dt = min(dt, MAX_DT_S)
        self._last_now = now
        if self.filtered is None:
            self.lpf.y = temp_c
            self.pid.prev_measurement = temp_c
        self.filtered = self.lpf.update_dynamic(temp_c, dt)
        self.output = self.pid.update(setpoint_c, self.filtered, dt, kp, ki, kd)
        return self.output


class SpoolRate:
    """Spool speed in rpm from successive encoder counts, as the stock open-loop path computes it
    (fred-device/spooler.py dc_motor_open_loop_control): positive count change, clamped to 0..60 rpm."""

    def __init__(self):
        self._last: tuple[float, int] | None = None
        self.rpm: float | None = None

    def reset(self) -> None:
        self._last = None
        self.rpm = None

    def update(self, now: float, count: int) -> float | None:
        """Returns rpm, or None on the first call (no earlier count to compare with)."""
        count = int(count) & (_WRAP - 1)
        if self._last is None:
            self._last = (now, count)
            return None
        t0, c0 = self._last
        dt = now - t0
        if dt <= 0:
            return self.rpm
        delta = (count - c0) & (_WRAP - 1)
        if delta >= _WRAP // 2:          # the counter went backwards (or wrapped down past zero)
            delta -= _WRAP
        rpm = delta / PULSES_PER_REVOLUTION * 60.0 / dt
        self.rpm = max(0.0, min(SPOOL_RPM_MAX, rpm))
        self._last = (now, count)
        return self.rpm


class LoopTimer:
    """Records the time between loop ticks so telemetry can report the mean loop period (is core 0 keeping up?)."""

    def __init__(self, keep_s: float = 60.0):
        self.keep_s = keep_s
        self._periods: deque[tuple[float, float]] = deque()   # (tick time, period ending at that tick)
        self._last: float | None = None

    def tick(self, now: float) -> None:
        if self._last is not None and now > self._last:
            self._periods.append((now, now - self._last))
        self._last = now
        while self._periods and self._periods[0][0] < now - self.keep_s:
            self._periods.popleft()

    def mean_period(self, window_s: float = 60.0) -> float | None:
        """Mean period over the last window_s seconds before the latest tick, or None with no data yet."""
        if self._last is None:
            return None
        recent = [p for t, p in self._periods if t >= self._last - window_s]
        return sum(recent) / len(recent) if recent else None
