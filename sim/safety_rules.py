"""Fixed stop rules, checked before any model gets a say.

The stock FrED code has no over-temperature cutoff, and its PID adds heat whenever the reading is low. So a
thermistor that reads too low is the dangerous case: the block overheats while the screen looks cool. These rules
catch that from the log alone (reading, heater duty, time). When one fires, the answer is "stop", and a stop always
calls a person. A model may never undo it.

  jump   the reading moved more in 5 s than a heated block can (sensor or wire fault)
  range  the reading is below 5 C or above MAX_C (an open wire reads 0 in the stock code)
  heat   the heat going in says the block should be much hotter than the reading, for HOLD_S seconds
  stuck  the reading climbs while more than 10 C over setpoint with the logged duty at 0 (heater switch stuck on;
         a software stop can't cut it, so the call to a person, who turns off the 12 V supply, is the point)
  stall  the spool reads under 2 rpm for 5 s while it is set to turn (jammed spool, feed still pushing)
  frozen the last 10 s of log rows are identical (the logger stalled, so every other rule is blind)

The last three come from the novel-faults council (docs/design-memos/fred-novel-faults/SYNTHESIS.md, Hung 4 Dec).

"heat" runs the fitted heater model from sim/fault_sim.py (Plant: gain, time constant, loss) on the logged duty,
so it needs no second sensor. The thresholds are first guesses checked on simulated runs only; they still need a
real FrED log (sim/README.md, run 1 and run 5) before they mean anything.

    python3 sim/safety_rules.py --seeds 20     # every fault: does a rule fire, how fast, how hot does the block get
"""
import argparse
import statistics

if __package__:
    from .fault_sim import FAULTS, LOG_EVERY, DT, Fault, Plant, simulate
else:
    from fault_sim import FAULTS, LOG_EVERY, DT, Fault, Plant, simulate

ROW_S = DT * LOG_EVERY  # s between log rows
ROOM_C = 23.0           # assumed room temperature; a FrED logs no air sensor
MIN_C = 5.0             # a block on a heated machine never reads this low
MAX_C = 130.0           # 15 C above the highest setpoint the action list allows (115 C)
JUMP_C = 20.0           # largest believable change between two 5 s medians (the block heats at most ~1 C/s)
GAP_C = 25.0            # heat model above the reading by this much...
HOLD_S = 30.0           # ...for this long
SETTLE_S = 900.0        # the heat model leans slowly toward the reading, so model error does not pile up
STUCK_OVER_C = 10.0     # reading this far over setpoint...
STUCK_RISE_C = 3.0      # ...rising this much between 10 s medians (full power ~6.8 C; a cooling block -1 C; noise ~0.3)
STALL_RPM = 2.0         # spool reading under this for 5 s while set to 10 rpm or more
FROZEN_ROWS = 20        # 10 s of rows identical in reading, duty, diameter and spool speed (live sensors are noisy)


def first_unseen(rows, last):
    """Index of the first row after `last`, or 0 if `last` isn't there (a new log). Rows are matched as objects, so a
    copy or a sliding window of the same log carries on instead of starting the heat model again (the hub does both)."""
    for i in range(len(rows) - 1, -1, -1):
        if rows[i] is last:
            return i + 1
    return 0


