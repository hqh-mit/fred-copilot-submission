"""fred-core: the headless FrED core on one FrED Pi (contract: fleet/core/api.py).

It drives the heater, fan, spool motor and extruder; runs the temperature loop; keeps the machine safe with a local
guard (over-temperature cutoff, thermistor fault, no-rise trip, hub-link watchdog); and talks to the hub over MQTT
under fred/<pi>/core/. A systemd watchdog (fleet/core/sdnotify.py) kills it if the control loop stops ticking.

Safety rules built into Core:
- Nothing powers up without two presses on host-pi's touchscreen: "start" arms, then "confirm" within
  api.CONFIRM_WINDOW_S starts. Both are taken only from role "kiosk". There is no button on the FrED.
- Stop works from any state, turns every output off at once and never waits on anything slow.
- Every decision happens in tick(). Any doubt or error turns every output off (fail closed).
- The camera runs in its own thread and can never hold up or change temperature control.
- The mode can't change while armed or running: Stop first. Start is refused until the hub has sent a mode since
  this process started (after a restart the core can't know which mode the hub wants).
- A latched trip is saved to disk (fleet/core/tripfile.py) and reloaded at start, so a restart keeps it latched.
- Every interval and timer (loop dt, link age, no-rise window, arm window, diameter age) uses the monotonic clock.
  The Pis have no real-time clock, so NTP can move wall time by hours; wall time is only for "ts" fields and for
  checking how old a request is. Stop never depends on either.

Core takes the hardware, a publish function and the clocks as arguments, so tests run it with fakes and no broker.
main() wires it to the real Pi and paho-mqtt (config: /etc/fred-fleet/agent.env, the same file as the agent).
"""
from __future__ import annotations

import collections
import ctypes
import faulthandler
import json
import logging
import math
import os
import signal
import sys
import threading
import time
from types import SimpleNamespace

from fleet import common as C
from fleet.core import api, preflight, safety, status_leds
from fleet.core.sdnotify import Notifier
from fleet.core.tripfile import DIRECTION_FILE_NAME, TripFile, default_path, load_flipped, write_json

log = logging.getLogger("fred-core")

SWITCH_ACTIONS = (*api.ON_ACTIONS, *api.OFF_ACTIONS)
REQUEST_ACTIONS = ("start", "confirm", "cancel", "stop", "clear_trip", "ack_alert", "set_limits",
                   *SWITCH_ACTIONS, *api.DIRECTION_ACTIONS)
CORE_CONTROL_ROLES = (*C.OPS, "kiosk")   # physical host-pi touchscreen may also operate FrEDs
DIAMETER_STALE_S = 5.0       # a diameter older than this is shown as unknown
ERROR_REPEAT_S = 5.0         # the same error event is sent at most this often
STOP_LOCK_WAIT_S = 1.0       # Stop turns outputs off first, then waits at most this long to update the state
ENV_FILE = "/etc/fred-fleet/agent.env"
EXIT_NOT_A_MACHINE = 78      # the service file tells systemd not to restart on this code (the hub has no machine)


def default_deps() -> SimpleNamespace:
    """The real control, guard and vision parts. Tests pass their own stubs instead."""
    from fleet.core import control, guard
    return SimpleNamespace(TemperatureLoop=control.TemperatureLoop, SpoolRate=control.SpoolRate,
                           LoopTimer=control.LoopTimer, Guard=guard.Guard,
                           validate_setpoints=guard.validate_setpoints, vision=None)


def check_request(msg, now: float, seen: set) -> str | None:
    """None if a core/request message may run, else a plain-words reason.

    Same ideas as fleet.common.check_command: start, cancel and clear_trip need an operator or admin, a user, a new
    id and a fresh timestamp. Stop is always accepted, from any role and with any timestamp: stopping is always safe.
    """
    if not isinstance(msg, dict):
        return "Not a request."
    action = msg.get("action")
    if action not in REQUEST_ACTIONS:
        return f"Unknown action {action!r}."
    if action == "stop":
        return None
    role = msg.get("role")
    if role not in CORE_CONTROL_ROLES:
        return f"{role or 'unknown'} may not {action.replace('_', ' ')}."
    if action in api.START_ACTIONS and role != api.START_ROLE:
        return "Start is on the host-pi touchscreen."
    if action in api.ON_ACTIONS and role != api.START_ROLE:
        return "On is on the host-pi touchscreen."
    if action == "set_limits" and role != api.START_ROLE:
        return "Safety limits are set on the host-pi touchscreen."
    if not msg.get("user"):
        return "Request has no user."
    rid = msg.get("id")
    if not rid or not isinstance(rid, str):
        return "Request has no id."
    if rid in seen:
        return "Request already handled."
    ts = msg.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or abs(now - ts) > C.MAX_COMMAND_AGE_S:
        return "Request is too old or the clocks disagree."
    return None


