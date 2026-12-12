"""Shared contract for fred-core, the headless FrED core (docs/HEADLESS_FRED.md). Lead-owned: builders code against
this file and don't change it. Pure Python, no hardware imports.

fred-core runs on each FrED Pi, pinned to CPU core 0. It drives the heater, fan, spool motor and extruder; runs the
temperature loop; keeps the machine safe with a local guard; and talks to the hub over MQTT under fred/<pi>/core/.
"""
from __future__ import annotations

from typing import Protocol

# ---------------------------------------------------------------- modes
# normal: no model on the FrED Pis; losing the hub keeps the last settings (30 Nov decision).
# shared: one model split over the 4 FrED Pis; own: each FrED Pi runs its own model.
# In shared/own, losing the hub's setpoint heartbeat for LINK_TIMEOUT_S turns heater and motors off.
MODES = ("normal", "shared", "own")
LINKED_MODES = ("shared", "own")

# ---------------------------------------------------------------- timing
CONTROL_PERIOD_S = 0.1       # temperature loop tick (stock Extruder.SAMPLE_TIME)
TELEMETRY_PERIOD_S = 0.5     # 2 Hz to the hub
SETPOINT_PERIOD_S = 0.5      # the hub re-sends setpoints this often; doubles as the heartbeat
LINK_TIMEOUT_S = 2.0         # shared/own: no setpoints for this long -> outputs off, back to idle
FRAME_PERIOD_S = 0.5         # shared/own: camera JPEG to the hub at 2 frames/s
DIAMETER_PERIOD_S = 0.5      # normal: local diameter measurement rate

# ---------------------------------------------------------------- safety guard
CUTOFF_C = 200.0             # heater off and latched at or above this (7 Dec decision; setpoint max stays 150)
CLEAR_MARGIN_C = 20.0        # a latched over-temperature trip can be cleared only this far below the cutoff
CLEAR_BELOW_C = CUTOFF_C - CLEAR_MARGIN_C
AVERAGE_READS = 20           # the cutoff judges the mean of this many readings (2 s): one noisy reading can't trip it
THERMISTOR_FAULT_READS = 3   # this many open/short readings in a row -> latched thermistor trip
# "No temperature rise" trip: catches a thermistor that has come loose and reads room temperature while the heater
# runs flat out. Latched when the heater duty has been at least NO_RISE_DUTY_PCT for NO_RISE_WINDOW_S without the
# filtered temperature rising NO_RISE_MIN_C, while it is still more than NO_RISE_BELOW_SP_C under the setpoint.
# GUESSES: tune them on the real machine (log a cold warm-up and check the slowest 120 s rise at high duty).
NO_RISE_DUTY_PCT = 50.0
NO_RISE_WINDOW_S = 120.0
NO_RISE_MIN_C = 5.0
NO_RISE_BELOW_SP_C = 10.0
# Spool encoder warning (no trip): spool duty at least SPOOL_WARN_MIN_PCT for SPOOL_WARN_AFTER_S while the encoder
# reads 0 rpm -> one "spool_warning" event and telemetry flag. A flipped motor direction or an unplugged encoder
# looks like this (SpoolRate clamps backwards counts to 0 rpm). The minimum duty skips the motor's dead band, where
# a low duty doesn't turn the spool at all. GUESSES: tune on the real machine.
SPOOL_WARN_MIN_PCT = 20.0
SPOOL_WARN_AFTER_S = 5.0

# Spool jam stop: latched when the spool motor's current stays at or above the "spool_jam_ma" limit for the
# "spool_jam_s" limit (JAM_HOLD_S unless changed).
# Ignored for JAM_SETTLE_S after the spool starts or its power goes up JAM_STEP_PCT or more (a motor draws extra
# then). The limit is 0 = off until someone measures this motor and sets it. GUESSES: both times and the step.
JAM_HOLD_S = 1.0
JAM_SETTLE_S = 2.0
JAM_STEP_PCT = 5.0
JAM_BLIND_S = 3.0            # a limit is set, the spool is on and no current reading for this long -> say so