class SafetyCheck:
    """Call with the log rows so far; returns (rule, reason) or None. Keeps its own heat model between calls
    and starts again when it is handed a new log."""

    def __init__(self, plant=None):
        self.plant = plant or Plant()
        self._last, self.model_c, self.gap_since = None, None, None

    def __call__(self, rows):
        start = first_unseen(rows, self._last)
        if start == 0:
            self.model_c, self.gap_since = None, None
        p = self.plant
        for r in rows[start:]:
            if self.model_c is None:
                self.model_c = r["temp_c"]
            x = self.model_c - ROOM_C
            self.model_c += ROW_S / p.heater_tau * (p.heater_gain * r["heater_duty"]
                                                    - x * (1 + p.heater_loss_b * x / 100))
            self.model_c += ROW_S / SETTLE_S * (r["temp_c"] - self.model_c)
        self._last = rows[-1] if rows else None
        if len(rows) < 20:
            return None
        now = statistics.median(r["temp_c"] for r in rows[-10:])
        before = statistics.median(r["temp_c"] for r in rows[-20:-10])
        t, last = rows[-1]["t_s"], rows[-1]
        cols = ("temp_c", "heater_duty", "diameter_mm", "spool_rpm")
        if len({tuple(r[c] for c in cols) for r in rows[-FROZEN_ROWS:]}) == 1:
            return "frozen", f"the last {FROZEN_ROWS * ROW_S:.0f} s of log rows are identical"
        if abs(now - before) > JUMP_C:
            return "jump", f"reading moved {now - before:+.0f} C in 5 s"
        if now < MIN_C or now > MAX_C:
            return "range", f"reading {now:.0f} C"
        if self.model_c - now > GAP_C:
            self.gap_since = t if self.gap_since is None else self.gap_since
            if t - self.gap_since >= HOLD_S:
                return "heat", (f"heater duty says the block is near {self.model_c:.0f} C, "
                                f"thermistor says {now:.0f} C")
        else:
            self.gap_since = None
        rise = (statistics.median(r["temp_c"] for r in rows[-20:])
                - statistics.median(r["temp_c"] for r in rows[-40:-20])) if len(rows) >= 40 else 0.0
        if (now > last["heater_set_c"] + STUCK_OVER_C and rise > STUCK_RISE_C
                and all(r["heater_duty"] <= 1.0 for r in rows[-20:])
                # not just after the setpoint was lowered: the climb is then left over from heating
                and all(r["heater_set_c"] <= last["heater_set_c"] for r in rows[-40:])):
            return "stuck", f"reading {now:.0f} C and rising with heater duty 0: heater on outside the controller"
        if all(r["spool_set_rpm"] >= 10 and r["spool_rpm"] < STALL_RPM for r in rows[-10:]):   # set to turn all 5 s
            return "stall", f"spool set {last['spool_set_rpm']:.0f} rpm but reading under {STALL_RPM:.0f} rpm for 5 s"
        return None


def stop_guard():
    """For simulate(guard=...): "stop" when a rule fires, checked every second even after a call. Remembers why."""
    check = SafetyCheck()

    def guard(rows):
        hit = check(rows)
        if hit:
            guard.fired = hit
            return "stop"
        return None
    guard.fired = None
    return guard


def guarded(inner=None):
    """A policy: the safety check first, then inner (any policy, e.g. a model). Remembers why it stopped.
    It stops being asked once the policy calls a person; prefer simulate(guard=stop_guard()), which keeps watching."""
    check = SafetyCheck()

    def policy(rows):
        hit = check(rows)
        if hit:
            policy.fired = hit
            return "stop"
        return inner(rows) if inner else None
    policy.fired = None
    return policy


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--duration", type=float, default=900.0)
    a = ap.parse_args()
    print(f"Simulated, {a.seeds} machines per fault, fault at 200 s, run {a.duration:.0f} s. Not evidence.")
    print(f"{'fault':16}{'stopped':>8}{'early':>6}{'secs after':>11}{'rule':>7}"
          f"{'hottest block, C':>18}{'(no rule)':>10}")
    for name in FAULTS:
        fired, early, delay, which, hot_on, hot_off = 0, 0, [], set(), [], []
        for s in range(a.seeds):
            pol = guarded()
            on = simulate(Fault(name), pol, seed=s, duration=a.duration)
            off = simulate(Fault(name), None, seed=s, duration=a.duration)
            stop = next((x["t_s"] for x in on.actions if x["action"] == "stop"), None)
            if stop is not None:
                fired += 1
                which.add(pol.fired[0])
                if stop < 200:
                    early += 1
                else:
                    delay.append(stop - 200)
            hot_on.append(max(x["true_temp_c"] for x in on.truth))
            hot_off.append(max(x["true_temp_c"] for x in off.truth))
        d = f"{statistics.median(delay):.0f}" if delay else "-"
        print(f"{name:16}{fired:5d}/{a.seeds:<2d}{early:6d}{d:>11}{','.join(sorted(which)) or '-':>7}"
              f"{max(hot_on):18.0f}{max(hot_off):10.0f}")
    print("\nstopped: runs where a rule stopped the machine. early: stops before the fault began (false stops).")
    print("hottest block: highest true block temperature in any run, with the stop rules, then with nothing\n"
          "watching (a stock FrED). The rule table in fault_sim.py is left out: it reads a second thermistor FrED lacks.")


if __name__ == "__main__":
    main()