def _r(x, nd=2):
    return None if x is None else round(x, nd)


class Core:
    """The FrED core state machine: idle -> armed -> running, plus tripped (see api.STATES)."""

    def __init__(self, name: str, hw, publish, clock=time.monotonic, camera=None, deps=None, wall=None,
                 trip_file=None, leds=None, current=None):
        """clock: monotonic seconds for every interval. wall: wall-clock seconds for "ts" fields and request age;
        left out, it is time.time with the default clock, else the same as `clock` (tests pass one fake for both).
        trip_file: where a latched trip is kept across restarts (None: not kept, as in most tests)."""
        self.name = name
        self.hw = hw
        self.publish = publish            # publish(kind, dict_or_bytes): kind is one of api.CORE_KINDS
        self.clock = clock
        self.wall = wall or (time.time if clock is time.monotonic else clock)
        self.trip_file = TripFile(trip_file) if trip_file is not None else None
        self.camera = camera
        self.current = current            # fleet.core.current_sensor.SpoolCurrent, or None
        self.deps = deps or default_deps()
        self.loop = self.deps.TemperatureLoop()
        self.spool = self.deps.SpoolRate()
        self.timer = self.deps.LoopTimer()
        self.guard = self.deps.Guard()
        # Kept beside the trip file, so a restart doesn't put back a limit someone changed.
        self.limits_path = self.trip_file.path.with_name(safety.FILE_NAME) if self.trip_file else None
        self.safety = safety.load(self.limits_path)
        self.guard.limits = self.safety
        self.direction_path = self.trip_file.path.with_name(DIRECTION_FILE_NAME) if self.trip_file else None
        self.extruder_flipped = load_flipped(self.direction_path)
        self.hw.set_extruder_flipped(self.extruder_flipped)
        self.arming = C.Arming(window=api.CONFIRM_WINDOW_S)
        self.lock = threading.RLock()     # tick, requests and setpoints change state one at a time

        self.state = "idle"
        self.mode = "normal"
        self.mode_confirmed = False           # a setpoints message with "mode" has arrived since this process started
        self.setpoints = dict(api.DEFAULTS)
        self.seq = None
        self.last_rx: float | None = None     # clock() when the last valid setpoints arrived
        self.g = None                         # last guard result
        self.volts: float | None = None
        self.temp_c: float | None = None
        self.spool_rpm: float | None = None
        self.out = {"heater_pct": 0.0, "fan_pct": 0.0, "spool_pct": 0.0, "extruder_rpm": 0.0}
        self.parts = dict.fromkeys(api.PARTS, False)     # which parts are switched on (only ever while running)
        self.off_pending = True               # all_off() still owed for the current state
        self.armed_at = 0.0                   # clock() of the first Start press
        self.seen: set[str] = set()
        self.seen_order: collections.deque = collections.deque()
        self.seen_cmds: set[str] = set()      # ids from the agent's cmd topic (check_command records nothing itself)
        self.last_error = (None, 0.0)
        self.last_mode_reject = (None, -math.inf)
        self.spool_stall_since: float | None = None   # when the spool was first seen driven at 0 rpm
        self.spool_warning = False
        self.spool_seen = False          # "it's fine": until the run ends or the encoder reads again
        self.jam_blind_since: float | None = None     # jam limit set, spool on, no current reading
        self.leds = leds
        self.led_hint: str | None = None
        self.led_mode: str = "idle_ready"

        # Vision: written by the vision thread, read by telemetry(). Each is a (mm, rx_time) tuple swapped whole.
        self.local_diam: tuple | None = None
        self.host_diam: tuple | None = None
        self.camera_ok: bool | None = None
        self.last_vision = -math.inf
        self.vision_settings = None

        saved = self.trip_file.load() if self.trip_file else None
        if saved:
            self.guard.trip = saved           # still latched: clear_trip and the CLEAR_BELOW_C rule apply as before
            self.state = "tripped"
            self.event("trip", f"Still tripped after a restart: {saved}")

    # ------------------------------------------------------------ messages out
    def _send(self, kind: str, payload) -> None:
        """Publish, but never let a broker problem reach the control loop."""
        try:
            self.publish(kind, payload)
        except Exception:  # noqa: BLE001
            log.exception("publish %s failed", kind)

    def event(self, kind: str, detail: str = "") -> None:
        log.info("event %s: %s", kind, detail)
        self._send("event", {"ts": self.wall(), "kind": kind, "detail": detail})

    def _error(self, detail: str) -> None:
        """An error event, but the same text at most once per ERROR_REPEAT_S (a stuck fault would flood the hub)."""
        now = self.clock()
        last, at = self.last_error
        if detail != last or now - at >= ERROR_REPEAT_S:
            self.last_error = (detail, now)
            self.event("error", detail)

    def reply(self, msg, ok: bool, error: str | None = None) -> None:
        body = {"id": msg.get("id") if isinstance(msg, dict) else None, "ok": ok, "state": self.state}
        if not ok:
            body["error"] = error
        self._send("reply", body)

    # ------------------------------------------------------------ outputs
    def _off(self) -> None:
        """Every output off. Never raises."""
        try:
            self.hw.all_off()
        except Exception:  # noqa: BLE001  api says all_off never raises; don't trust it
            log.exception("all_off failed")
        self.out = {"heater_pct": 0.0, "fan_pct": 0.0, "spool_pct": 0.0, "extruder_rpm": 0.0}

    def _set_state(self, state: str) -> None:
        if state != self.state:
            log.info("state %s -> %s", self.state, state)
        self.state = state
        self.off_pending = True
        if state != "running":
            self.loop.reset()
            self.parts = dict.fromkeys(api.PARTS, False)
            self.spool_seen = False

    def _drive(self, now: float, temp) -> None:
        """Running and the guard allows it: each switched-on part follows its setpoint, the others stay off."""
        sp, on = self.setpoints, self.parts
        heater = 0.0
        if not on["heater"]:
            self.loop.reset()          # no wind-up while off; telemetry then shows the unfiltered temperature
        elif temp is not None:
            heater = self.loop.step(now, temp, sp["temp_c"], sp["kp"], sp["ki"], sp["kd"])
        heater = 0.0 if heater is None or not math.isfinite(heater) else min(100.0, max(0.0, heater))
        fan = sp["fan_pct"] if on["fan"] else 0.0
        spool = sp["spool_pct"] if on["spool"] else 0.0
        extruder = sp["extruder_rpm"] if on["extruder"] else 0.0
        self.hw.set_heater(heater)
        self.hw.set_fan(fan)
        self.hw.set_spool(spool)
        self.hw.set_extruder(extruder)
        self.out = {"heater_pct": heater, "fan_pct": fan, "spool_pct": spool, "extruder_rpm": extruder}
        self.off_pending = True   # leaving running must turn these off again

    # ------------------------------------------------------------ the control tick
    def tick(self, now: float | None = None) -> bool:
        """One control period. Never raises: any error turns every output off and stops the run.
        Returns True if the tick finished cleanly (main() then pings the systemd watchdog), False if it failed."""
        now = self.clock() if now is None else now
        try:
            self._tick(now)
            return True
        except Exception as e:  # noqa: BLE001
            log.exception("tick failed")
            self._off()
            with self.lock:
                if self.state in ("running", "armed"):
                    self.arming.reset()
                    self._set_state("idle")
                self.off_pending = False
            self._error(f"Control tick failed, outputs off: {e}")
            return False

    def _read_temp(self):
        try:
            volts = self.hw.read_volts()
        except Exception:  # noqa: BLE001  an unreadable ADC is a missing reading; the guard counts those
            return None, None
        return volts, C.thermistor_c(volts)

    def _read_spool(self, now: float):
        try:
            return self.spool.update(now, self.hw.read_encoder())
        except Exception:  # noqa: BLE001
            return None

    def _tick(self, now: float) -> None:
        # Sensors first, outside the lock, so a slow SPI read never holds up Stop.
        volts, temp = self._read_temp()
        rpm = self._read_spool(now)
        current = self.current.sample() if self.current else None
        with self.lock:
            self.timer.tick(now)
            self.volts, self.temp_c, self.spool_rpm = volts, temp, rpm
            self._spool_check(now, rpm)
            # The heater duty in force since the last tick and the filtered temperature feed the no-rise trip.
            g = self.g = self.guard.check(now, temp, self.mode, self.last_rx, heater_pct=self.out["heater_pct"],
                                          filtered_c=getattr(self.loop, "filtered", None),
                                          setpoint_c=self.setpoints["temp_c"], spool_pct=self.out["spool_pct"],
                                          current=current)
            self._jam_blind_check(now, current)

            if g.trip and self.state != "tripped":
                self.arming.reset()
                self._set_state("tripped")
                self._off()
                self.event("trip", g.trip)
                self._save_trip(g.trip)

            link_stop = False
            if self.mode in api.LINKED_MODES and not g.link_ok and self.state in ("running", "armed"):
                was = self.state
                self.arming.reset()
                self._set_state("idle")
                self._off()
                self.event("link_lost", f"No setpoints from the hub for {self.safety['link_s']:g} s while {was}: "
                           "outputs off. Press Start again on the host-pi screen.")
                link_stop = True
            if g.link_changed and not link_stop:
                self.event("link_back" if g.link_ok else "link_lost",
                           "Setpoints from the hub again." if g.link_ok else "No setpoints from the hub.")

            if self.state == "armed":
                self._armed_tick(now)

            if self.state == "running" and g.outputs_allowed:
                self._drive(now, temp)
            elif self.off_pending or not g.outputs_allowed:
                self._off()
                self.off_pending = False
            self._update_leds(now, temp, g)

    def _update_leds(self, now: float, temp: float | None, g) -> None:
        """Compute active LED mode and push to non-blocking LED controller. Never raises."""
        mm, _ = self._diameter(now)
        mode = status_leds.choose_led_mode(
            self.state,
            trip=self.guard.trip,
            spool_warning=self.spool_warning and not self.spool_seen,
            link_lost=bool(g is not None and not g.link_ok),
            temp_c=temp,
            setpoint_c=self.setpoints.get("temp_c") if self.parts["heater"] else None,   # off: never "heating"
            diam_mm=mm,
            target_diam_mm=self.setpoints.get("target_diam_mm"),
            hint=self.led_hint,
        )
        self.led_mode = mode
        if self.leds is not None:
            try:
                prog = status_leds.heating_progress(temp, self.setpoints.get("temp_c"))
                self.leds.update(mode, progress=prog)
            except Exception:  # noqa: BLE001
                log.debug("LED update failed", exc_info=True)

    def _save_trip(self, trip) -> None:
        """Keep the latched trip (or its clearing) across a restart. A failed write is reported, never raised."""
        if self.trip_file and not self.trip_file.save(trip, ts=self.wall()):
            self._error("Couldn't save the trip state: a restart of fred-core would " +
                        ("forget this trip." if trip else "still show the old trip."))

    def _spool_check(self, now: float, rpm) -> None:
        """Warning only (no trip): the spool has been driven for SPOOL_WARN_AFTER_S but the encoder reads 0 rpm.
        One event per episode; cleared when the spool turns or its duty drops."""
        if self.out["spool_pct"] < api.SPOOL_WARN_MIN_PCT or (rpm is not None and rpm > 0):
            self.spool_stall_since, self.spool_warning = None, False
            if rpm is not None and rpm > 0:
                self.spool_seen = False      # the encoder works: a later 0 rpm is news again
            return
        if rpm is None:
            return            # no encoder reading this tick: no evidence either way
        if self.spool_stall_since is None:
            self.spool_stall_since = now
        elif not self.spool_warning and now - self.spool_stall_since >= api.SPOOL_WARN_AFTER_S:
            self.spool_warning = True
            self.event("spool_warning",
                       "Spool driven but encoder reads 0 rpm (direction flipped or encoder unplugged?)")

    def _jam_blind_check(self, now: float, current) -> None:
        """Say so if the jam stop is set but can't see the current. The spool keeps running."""
        if current is not None or not self.safety["spool_jam_ma"] or self.out["spool_pct"] <= 0:
            self.jam_blind_since = None
            return
        if self.jam_blind_since is None:
            self.jam_blind_since = now
        elif now - self.jam_blind_since >= api.JAM_BLIND_S:
            self._error("Spool jam stop is blind: the current sensor isn't answering.")

    def _armed_tick(self, now: float) -> None:
        if self.arming.tick(now):
            self.arming.reset()
            self._set_state("idle")
            self.event("arm_expired", f"No second press within {api.CONFIRM_WINDOW_S:g} s. Nothing was started.")

    # ------------------------------------------------------------ stop
    def stop(self, who: str = "unknown") -> None:
        """Every output off at once, then idle. A latched trip stays latched (only clear_trip may end it)."""
        self._off()
        got = self.lock.acquire(timeout=STOP_LOCK_WAIT_S)
        try:
            self.arming.reset()
            if self.state != "tripped":
                self._set_state("idle")
            self._off()        # again: a tick that was mid-way may have set an output after the first all_off
            self.off_pending = False
        finally:
            if got:
                self.lock.release()
        self.event("stopped", f"Stopped by {who}.")

    # ------------------------------------------------------------ messages in
    def on_request(self, msg) -> None:
        """core/request from the hub: start, confirm, cancel, stop, clear_trip."""
        now = self.clock()
        # Request age is a wall-clock comparison with the hub's clock. Stop never checks it.
        reason = check_request(msg, self.wall(), self.seen)
        if reason:
            log.warning("refused request %r: %s", msg.get("action") if isinstance(msg, dict) else msg, reason)
            self.reply(msg, False, reason)
            return
        action = msg["action"]
        if action == "stop":
            self.stop(msg.get("user") or "the hub")
            self.reply(msg, True)
            return
        self.seen.add(msg["id"])
        self.seen_order.append(msg["id"])
        while len(self.seen_order) > 5000:      # forget the oldest ids first
            self.seen.discard(self.seen_order.popleft())
        with self.lock:
            if action in api.DIRECTION_ACTIONS:
                do = self._do_direction
            else:
                do = self._do_switch if action in SWITCH_ACTIONS else getattr(self, "_do_" + action)
            err = do(msg, now)
        self.reply(msg, err is None, err)

    def _start_blocked(self) -> str | None:
        if self.state == "tripped":
            return f"Tripped ({self.guard.trip or 'latched'}). Clear the trip first."
        if self.state == "running":
            return "Already running."
        if self.g is None:
            return "fred-core is still starting."
        if not self.mode_confirmed:
            return ("No mode from the hub since fred-core started: wait for its next setpoints "
                    "(the hub sends them every 0.5 s), then press Start again.")
        if not self.g.outputs_allowed:
            return "Outputs are blocked: " + (self.g.trip or "no setpoints from the hub.")
        return None

    def _do_start(self, msg, now: float) -> str | None:
        """First press: arm. Nothing powers up."""
        err = self._start_blocked()
        if err:
            return err
        if self.state == "armed":
            return "Already waiting for the second press."
        err = self.arming.arm(msg["user"], msg["id"], now)
        if err:
            return err
        self.armed_at = now
        self._set_state("armed")
        self.event("armed", f"First press by {msg['user']}: press Start again within "
                   f"{api.CONFIRM_WINDOW_S:g} s to start {self.name}.")
        return None

    def _do_confirm(self, msg, now: float) -> str | None:
        """Second press: start, after the same checks as the first one."""
        if self.state != "armed":
            return "Nothing is waiting for a second press. Press Start first."
        err = self._start_blocked()
        if err:
            return err
        if now - self.armed_at < api.CONFIRM_MIN_S:
            return "Too fast (a double tap?). Press once more."
        if not self.arming.press(now):
            return "Too late: press Start again."
        user = self.arming.user
        self.arming.reset()
        self.loop.reset()
        self._set_state("running")
        self.parts = {p: p in api.PARTS_AT_START for p in api.PARTS}
        self.event("started", f"Started by {user} (two presses): heater on.")
        return None

    def _do_switch(self, msg, now: float) -> str | None:
        """<part>_on or <part>_off. On needs a running machine; Off is accepted in any state."""
        part, _, to = msg["action"].rpartition("_")
        if self.state != "running":
            return "Press Start first." if to == "on" else None
        self.parts[part] = to == "on"
        self.event("switched", f"{part.capitalize()} {to} by {msg['user']}.")
        return None

    def _do_set_limits(self, msg, now: float) -> str | None:
        """New safety limits from the host-pi screen. Saved before they take effect; clears no trip."""
        new, err = safety.validate(msg.get("limits"), self.safety)
        if err:
            return err
        changed = ", ".join(f"{k} {self.safety[k]:g} -> {v:g}" for k, v in new.items() if v != self.safety[k])
        if not changed:
            return None
        if self.limits_path is not None and not safety.save(self.limits_path, new):
            return "Couldn't save the limits on this FrED: nothing changed."
        self.safety = self.guard.limits = new
        self.event("limits", f"Safety limits changed by {msg['user']}: {changed}.")
        return None

    def _do_direction(self, msg, now: float) -> str | None:
        """Which way the extruder turns, saved before it takes effect. Never reverses a turning motor."""
        flipped = msg["action"] == "extruder_dir_flipped"
        if flipped == self.extruder_flipped:
            return None
        if self.parts["extruder"] or self.out["extruder_rpm"]:
            return "Switch the extruder off first."
        if self.direction_path is not None and not write_json(self.direction_path, {"flipped": flipped}):
            return "Couldn't save the direction on this FrED: nothing changed."
        self.extruder_flipped = flipped
        self.hw.set_extruder_flipped(flipped)
        self.event("switched", f"Extruder direction {'flipped' if flipped else 'normal'}, set by {msg['user']}.")
        return None

    def _do_cancel(self, msg, now: float) -> str | None:
        if self.state == "armed":
            self.arming.cancel(now)
            self._set_state("idle")
            self.event("stopped", f"Start cancelled by {msg['user']}.")
        return None

    def _do_ack_alert(self, msg, now: float) -> str | None:
        """A person looked and says the spool warning is fine. Quietens the lights only; it can't touch a trip."""
        if not self.spool_warning:
            return "No warning to dismiss."
        self.spool_seen = True
        self.event("alert_seen", f"Spool warning dismissed by {msg['user']}.")
        return None

    def _do_clear_trip(self, msg, now: float) -> str | None:
        if self.state != "tripped":
            return "Not tripped."
        reason = self.guard.clear(self.temp_c)
        if reason:
            return reason
        self._set_state("idle")
        self._save_trip(None)
        self.event("trip_cleared", f"Trip cleared by {msg['user']}.")
        return None

    def on_agent_cmd(self, cmd) -> None:
        """fred/<pi>/cmd, the fleet agent's topic: obey only a valid Stop (STOP and STOP ALL on the dashboard).
        The agent answers on its own reply topic, so the core sends no reply here."""
        if not isinstance(cmd, dict) or cmd.get("action") != "stop":
            return
        reason = C.check_command(cmd, self.wall(), self.seen_cmds, True)   # Stop ignores the age check
        if reason:
            log.warning("ignored agent stop: %s", reason)
            return
        self.seen_cmds.add(cmd["id"])
        if len(self.seen_cmds) > 5000:
            self.seen_cmds.clear()    # ids only guard against a replayed Stop, which is harmless anyway
        self.stop(cmd.get("user") or "the dashboard")

    def on_setpoints(self, msg) -> None:
        """core/setpoints from the hub. Valid: apply, record the receive time and seq (the link heartbeat).
        Rejected: event "rejected", keep the old values, and don't count it as a heartbeat.

        A different mode while armed or running rejects the whole message (Stop first): switching normal -> shared
        mid-run would suddenly arm the link watchdog, and shared -> normal would drop it. In shared/own, a hub that
        keeps sending another mode therefore stops refreshing the link, so the watchdog turns the outputs off after
        LINK_TIMEOUT_S (fail safe). In normal mode the run carries on in normal mode."""
        with self.lock:
            new, reason = self.deps.validate_setpoints(msg, dict(self.setpoints, mode=self.mode))
            if reason or new is None:
                self.event("rejected", f"Setpoints rejected: {reason}")
                return
            mode = new.pop("mode", self.mode)
            if mode != self.mode and self.state in ("armed", "running"):
                detail = (f"Setpoints rejected: can't change mode to {mode} while {self.state}. "
                          f"Stop first. Still in {self.mode} mode.")
                now = self.clock()
                last, at = self.last_mode_reject
                if detail != last or now - at >= ERROR_REPEAT_S:   # the hub re-sends every 0.5 s: don't flood
                    self.last_mode_reject = (detail, now)
                    self.event("rejected", detail)
                return
            self.setpoints = {k: new[k] for k in api.LIMITS}
            self.last_rx = self.clock()
            self.seq = msg.get("seq")
            lh = msg.get("led_hint")
            self.led_hint = lh if isinstance(lh, str) and lh in status_leds.VALID_HINTS else None
            if "mode" in msg:
                self.mode_confirmed = True
            if mode != self.mode:
                self.event("mode", f"{self.mode} -> {mode}")
                self.mode = mode

    def on_diameter(self, msg) -> None:
        """core/diameter from host-pi (shared/own modes): {"ts", "mm"}. Kept with its receive time."""
        mm = msg.get("mm") if isinstance(msg, dict) else None
        if isinstance(mm, bool) or not isinstance(mm, (int, float)) or not math.isfinite(mm) or not 0 < mm < 5:
            mm = None
        self.host_diam = (mm, self.clock())

    # ------------------------------------------------------------ vision (own thread in main)
    def vision_step(self, now: float | None = None) -> None:
        """Normal mode: measure the diameter here. Shared/own: send a JPEG to the hub, which measures it.
        Never raises and never touches the outputs."""
        if self.camera is None:
            return
        now = self.clock() if now is None else now
        linked = self.mode in api.LINKED_MODES
        if now - self.last_vision < (api.FRAME_PERIOD_S if linked else api.DIAMETER_PERIOD_S):
            return
        self.last_vision = now
        try:
            frame = self.camera.grab()
        except Exception:  # noqa: BLE001
            frame = None
        if frame is None:
            if self.camera_ok is not False:
                self.camera_ok = False
                self.event("camera_lost", getattr(self.camera, "reason", None) or "No frame from the camera.")
            return
        if self.camera_ok is False:
            self.event("camera_back", "Camera frames again.")
        self.camera_ok = True
        try:
            vision = self.deps.vision
            if vision is None:
                from fleet.core import vision
                self.deps.vision = vision
            if linked:
                jpg = vision.encode_jpeg(frame)
                if jpg:
                    self._send("frame", jpg)
            else:
                if self.vision_settings is None:
                    self.vision_settings = vision.VisionSettings()
                result = vision.measure_diameter(frame, self.vision_settings)
                self.local_diam = (getattr(result, "mm", None), now)
        except Exception as e:  # noqa: BLE001
            self._error(f"Vision failed: {e}")

    def _diameter(self, now: float):
        src = "host" if self.mode in api.LINKED_MODES else "local"
        d = self.host_diam if src == "host" else self.local_diam
        if d is None or d[0] is None or now - d[1] > DIAMETER_STALE_S:
            return None, None
        return d[0], src

    # ------------------------------------------------------------ telemetry
    def telemetry(self) -> dict:
        now = self.clock()
        mm, src = self._diameter(now)
        period = self.timer.mean_period(window_s=60)
        ma, bus_v = self.current.latest() if self.current else (None, None)
        return {
            "ts": self.wall(), "pi": self.name, "state": self.state, "mode": self.mode, "seq": self.seq,
            "temp_c": _r(self.temp_c), "temp_filtered_c": _r(getattr(self.loop, "filtered", None)),
            "volts": _r(self.volts, 4),
            "heater_pct": _r(self.out["heater_pct"], 1), "fan_pct": _r(self.out["fan_pct"], 1),
            "spool_pct": _r(self.out["spool_pct"], 1), "spool_rpm": _r(self.spool_rpm),
            "spool_ma": _r(ma, 1), "spool_bus_v": _r(bus_v, 2),
            "extruder_rpm": _r(self.out["extruder_rpm"]),
            "setpoints": dict(self.setpoints),
            "trip": self.guard.trip,
            "link_age_s": None if self.last_rx is None else _r(max(0.0, now - self.last_rx)),
            "loop_period_s": _r(period, 4),
            "diameter_mm": _r(mm, 4), "diameter_src": src,
            "arm_remaining_s": _r(self.arming.remaining(now), 1),
            "spool_warning": self.spool_warning,
            "spool_seen": self.spool_seen,
            "led_mode": self.led_mode,
            "parts": dict(self.parts),
            "safety": dict(self.safety),
            "extruder_flipped": self.extruder_flipped,
        }