# The limits a person may change, per FrED, on the host-pi touchscreen (fleet/core/safety.py keeps them).
# name: (lowest, highest, default). Only spool_jam_ma has an "off" (0). The defaults are the constants above.
SAFETY = {
    "cutoff_c": (100.0, 200.0, CUTOFF_C),                  # over-temperature trip, °C
    "sensor_reads": (1, 10, THERMISTOR_FAULT_READS),       # bad sensor readings in a row before it trips
    "no_rise_s": (30.0, 300.0, NO_RISE_WINDOW_S),          # heater high this long...
    "no_rise_c": (2.0, 15.0, NO_RISE_MIN_C),               # ...must raise the temperature this much
    "link_s": (1.0, 10.0, LINK_TIMEOUT_S),                 # shared/own: hub silent this long -> outputs off
    "spool_jam_ma": (0, 3000, 0),                          # spool current that means jammed, mA; 0 = off
    "spool_jam_s": (0.5, 10.0, JAM_HOLD_S),                # ...for this long without a dip
}

# ---------------------------------------------------------------- setpoints
# Same ranges as the stock app's widgets (fred-device/user_interface.py), plus spool PWM duty (stock open loop).
LIMITS = {
    "temp_c": (65.0, 150.0),
    "fan_pct": (0.0, 100.0),
    "spool_pct": (0.0, 100.0),
    "extruder_rpm": (0.0, 20.0),
    "target_diam_mm": (0.30, 0.60),
    "kp": (0.0, 2.0),
    "ki": (0.0, 2.0),
    "kd": (0.0, 2.0),
}
DEFAULTS = {"temp_c": 95.0, "fan_pct": 30.0, "spool_pct": 0.0, "extruder_rpm": 0.0,
            "target_diam_mm": 0.35, "kp": 1.0, "ki": 0.001, "kd": 0.05}

# ---------------------------------------------------------------- states
# idle: every output off. armed: first Start press taken, waiting CONFIRM_WINDOW_S for the second (outputs off).
# running: each switched-on part follows its setpoint. tripped: latched by the guard, every output off until clear_trip.
# A latched trip is saved to disk and survives a restart of fred-core (fleet/core/tripfile.py).
STATES = ("idle", "armed", "running", "tripped")

# Start is two presses on host-pi's own touchscreen, so whoever starts a FrED is in the room (7 Dec decision; the
# FrEDs have no start button). The hub gives only that screen the role "kiosk".
START_ACTIONS = ("start", "confirm")
START_ROLE = "kiosk"
CONFIRM_WINDOW_S = 10.0      # the second press must come this soon after the first
CONFIRM_MIN_S = 0.6          # and no sooner than this: a double tap is one press

# ---------------------------------------------------------------- parts
# Start switches on the heater and nothing else (7 Dec decision). While running, each part has its own On and Off;
# its level (setpoint) is kept while it is off. Stop, a trip, a lost link or a restart switches every part off.
PARTS = ("heater", "fan", "spool", "extruder")
PARTS_AT_START = ("heater",)
ON_ACTIONS = tuple(f"{p}_on" for p in PARTS)     # drives hardware: START_ROLE only, and only while running
OFF_ACTIONS = tuple(f"{p}_off" for p in PARTS)   # one press, any role that may change levels
# Which way the extruder stepper turns, one setting per FrED, kept across restarts. Powers nothing; refused while the
# extruder is on. "normal" is DIR low (hardware.DIR_FORWARD).
DIRECTION_ACTIONS = ("extruder_dir_normal", "extruder_dir_flipped")

