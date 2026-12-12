"""Physics-informed FrED fault simulator.

Generates labelled FrED logs with a fault injected, and lets a policy (rules, Needle,
an LLM) act during the run so the simulated machine responds to what it did.

    python3 sim/fault_sim.py run --fault spool_slip --policy rules --out runs
    python3 sim/fault_sim.py compare --seeds 10
    python3 sim/fault_sim.py overlay real.csv --fault fan_blocked --onset 200 --out faulted.csv

Standard library only, so it runs on a Pi as is. See sim/README.md for what is measured,
what is taken from the stock code and what is still a guess.
"""
import argparse
import csv
import json
import math
import random
import statistics
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

DT = 0.1        # s, stock heater and spool loop period
LOG_EVERY = 5   # steps between log rows, so 2 rows per second


@dataclass
class Plant:
    """Machine parameters. Tags: FIT = fitted to real logs, STOCK = from fred-device,
    GUESS = placeholder until we run the matching step test."""
    # Heater block
    heater_gain: float = 6.71      # FIT  C per % duty
    heater_tau: float = 842.0      # FIT  s
    heater_loss_b: float = 0.35    # FIT  loss growing with temperature
    sensor_tau: float = 4.7        # FIT  s
    temp_noise: float = 1.0        # FIT  C, from the step test (median deviation 0.7 C)
    temp_spike_share: float = 0.12 # FIT  the real thermistor has frequent one-sample spikes
    temp_spike: float = 5.0        # FIT  C
    ambient: float = 23.0
    # Geometry. Speeds use the same constants as Spooler.diameter_to_rpm.
    preform_mm: float = 7.0        # STOCK
    feed_gear_mm: float = 11 * 25 / 28  # STOCK
    spool_mm: float = 15.2         # STOCK
    motor_slope: float = 2.538     # STOCK calibration.yaml, the same on three Pis, so probably a default
    motor_intercept: float = -51.30
    # Melt
    activation_j_mol: float = 50e3 # GUESS how fast viscosity falls with temperature
    melt_tau: float = 20.0         # GUESS s, how long output takes to follow feed
    slip_start: float = 1.5        # GUESS melt pressure (x nominal) where feed starts to slip
    slip_gain: float = 0.15        # GUESS
    nozzle_mm: float = 2.0         # GUESS
    # Cooling
    freeze_c: float = 60.0         # GUESS
    fan_mps: float = 1.5           # GUESS air speed at the fiber at 100% fan
    neck_share: float = 0.15       # GUESS share of the cooling length where the fiber thins
    # Measurement and natural variation
    camera_distance_mm: float = 150.0  # GUESS
    camera_noise_mm: float = 0.006 # GUESS
    camera_drop: float = 0.01      # GUESS share of frames that read 0 (the stock code returns 0)
    diameter_wander: float = 0.015 # GUESS natural slow variation, fraction
    break_mm: float = 0.12         # GUESS fiber breaks below this

    def randomized(self, rng):
        """A slightly different machine. Guessed values vary more than fitted ones."""
        spread = dict(heater_gain=0.10, heater_tau=0.10, melt_tau=0.4, activation_j_mol=0.3,
                      slip_start=0.15, slip_gain=0.4, nozzle_mm=0.25, fan_mps=0.3, neck_share=0.4,
                      camera_distance_mm=0.3, diameter_wander=0.4)
        new = {k: getattr(self, k) * rng.uniform(1 - s, 1 + s) for k, s in spread.items()}
        return replace(self, ambient=self.ambient + rng.uniform(-3, 3), **new)


