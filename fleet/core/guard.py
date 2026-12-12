"""The local safety guard for fred-core, and the check on setpoints arriving from the hub. Pure logic: `now` is always
passed in, nothing here reads the clock or touches hardware.

The stock FrED app has no over-temperature cutoff. The guard adds one, plus a thermistor-fault trip, a "heater on but
temperature not rising" trip (a loose thermistor), a spool jam trip (motor current too high) and, in the shared/own
modes, a hub-link watchdog. The cutoff and the
clear rule look at a running average, because this thermistor sends single readings that are tens of °C wrong
(hung-pi, 7 Dec: 95, 211.5, 96.5 °C in a row). A trip is latched: outputs stay off until someone clears it, and clearing is
only allowed once the machine has cooled CLEAR_MARGIN_C below the cutoff. The thresholds a person may change on the
host-pi screen are in `Guard.limits` (api.SAFETY).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from fleet.core import safety
from fleet.core.api import (AVERAGE_READS, CLEAR_MARGIN_C, JAM_SETTLE_S, JAM_STEP_PCT, LIMITS,
                            LINKED_MODES, MODES, NO_RISE_BELOW_SP_C, NO_RISE_DUTY_PCT)

# Keys a setpoints message may carry besides the LIMITS keys. They are bookkeeping, not settings.
PASS_KEYS = ("seq", "ts", "user", "mode", "led_hint")

NO_READING_TRIP = "No temperature reading (thermistor open/shorted or ADC error)"
NO_RISE_TRIP = "Heater on but temperature not rising (thermistor loose?)"


def _num(x) -> str:
    return f"{x:g}"


def validate_setpoints(msg, current: dict) -> tuple[dict | None, str | None]:
    """Check a setpoints message from the hub and merge it into a copy of `current`.

    Returns (new_setpoints, None), where new_setpoints holds every key of `current`, the updated LIMITS keys and
    "mode"; or (None, reason) if anything is wrong. One bad value rejects the whole message, so the machine never
    runs on a half-applied change. A message with no LIMITS keys is valid (it is the heartbeat).
    """
    if not isinstance(msg, dict):
        return None, "Setpoints must be a JSON object"
    unknown = sorted(str(k) for k in msg if k not in LIMITS and k not in PASS_KEYS)
    if unknown:
        return None, f"Unknown setting: {', '.join(unknown)}"
    new = dict(current)
    for key, (lo, hi) in LIMITS.items():
        if key not in msg:
            continue
        v = msg[key]
        # bool is a kind of int in Python, so True would otherwise pass as 1.
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None, f"{key} is not a number"
        if not math.isfinite(v):
            return None, f"{key} is not a finite number"
        if not lo <= v <= hi:
            return None, f"{key} {_num(v)} is outside {_num(lo)} to {_num(hi)}"
        new[key] = float(v)
    if "mode" in msg:
        if msg["mode"] not in MODES:
            return None, f"Mode {msg['mode']!r} is not one of {', '.join(MODES)}"
        new["mode"] = msg["mode"]
    elif "mode" not in new:
        new["mode"] = MODES[0]
    return new, None


@dataclass(frozen=True)
class GuardResult:
    outputs_allowed: bool          # False: heater and motors must be off this tick
    trip: str | None               # latched reason, None if not tripped
    link_ok: bool                  # False only in shared/own when the hub's setpoints are missing or too old
    link_age_s: float | None       # seconds since the last setpoints, None if never received
    newly_tripped: bool            # True on the one check that latched the trip
    link_changed: bool             # link_ok differs from the previous check (never True on the first check)


class Guard:
    """Holds the latched trip and decides, every control tick, whether outputs may be on."""

    def __init__(self):
        self.limits = safety.defaults()
        self.trip: str | None = None
        self.bad_reads = 0
        self._recent: deque[float] = deque(maxlen=AVERAGE_READS)   # the last good readings
        self._prev_link_ok: bool | None = None
        self._hot: tuple[float, float] | None = None   # (since, filtered °C then): heater high, no rise seen yet
        self._jam_duty = 0.0                       # spool power the settle time was last counted for
        self._jam_from = 0.0                       # readings before this are start-up surge
        self._jam_since: float | None = None       # time of the first reading in the current run of high ones

    def check(self, now: float, temp_c, mode: str, last_setpoints_rx: float | None, heater_pct: float = 0.0,
              filtered_c=None, setpoint_c=None, spool_pct: float = 0.0, current=None) -> GuardResult:
        """temp_c: latest thermistor reading in °C, None if unreadable. last_setpoints_rx: the `now` at which the
        last valid setpoints message arrived, None if never. heater_pct, filtered_c, setpoint_c: the heater duty
        in force since the last check, the filtered temperature and the temperature setpoint, for the no-rise trip
        (left out, it never fires). spool_pct, current: the spool duty in force and the latest (mA, time read) from
        the current sensor, or None, for the jam trip."""
        newly = False
        if temp_c is None or math.isnan(temp_c) or temp_c == -math.inf:   # +inf still counts as too hot
            self.bad_reads += 1
            if self.bad_reads >= self.limits["sensor_reads"] and self.trip is None:
                self.trip = NO_READING_TRIP
                newly = True
        else:
            self.bad_reads = 0
            self._recent.append(temp_c)
            if self.average >= self.limits["cutoff_c"] and self.trip is None:
                self.trip = (f"Over temperature: {self.average:.1f} °C average "
                             f"(cutoff {_num(self.limits['cutoff_c'])} °C)")
                newly = True
        if self._no_rise(now, heater_pct, filtered_c, setpoint_c) and self.trip is None:
            self.trip = NO_RISE_TRIP
            newly = True
        jam = self._jam(now, spool_pct, current)
        if jam and self.trip is None:
            self.trip = jam
            newly = True

        if last_setpoints_rx is None:
            age = None
        else:
            # A reading taken a moment before the message was stamped gives a tiny negative age; count it as 0.
            age = max(0.0, now - last_setpoints_rx)
        # An unknown mode is treated as linked: fail closed.
        linked = mode in LINKED_MODES or mode not in MODES
        link_ok = (not linked) or (age is not None and age <= self.limits["link_s"])
        changed = self._prev_link_ok is not None and link_ok != self._prev_link_ok
        self._prev_link_ok = link_ok

        return GuardResult(outputs_allowed=self.trip is None and link_ok, trip=self.trip, link_ok=link_ok,
                           link_age_s=age, newly_tripped=newly, link_changed=changed)

    @property
    def average(self) -> float | None:
        """Mean of the last AVERAGE_READS good readings (fewer just after start-up), None before the first."""
        return sum(self._recent) / len(self._recent) if self._recent else None

    def _no_rise(self, now: float, heater_pct, filtered_c, setpoint_c) -> bool:
        """True when the heater has been high for the "no_rise_s" limit and the temperature hasn't risen "no_rise_c",
        still well under the setpoint. Any rise that large starts a new window; low duty, a missing value or
        a temperature near the setpoint ends it."""
        ok = all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
                 for x in (heater_pct, filtered_c, setpoint_c))
        if self.trip is not None or not ok or heater_pct < NO_RISE_DUTY_PCT \
                or filtered_c >= setpoint_c - NO_RISE_BELOW_SP_C:
            self._hot = None
            return False
        if self._hot is None or filtered_c - self._hot[1] >= self.limits["no_rise_c"]:
            self._hot = (now, filtered_c)        # first high-duty check, or it is heating: count again from here
            return False
        return now - self._hot[0] >= self.limits["no_rise_s"]

    def _jam(self, now: float, spool_pct: float, current) -> str | None:
        """The trip reason once separate current readings have stayed at or above the limit for "spool_jam_s"."""
        if spool_pct <= 0:
            self._jam_duty, self._jam_since = 0.0, None
            return None
        if self._jam_duty <= 0 or spool_pct - self._jam_duty >= JAM_STEP_PCT:     # started, or turned up
            self._jam_duty, self._jam_from, self._jam_since = spool_pct, now + JAM_SETTLE_S, None
        else:
            self._jam_duty = min(self._jam_duty, spool_pct)
        limit = self.limits["spool_jam_ma"]
        if not limit or current is None:
            self._jam_since = None
            return None
        ma, at = current
        ma = abs(ma)                                # a sensor wired the other way round still protects
        if at < self._jam_from or ma < limit:
            self._jam_since = None
            return None
        if self._jam_since is None:
            self._jam_since = at
        held, need = at - self._jam_since, self.limits["spool_jam_s"]
        if held < need:
            return None
        return f"Spool jam: {ma:.0f} mA for {held:.1f} s (limit {limit:g} mA for {need:g} s)"

    def clear(self, temp_c) -> str | None:
        """Clear a latched trip. Returns None if cleared (or nothing was latched), else the reason it can't be."""
        if self.trip is None:
            return None
        if temp_c is None or not math.isfinite(temp_c):
            return "Can't clear: no temperature reading"
        temp_c = temp_c if self.average is None else self.average
        below = self.limits["cutoff_c"] - CLEAR_MARGIN_C
        if temp_c >= below:
            return f"Can't clear: {temp_c:.1f} °C, wait until below {_num(below)} °C"
        self.trip = None
        self.bad_reads = 0
        self._hot = None
        self._jam_duty, self._jam_since = 0.0, None
        return None