# ---------------------------------------------------------------- MQTT
# Topics: fred/<pi>/core/<kind>. Same broker login as the fleet agent (user = Pi name, ACL fred/%u/#).
#  telemetry  core -> hub  JSON, every TELEMETRY_PERIOD_S (fields: TELEMETRY_FIELDS)
#  setpoints  hub -> core  JSON {"seq", "ts", "user", "mode"?, <any LIMITS keys>?}; missing keys keep last value;
#                          any key out of range rejects the whole message (event "rejected"). A mode different
#                          from the current one while armed or running also rejects the whole message: Stop first.
#                          A rejected message is not a heartbeat. Start is refused until a setpoints message
#                          with "mode" has arrived since fred-core started (the hub's heartbeat always has one).
#  request    hub -> core  JSON {"id", "ts", "user", "role", "action": "start" | "confirm" | "cancel" | "stop" | "clear_trip" | "ack_alert"
#                          | "<part>_on" | "<part>_off" | "set_limits"
#                          | "extruder_dir_normal" | "extruder_dir_flipped"}   (parts: PARTS)
#                          set_limits also carries "limits": {<SAFETY keys>}; one bad value rejects all of it
#                          start/confirm/<part>_on/set_limits need role kiosk; cancel/clear_trip/ack_alert/<part>_off/extruder_dir_* need admin,
#                          operator or kiosk; all but stop need a fresh ts (fleet.common rules);
#                          stop is always accepted from any role, even with a stale ts
#  reply      core -> hub  JSON {"id", "ok", "state", "error"?}
#  event      core -> hub  JSON {"ts", "kind": EVENT_KINDS, "detail"}
#  frame      core -> hub  raw JPEG bytes (shared/own modes)
#  diameter   hub -> core  JSON {"ts", "mm"} (shared/own: measured on host-pi)
# fred-core ALSO obeys "stop" on the fleet agent's command topic fred/<pi>/cmd (validated with
# fleet.common.check_command), so STOP and STOP ALL from the dashboard stop the core too.
CORE_KINDS = ("telemetry", "setpoints", "request", "reply", "event", "frame", "diameter")
EVENT_KINDS = ("started", "stopped", "armed", "arm_expired", "trip", "trip_cleared", "link_lost", "link_back",
               "rejected", "mode", "camera_lost", "camera_back", "error", "spool_warning", "switched", "limits", "alert_seen")
TELEMETRY_FIELDS = (
    "ts", "pi", "state", "mode", "seq",                 # seq = last setpoints seq applied
    "temp_c", "temp_filtered_c", "volts",               # thermistor (None if unreadable)
    "heater_pct", "fan_pct", "spool_pct", "spool_rpm", "extruder_rpm",
    "spool_ma", "spool_bus_v",                          # INA219 on the spool motor (None if it does not answer)
    "setpoints",                                        # dict of the LIMITS keys in force
    "trip",                                             # None or plain-words reason
    "link_age_s",                                       # seconds since last setpoints (None if never)
    "loop_period_s",                                    # mean control-loop period over the last minute
    "diameter_mm", "diameter_src",                      # src: "local" | "host" | None
    "arm_remaining_s",
    "spool_warning",                                    # True while the spool is driven but the encoder reads 0 rpm
    "spool_seen",                                       # a person said that warning is fine: lights stop flashing
    "led_mode",                                         # active status LED pattern (fleet/core/status_leds.py)
    "parts",                                            # {part: True while switched on}; all False unless running
    "safety",                                           # {SAFETY name: value in force}
    "extruder_flipped",                                 # True: the extruder turns the other way (DIRECTION_ACTIONS)
)


def core_topic(pi: str, kind: str) -> str:
    """fred/<pi>/core/<kind>."""
    if kind not in CORE_KINDS:
        raise ValueError(f"unknown core topic kind {kind!r}")
    return f"fred/{pi}/core/{kind}"


# ---------------------------------------------------------------- hardware
class Hardware(Protocol):
    """What fred-core needs from the machine. fleet/core/hardware.py has RealHardware (RPi.GPIO, MCP3008 via Blinka,
    the LS7366R encoder via spidev, exactly as the stock app wires them) and FakeHardware (thermal model, for tests).
    Every set_* clamps its input to its range. all_off() must never raise."""

    def read_volts(self) -> float: ...            # MCP3008 CH0 volts; raises on SPI failure
    def read_encoder(self) -> int: ...            # spool encoder count (32-bit, may wrap)
    def set_heater(self, duty_pct: float) -> None: ...
    def set_fan(self, duty_pct: float) -> None: ...
    def set_spool(self, duty_pct: float) -> None: ...
    def set_extruder(self, rpm: float) -> None: ...
    def set_extruder_flipped(self, flipped: bool) -> None: ...   # takes effect the next time the stepper starts
    def all_off(self) -> None: ...                # heater, fan, spool, extruder all off
    def close(self) -> None: ...