# Each fault: what `severity` means, its default, and the default ramp in seconds.
FAULTS = {
    "none":            ("no fault", 0.0, 0),
    "fan_blocked":     ("fraction of airflow lost", 0.9, 1),
    "heater_offset":   ("C added to the heater setpoint", -15.0, 1),
    "feedstock":       ("fractional change in stick diameter; melt viscosity changes 5x as much", -0.08, 5),
    "feed_slip":       ("fraction of feed lost", 0.25, 5),
    "spool_slip":      ("fraction of pull speed lost, encoder still reads normal", 0.25, 5),
    "thermistor_bias": ("C the control thermistor reads high", 15.0, 30),
    "thermistor_out":  ("share of the reading that comes from room air, not the block (thermistor slipped out)", 0.45, 60),
    "thermistor_open": ("1 = wire open or shorted; the stock code then reads 0 C", 1.0, 0),
    "heater_stuck_on": ("1 = heater switch stuck on: full power whatever the logged duty; software stop can't cut it", 1.0, 0),
    "spool_stall":     ("1 = spool jammed: it stops while its controller drives it at full power", 1.0, 0),
    "log_frozen":      ("1 = logger stalls: every new row repeats the last one (the machine itself runs on)", 1.0, 0),
    "camera_scale":    ("fractional error in measured diameter, fiber is fine", 0.2, 5),
    "camera_dropout":  ("fraction of frames reading 0", 0.9, 1),
    "ambient_shift":   ("C change in room temperature", -8.0, 120),
}


@dataclass
class Fault:
    name: str = "none"
    severity: float = None
    onset: float = 200.0
    ramp: float = None

    def __post_init__(self):
        _, sev, ramp = FAULTS[self.name]
        self.severity = sev if self.severity is None else self.severity
        self.ramp = ramp if self.ramp is None else self.ramp

    def level(self, t, name):
        if name != self.name or t < self.onset:
            return 0.0
        return self.severity * min(1.0, (t - self.onset) / max(self.ramp, DT))


@dataclass
class Action:
    setting: str
    step: float
    low: float
    high: float
    wait: float  # s before another change to the same setting


# The bounded action list. The limits are placeholders until the team sets them on a machine.
ACTIONS = {
    "spool_up":    Action("spool_rpm", +2.0, 15, 50, 20),
    "spool_down":  Action("spool_rpm", -2.0, 15, 50, 20),
    "feed_up":     Action("feed_rpm", +0.01, 0.08, 0.20, 40),
    "feed_down":   Action("feed_rpm", -0.01, 0.08, 0.20, 40),
    "fan_up":      Action("fan_pct", +10, 0, 100, 30),
    "fan_down":    Action("fan_pct", -10, 0, 100, 30),
    "heater_up":   Action("heater_set_c", +5, 80, 115, 180),
    "heater_down": Action("heater_set_c", -5, 80, 115, 180),
    "hold_call":   None,
    "stop":        None,
}

# What a policy may see. Ground truth is kept in a separate file so it cannot leak.
LOG_COLUMNS = ["t_s", "temp_c", "temp2_c", "ambient_c", "heater_set_c", "heater_duty", "feed_rpm",
               "spool_set_rpm", "spool_rpm", "spool_duty", "fan_pct", "diameter_mm", "target_mm"]
TRUTH_COLUMNS = ["t_s", "fault_active", "true_temp_c", "true_diameter_mm", "fiber_mm_s", "broken"]


@dataclass
class Result:
    log: list
    truth: list
    actions: list
    meta: dict = field(default_factory=dict)