# ------------------------------------------------------------------ MQTT wiring
def load_env(path: str = ENV_FILE) -> dict:
    """KEY=value lines from agent.env, overridden by the real environment (systemd's EnvironmentFile sets both)."""
    env = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    env.update({k: v for k, v in os.environ.items() if k.startswith("FRED_")})
    return env


def run_loop(core, running, notifier, connected=lambda: True, monotonic=time.monotonic, sleep=time.sleep) -> None:
    """The control loop: tick every CONTROL_PERIOD_S, telemetry every TELEMETRY_PERIOD_S, until `running` clears.
    Pings the systemd watchdog only after a tick that finished cleanly: a loop that hangs or a tick that fails every
    time stops the pings, and systemd kills fred-core (deploy/fred-core.service, WatchdogSec)."""
    # A precise tick: aim at fixed instants on the monotonic clock, so a slow tick doesn't push all later ones.
    every = max(1, round(api.TELEMETRY_PERIOD_S / api.CONTROL_PERIOD_S))
    next_t = monotonic()
    n = 0
    while running.is_set():
        if core.tick():
            notifier.ping()
        n += 1
        if n % every == 0 and connected():
            try:
                core._send("telemetry", core.telemetry())
            except Exception:  # noqa: BLE001  telemetry must never stop the loop
                log.exception("telemetry failed")
        next_t += api.CONTROL_PERIOD_S
        delay = next_t - monotonic()
        if delay > 0:
            sleep(delay)
        else:
            next_t = monotonic()      # fell behind: start counting again rather than rush to catch up


