"""Fit the simulator's heater model to real FrED logs (stock CSV format).

    python3 sim/fit_heater.py DATA_DIR

Model:  tau * dT/dt = K*duty - x*(1 + b*x/100),  x = T - T_amb,  thermistor lags T by tau_s.
The b term is heat loss growing with temperature (radiation, natural convection).
The model runs open loop: it sees only the logged heater duty, never the
measured temperature, apart from the starting value.
Fits on TRAIN. The CHECK logs are never fitted. (test_set is a slice of bad_train_4,
so bad_train_4 is left out of both.)
"""
import csv
import math
import statistics
import sys
from pathlib import Path


TRAIN = ("step_PWM10", "training_data0", "training_data1")
CHECK = ("test_set", "train_0", "bad_train_1", "bad_train_2", "bad_train_3", "bad_train_5")


def read_heater(path):
    """Return [(t, temperature, duty)] from the TEMPERATURE DATA table, about 1 per second."""
    rows, header = [], None
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.reader(f):
            if not any(r):
                if header:
                    break
                continue
            if r[0].startswith("Timestamp"):
                header = r
            elif header:
                rows.append(r)
    ti, di = header.index("Temperature (C)"), next(
        i for i, h in enumerate(header) if h in ("Temperature Duty Cycle %", "Temperature PID output"))
    buckets = {}
    for r in rows:
        try:
            buckets.setdefault(int(float(r[0])), []).append((float(r[ti]), float(r[di])))
        except (ValueError, IndexError):
            continue
    # The median rejects the one-sample ADC spikes; the mean keeps the average heater power.
    return [(t, statistics.median(a for a, _ in b), statistics.fmean(d for _, d in b))
            for t, b in sorted(buckets.items())]


def predict(data, p):
    K, tau, tau_s, amb, b = p
    T = Ts = data[0][1]
    out, last = [], data[0][0]
    for t, _, duty in data:
        for _ in range(min(t - last, 30)):
            x = T - amb
            T += (K * duty - x * (1 + b * x / 100)) / tau
            Ts += (T - Ts) * (1 - math.exp(-1 / tau_s))
        last = t
        out.append(Ts)
    return out


def rmse(data, p):
    return math.sqrt(statistics.fmean((a - m) ** 2 for a, (_, m, _) in zip(predict(data, p), data)))


def fit(sets, p=(6.0, 600.0, 5.0, 23.0, 0.1)):
    """Coordinate search. Five parameters and a smooth error surface, so this is enough."""
    p, step = list(p), [0.5, 100.0, 2.0, 2.0, 0.1]
    cost = lambda q: sum(rmse(d, q) for d in sets)
    best = cost(p)
    while step[0] > 0.005:
        moved = False
        for i in range(5):
            for s in (step[i], -step[i]):
                q = list(p)
                q[i] += s
                if q[0] > 0 and q[1] > 10 and q[2] > 0.5 and 15 < q[3] < 32 and q[4] >= 0 and (c := cost(q)) < best:
                    p, best, moved = q, c, True
                    break
        if not moved:
            step = [s / 2 for s in step]
    return p


if __name__ == "__main__":
    d = Path(sys.argv[1])
    p = fit([read_heater(d / (n + ".csv")) for n in TRAIN])
    print("K=%.2f C per %% duty, tau=%.0f s, sensor lag=%.1f s, ambient=%.1f C, b=%.2f" % tuple(p))
    for group, names in (("fitted", TRAIN), ("check", CHECK)):
        for n in names:
            data = read_heater(d / (n + ".csv"))
            # Re-fit only the heater gain, to see how far one session differs from another.
            k = min((rmse(data, [p[0] * s / 100, *p[1:]]), s) for s in range(70, 131))
            print("%-6s %-15s RMSE %5.2f C | best gain for this log %3d%% -> RMSE %.2f C"
                  % (group, n, rmse(data, p), k[1], k[0]))