def simulate(fault=None, policy=None, seed=0, duration=900.0, plant=None, target=0.35, vary=True, start=None, guard=None):
    """Run one simulated draw. policy(rows) -> action name or None, called once per second
    with the log rows so far. The same seed gives the same machine and the same noise.
    start: optional dict of starting settings (feed_rpm, spool_rpm, fan_pct, heater_set_c).
    guard(rows) -> "stop" or None: fixed stop rules (sim/safety_rules.py). Unlike the policy, it keeps
    watching after a call to a person, as it must on the real machine."""
    fault = fault or Fault()
    plant = plant or Plant()
    if vary:
        plant = plant.randomized(random.Random(f"plant{seed}"))
    p = plant
    noise = random.Random(f"noise{seed}")  # drawn a fixed number of times per step, see below

    # 0.12 rpm feed and 31 rpm spool give 0.350 mm by the stock mass-balance formula.
    cmd = dict(feed_rpm=0.12, spool_rpm=31.0, fan_pct=30.0, heater_set_c=95.0)
    if start:
        cmd.update(start)

    def feed_mm_s(rpm):
        return math.pi * p.feed_gear_mm * rpm / 60

    def cooling_length(q, d_mm, v, temp, amb, fan_pct, blocked):
        """Distance for the fiber to freeze: Kase-Matsuo heat transfer, fan as cross-flow. mm."""
        re = max(v / 1000 * d_mm / 1000 / 1.6e-5, 1e-3)
        cross = p.fan_mps * fan_pct / 100 * (1 - blocked)
        nu = 0.42 * re ** (1 / 3) * (1 + (8 * cross / max(v / 1000, 1e-4)) ** 2) ** (1 / 6)
        theta = math.log(max(temp - amb, 1) / max(min(p.freeze_c, temp - 1) - amb, 0.5))
        return 950 * 2200 * q * 1e-9 * max(theta, 0.02) / (math.pi * 0.026 * nu) * 1000

    def neck_volume(length, d_mm):
        """Volume of an exponentially thinning neck (constant-viscosity fiber spinning). mm^3."""
        ratio = max((p.nozzle_mm / d_mm) ** 2, 1.05)
        return math.pi / 4 * p.nozzle_mm ** 2 * p.neck_share * length * (1 - 1 / ratio) / math.log(ratio)

    # Start warmed up and settled.
    t0_c = cmd["heater_set_c"]
    temp = sensed = filtered = previous = t0_c
    x = temp - p.ambient
    duty = x * (1 + p.heater_loss_b * x / 100) / p.heater_gain
    integral = duty / 0.001
    area0 = math.pi / 4 * p.preform_mm ** 2
    q_nominal = q = feed_mm_s(cmd["feed_rpm"]) * area0
    pressure, spool = 1.0, cmd["spool_rpm"]
    v = math.pi * p.spool_mm * spool / 60
    d = math.sqrt(4 * q / (math.pi * v))
    length = length0 = cooling_length(q, d, v, temp, p.ambient, cmd["fan_pct"], 0)
    neck = neck_volume(length, d)
    wander, broken, held, stopped = 0.0, False, False, False
    fiber = [(0.0, d)]   # (distance wound so far, diameter), for the trip to the camera
    wound, tail = 0.0, 0

    res = Result([], [], [], dict(seed=seed, fault=asdict(fault), target_mm=target, plant=asdict(p)))
    last_change = {}

    for step in range(int(duration / DT)):
        t = step * DT
        # Every step draws the same random numbers whatever the fault or policy does, so a
        # faulted run and its healthy twin share identical noise.
        n_temp, n_temp2, n_wander, n_cam, n_rpm = (noise.gauss(0, 1) for _ in range(5))
        u_drop, u_spike, u_spike2 = (noise.random() for _ in range(3))
        n_temp *= p.temp_spike if u_spike < p.temp_spike_share else 1
        n_temp2 *= p.temp_spike if u_spike2 < p.temp_spike_share else 1
        f = lambda name: fault.level(t, name)

        # Heater, with the stock PID (kp 1, ki 0.001, kd 0.05) on the filtered thermistor.
        amb = p.ambient + f("ambient_shift")
        x = temp - amb
        power = 100.0 if f("heater_stuck_on") >= 0.5 else duty  # a stuck switch ignores the PID and the stop
        temp += DT / p.heater_tau * (p.heater_gain * power - x * (1 + p.heater_loss_b * x / 100))
        sensed += DT / p.sensor_tau * (temp - sensed)
        loose = f("thermistor_out")
        reading = (1 - loose) * sensed + loose * amb + f("thermistor_bias") + p.temp_noise * n_temp
        if f("thermistor_open") >= 0.5:
            reading = 0.0
        filtered += DT / (0.5 + DT) * (reading - filtered)
        setpoint = cmd["heater_set_c"] + f("heater_offset")
        error = setpoint - filtered
        integral += error * DT
        duty = error + 0.001 * integral - 0.05 * (filtered - previous) / DT
        duty = 0.0 if stopped else min(100.0, max(0.0, duty))
        previous = filtered

        # Melt: resistance follows viscosity, and high pressure makes the feed slip.
        visc = math.exp(p.activation_j_mol / 8.314 * (1 / (temp + 273.15) - 1 / (t0_c + 273.15)))
        visc *= 1 + 5 * f("feedstock")
        grip_loss = min(0.9, p.slip_gain * max(0.0, pressure - p.slip_start))
        area = area0 * (1 + f("feedstock")) ** 2
        q_in = 0.0 if stopped else feed_mm_s(cmd["feed_rpm"]) * area * (1 - f("feed_slip")) * (1 - grip_loss)
        pressure += DT / p.melt_tau * (q_in / q_nominal - pressure / visc)
        q = q_nominal * max(pressure, 1e-6) / visc

        # Spool motor, then fiber diameter from a volume balance on the neck.
        spool += DT / 0.5 * ((0.0 if stopped else cmd["spool_rpm"]) - spool)
        stalled = f("spool_stall") >= 0.5
        if stalled:
            spool = 0.0
        v = max(math.pi * p.spool_mm * spool / 60 * (1 - f("spool_slip")), 1e-6)
        if v > 0.1 and not broken:
            goal = cooling_length(q, d, v, temp, amb, cmd["fan_pct"], f("fan_blocked"))
            residence = max(neck / max(q, 1e-6), 2.0)
            length += DT / residence * (goal - length)
            new_neck = neck_volume(length, d)
            out = max(q - (new_neck - neck) / DT, 0.02 * q)
            neck = new_neck
            # A longer soft section passes on more disturbance.
            wander += -wander * DT / 8 + math.sqrt(2 * DT / 8) * n_wander
            # Capped: far above the working temperature (an unchecked heater) the melt model means nothing.
            gain = p.diameter_wander * math.sqrt(min(max(length / length0, 0.1), 100))
            target_d = math.sqrt(4 * out / (math.pi * v)) * math.exp(gain * wander)
            target_d = min(target_d, p.nozzle_mm)  # drawn fiber is never wider than the nozzle; stops runaway blow-ups
            d += DT / 1.0 * (target_d - d)
            broken = d < p.break_mm
        else:
            wander += -wander * DT / 8 + math.sqrt(2 * DT / 8) * n_wander

        moving = 0.0 if (broken or v <= 0.1) else v
        wound += moving * DT
        fiber.append((wound, d))
        while tail + 1 < len(fiber) and fiber[tail + 1][0] <= wound - p.camera_distance_mm:
            tail += 1

        if step % LOG_EVERY:
            continue
        seen = fiber[tail][1] * (1 + f("camera_scale")) + p.camera_noise_mm * n_cam
        if broken or u_drop < max(p.camera_drop, f("camera_dropout")):
            seen = 0.0
        r = lambda val, nd=3: round(val, nd)
        res.log.append(dict(
            t_s=r(t, 1), temp_c=r(reading, 2), temp2_c=r(sensed + p.temp_noise * n_temp2, 2), ambient_c=r(amb, 1),
            heater_set_c=r(setpoint, 1), heater_duty=r(duty, 2), feed_rpm=r(cmd["feed_rpm"], 2),
            spool_set_rpm=r(cmd["spool_rpm"], 1), spool_rpm=r(spool + 0.15 * n_rpm, 2),
            spool_duty=r(100.0 if stalled and not stopped else min(100, max(0, p.motor_slope * spool + p.motor_intercept)), 1),
            fan_pct=r(cmd["fan_pct"], 0), diameter_mm=r(max(seen, 0), 4), target_mm=target))
        if f("log_frozen") >= 0.5 and len(res.log) > 1:
            res.log[-1] = dict(res.log[-2], t_s=r(t, 1))
        res.truth.append(dict(
            t_s=r(t, 1), fault_active=int(fault.name != "none" and t >= fault.onset), true_temp_c=r(temp, 2),
            true_diameter_mm=r(0.0 if broken else d, 4), fiber_mm_s=r(moving, 3), broken=int(broken)))

        if guard and not stopped and step % 10 == 0 and guard(res.log) == "stop":
            res.actions.append(dict(t_s=r(t, 1), action="stop", result="done", by="guard"))
            held = stopped = True
        if policy and not held and step % 10 == 0:
            name = policy(res.log)
            if name:
                verdict = _apply(name, cmd, t, last_change)
                res.actions.append(dict(t_s=r(t, 1), action=name, result=verdict))
                held = name in ("hold_call", "stop")
                stopped = name == "stop"
    return res