def keep_in_ram() -> bool:
    """Lock fred-core's pages in RAM. The 27B fills a Pi's memory, and a control loop whose own pages have been
    swapped out or dropped can wait over 2 s to get them back. ONFAULT: only the pages it really uses, not the
    hundreds of MB it merely has mapped."""
    mcl_current, mcl_future, mcl_onfault = 1, 2, 4
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.mlockall(mcl_current | mcl_future | mcl_onfault) != 0:
            raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    except (OSError, AttributeError) as e:
        log.warning("could not lock fred-core in RAM: %s", e)
        return False
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    env = load_env()
    name = env["FRED_PI"]
    if env.get("FRED_MACHINE", "1") != "1":
        log.info("%s is the hub: no machine to drive, exiting", name)
        sys.exit(EXIT_NOT_A_MACHINE)
    # Before touching any pin. The service file doesn't restart on this exit code, so systemd doesn't retry every
    # 2 s while the stock app runs; start fred-core by hand once the stock app is stopped.
    rc = preflight.check_stock_app()
    if rc:
        sys.exit(rc)
    faulthandler.enable()   # a watchdog kill (SIGABRT) or a crash then prints where every thread was, to the journal
    keep_in_ram()

    from fleet.core.current_sensor import SpoolCurrent
    from fleet.core.hardware import RealHardware
    hw = RealHardware()
    hw.all_off()

    import paho.mqtt.client as mqtt
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"fred-core-{name}")
    client.username_pw_set(name, env["FRED_MQTT_PASS"])
    # The broker sends this if the core vanishes. "error", not "stopped": in normal mode the machine may still run.
    client.will_set(api.core_topic(name, "event"),
                    json.dumps({"ts": None, "kind": "error", "detail": "fred-core went offline."}), qos=1)

    def publish(kind, payload):
        data = payload if isinstance(payload, bytes) else json.dumps(payload)
        qos = 0 if kind in ("telemetry", "frame") else 1
        client.publish(api.core_topic(name, kind), data, qos=qos)

    camera = None
    try:
        from fleet.core.vision import Camera
        camera = Camera()
        camera.load()       # slow on a full Pi, so before notifier.ready() starts the 2 s watchdog
    except Exception:  # noqa: BLE001  no camera means no diameter, never no temperature control
        log.exception("camera unavailable")
    leds = None
    if env.get("FRED_LEDS", "1") != "0":
        try:
            leds = status_leds.StatusLedController(status_leds.make_backend())
            leds.start()
        except Exception:  # noqa: BLE001  LED init must never block fred-core
            log.exception("status LEDs unavailable")
    current = SpoolCurrent()
    current.start()
    core = Core(name, hw, publish, camera=camera, trip_file=default_path(env), leds=leds, current=current)

    handlers = {api.core_topic(name, "setpoints"): core.on_setpoints,
                api.core_topic(name, "request"): core.on_request,
                api.core_topic(name, "diameter"): core.on_diameter,
                C.topic(name, "cmd"): core.on_agent_cmd}

    def on_connect(c, userdata, flags, reason, props):
        log.info("connected to broker: %s", reason)
        for t in handlers:
            c.subscribe(t, qos=1)

    def on_message(c, userdata, msg):
        try:
            handlers[msg.topic](json.loads(msg.payload))
        except Exception:  # noqa: BLE001  a bad message must never stop the client thread
            log.exception("message on %s failed", msg.topic)

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(1, 10)
    client.connect_async(env.get("FRED_BROKER", "10.0.0.5"), 1883, keepalive=10)
    client.loop_start()

    running = threading.Event()
    running.set()

    def on_term(signum, frame):
        # Only ask the loop to finish. Turning outputs off here could race a tick that is part-way through and turns
        # the heater back on; the loop exits within one tick and core.stop() below turns everything off.
        # If the loop is hung, systemd kills the process and ExecStopPost drives the pins low.
        running.clear()

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    def vision_loop():
        while running.is_set():
            core.vision_step()
            time.sleep(0.05)

    if camera is not None:
        threading.Thread(target=vision_loop, name="vision", daemon=True).start()

    notifier = Notifier()
    notifier.ready()
    run_loop(core, running, notifier, connected=client.is_connected)
    notifier.stopping()

    core.stop("fred-core shutting down")
    try:
        camera and camera.close()
    except Exception:  # noqa: BLE001
        pass
    if leds is not None:
        leds.stop()
    hw.close()
    time.sleep(0.3)        # let the "stopped" event leave
    client.disconnect()    # a clean disconnect: the broker doesn't send the last will
    client.loop_stop()


if __name__ == "__main__":
    main()