def _apply(name, cmd, t, last_change):
    """The gate between any policy and the machine. Nothing outside ACTIONS gets through."""
    if name not in ACTIONS:
        return "rejected: not on the action list"
    a = ACTIONS[name]
    if a is None:
        return "done"
    if t - last_change.get(a.setting, -1e9) < a.wait:
        return "rejected: too soon"
    new = round(cmd[a.setting] + a.step, 3)
    if not a.low <= new <= a.high:
        return "rejected: limit"
    cmd[a.setting], last_change[a.setting] = new, t
    return "done"


def rules(rows):
    """A small tier 1 rule table. It sees only log columns. This is the baseline to beat."""
    recent = rows[-40:]  # 20 s
    if len(recent) < 40:
        return None
    if abs(statistics.median(r["temp_c"] - r["temp2_c"] for r in recent)) > 4:
        return "hold_call"  # the thermistors disagree, so a sensor is wrong
    good = [r["diameter_mm"] for r in recent if r["diameter_mm"] > 0.05]
    if len(good) < 20:
        return "hold_call"  # no fiber, or a blind camera
    # Wait for the last speed change to travel to the camera before judging again.
    if any(r["spool_set_rpm"] != recent[-1]["spool_set_rpm"] for r in recent):
        return None
    ratio = statistics.median(good) / recent[-1]["target_mm"]
    return "spool_up" if ratio > 1.05 else "spool_down" if ratio < 0.95 else None


POLICIES = {"none": None, "rules": rules}


def score(res, tolerance=0.10):
    """Out-of-tolerance fiber length after onset, in mm, by true diameter and by camera.
    A frame with no reading counts as out of tolerance for the camera."""
    onset, target, dt = res.meta["fault"]["onset"], res.meta["target_mm"], DT * LOG_EVERY
    true = seen = 0.0
    for row, tr in zip(res.log, res.truth):
        if tr["t_s"] < onset:
            continue
        mm = tr["fiber_mm_s"] * dt
        true += mm * (abs(tr["true_diameter_mm"] / target - 1) > tolerance)
        seen += mm * (abs(row["diameter_mm"] / target - 1) > tolerance)
    after = [a for a in res.actions if a["t_s"] >= onset]
    return dict(bad_mm_true=round(true), bad_mm_camera=round(seen), broke=res.truth[-1]["broken"],
                actions=sum(a["result"] == "done" for a in after),
                called_person=int(any(a["action"] in ("hold_call", "stop") for a in after)),  # a stop always calls
                false_actions=sum(a["result"] == "done" and a["t_s"] < onset for a in res.actions))


def write_csv(path, rows, columns):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def save(res, folder, run_id):
    """The run ID says nothing about the fault, so the log can be handed to a model blind."""
    folder = Path(folder)
    (folder / "truth").mkdir(parents=True, exist_ok=True)
    write_csv(folder / f"{run_id}.csv", res.log, LOG_COLUMNS)
    write_csv(folder / "truth" / f"{run_id}.csv", res.truth, TRUTH_COLUMNS)
    meta = dict(res.meta, simulated=True, actions=res.actions, score=score(res))
    (folder / "truth" / f"{run_id}.json").write_text(json.dumps(meta, indent=1))


def overlay(rows, fault, seed=0):
    """Add a fault's simulated effect to a real healthy log, keeping the real noise.
    Detector tests only: a recorded log cannot respond to an action. Assumes the log was taken
    near the simulator's operating point. Rows need t_s; other LOG_COLUMNS are used if present."""
    start = float(rows[0]["t_s"])
    span = float(rows[-1]["t_s"]) - start + 1
    sick = simulate(fault, seed=seed, duration=span).log
    well = simulate(Fault(), seed=seed, duration=span).log
    out = []
    for row in rows:
        i = min(int((float(row["t_s"]) - start) / (DT * LOG_EVERY)), len(sick) - 1)
        a, b, new = sick[i], well[i], dict(row)
        for c in ("temp_c", "temp2_c", "ambient_c", "heater_set_c", "heater_duty"):
            if new.get(c) not in (None, ""):
                new[c] = round(float(new[c]) + a[c] - b[c], 3)
        if new.get("diameter_mm") not in (None, ""):
            if a["diameter_mm"] == 0 and b["diameter_mm"] > 0:
                new["diameter_mm"] = 0.0
            elif a["diameter_mm"] > 0 and b["diameter_mm"] > 0:
                new["diameter_mm"] = round(float(new["diameter_mm"]) * a["diameter_mm"] / b["diameter_mm"], 4)
        out.append(new)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "overlay"):
        s = sub.add_parser(name)
        if name == "overlay":
            s.add_argument("log")
        s.add_argument("--fault", choices=FAULTS, default="none")
        s.add_argument("--severity", type=float)
        s.add_argument("--onset", type=float, default=200)
        s.add_argument("--seed", type=int, default=0)
        s.add_argument("--out", required=True)
        if name == "run":
            s.add_argument("--policy", choices=POLICIES, default="none")
    s = sub.add_parser("dataset", help="random faults, severities and onsets, no policy")
    s.add_argument("--runs", type=int, default=100)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", required=True)
    s = sub.add_parser("compare", help="each fault, policy off against policy on")
    s.add_argument("--seeds", type=int, default=10)
    s.add_argument("--policy", choices=POLICIES, default="rules")
    a = ap.parse_args()

    if a.cmd == "run":
        res = simulate(Fault(a.fault, a.severity, a.onset), POLICIES[a.policy], a.seed)
        save(res, a.out, f"run{a.seed:04d}")
        print(json.dumps(score(res)))
    elif a.cmd == "overlay":
        with open(a.log, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        write_csv(a.out, overlay(rows, Fault(a.fault, a.severity, a.onset), a.seed), list(rows[0]))
    elif a.cmd == "dataset":
        rng = random.Random(a.seed)
        for i in range(a.runs):
            name = rng.choice(list(FAULTS))
            fault = Fault(name, FAULTS[name][1] * rng.uniform(0.3, 1.1 if name in ("fan_blocked", "camera_dropout") else 1.5),
                          rng.uniform(100, 400))
            save(simulate(fault, seed=a.seed * 100000 + i), a.out, f"run{i:04d}")
        print(f"{a.runs} runs in {a.out}, answers in {a.out}/truth")
    else:
        print(f"Simulated out-of-tolerance fiber after onset, mean of {a.seeds} runs (mm)")
        print(f"{'fault':16}{'no action':>10}{a.policy:>10}{'broke':>12}{'called':>8}{'false':>7}")
        for name in FAULTS:
            off = [score(simulate(Fault(name), None, s)) for s in range(a.seeds)]
            on = [score(simulate(Fault(name), POLICIES[a.policy], s)) for s in range(a.seeds)]
            m = lambda rs, k: statistics.fmean(r[k] for r in rs)
            print(f"{name:16}{m(off, 'bad_mm_true'):10.0f}{m(on, 'bad_mm_true'):10.0f}"
                  f"{sum(r['broke'] for r in off):6d}->{sum(r['broke'] for r in on):<4d}"
                  f"{sum(r['called_person'] for r in on):7d}{m(on, 'false_actions'):7.1f}")


if __name__ == "__main__":
    main()
