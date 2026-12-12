"""How far below the nozzle a FrED fiber freezes, with and without the cooling fans.

Hand calculation, not a measurement. Run:
    python3 sim/fiber_cooling.py                       # defaults: glue stick, 0.35 mm, 18.5 cm to the pulley
    python3 sim/fiber_cooling.py --diameter 0.4 --spool-rpm 20 --pulley-mm 185 --air 0 1 2 3

Model (steady fiber line, one temperature across the fiber):
    energy along the line:  rho*c*Q * dT/dx = -h * pi*d * (T - T_air)
    freeze length:          L = rho*c*Q * ln((T0 - Ta)/(Tf - Ta)) / (pi * d * h)
Q is the plastic volume per second, the same at every point of the line. Convection h grows as 1/d, so
h*d hardly depends on the radius: the freeze *distance* is set mostly by throughput Q and the air, not by
the radius. The radius sets the freeze *time* and whether "one temperature across the fiber" holds (Biot).

Every input is tagged: DATASHEET (generic EVA), REPO (our logs or stock FrED constants), GUESS.
"""
import argparse
import math
from dataclasses import dataclass

SIGMA = 5.670e-8  # W/m2K4


@dataclass
class Glue:
    """Typical EVA hot-melt glue stick. Generic EVA values; a real stick's datasheet may differ."""
    rho: float = 950.0       # DATASHEET kg/m3 (EVA 920-950)
    c: float = 2300.0        # DATASHEET J/kgK (NETZSCH, EVA)
    k: float = 0.35          # DATASHEET W/mK (NETZSCH, EVA; tackified glue is likely lower, ~0.2-0.3)
    latent: float = 75e3     # DATASHEET J/kg, total heat of fusion, melting peaks near 51 and 87 C
    emissivity: float = 0.9  # GUESS, typical polymer


@dataclass
class Air:
    k: float = 0.027         # W/mK at ~50 C film temperature
    nu: float = 1.8e-5       # m2/s
    pr: float = 0.71
    beta: float = 1 / 323    # 1/K


def nu_forced(re, air=Air()):
    """Churchill-Bernstein, cylinder in cross-flow (valid for Re*Pr > 0.2)."""
    if re <= 0:
        return 0.0
    pr = air.pr
    return 0.3 + 0.62 * re ** 0.5 * pr ** (1 / 3) / (1 + (0.4 / pr) ** (2 / 3)) ** 0.25 \
        * (1 + (re / 282000) ** (5 / 8)) ** (4 / 5)


def nu_natural(d, dT, air=Air()):
    """Morgan, thin horizontal cylinder, Ra 1e-10..1e2. Our fiber is vertical: treat as approximate."""
    ra = 9.81 * air.beta * max(dT, 0.1) * d ** 3 / (air.nu * air.nu / air.pr)
    if ra < 1e-2:
        return 0.675 * ra ** 0.058
    return 1.02 * ra ** 0.148


def nu_axial(v, d, air=Air()):
    """Kase-Matsuo, fiber moving along its own axis through still air."""
    return 0.42 * max(v * d / air.nu, 1e-6) ** (1 / 3)


def heat_transfer(d, v, air_speed, t_surf, t_air, glue=Glue(), air=Air()):
    """Return (h_total, h_convection, h_radiation) in W/m2K for a fiber of diameter d (m)."""
    nu_f = (nu_forced(air_speed * d / air.nu) ** 3 + nu_axial(v, d) ** 3) ** (1 / 3)
    nu_mixed = (nu_f ** 3 + nu_natural(d, t_surf - t_air) ** 3) ** (1 / 3)  # Churchill mixing rule
    h_conv = nu_mixed * air.k / d
    ts, ta = t_surf + 273.15, t_air + 273.15
    h_rad = glue.emissivity * SIGMA * (ts * ts + ta * ta) * (ts + ta)
    return h_conv + h_rad, h_conv, h_rad


def freeze(d_mm, v_mm_s, air_speed, t0=95.0, t_freeze=66.0, t_air=23.0, glue=Glue()):
    """Freeze time (s) and distance (mm) for the finished fiber, plus Biot number and h."""
    d, v = d_mm / 1000, v_mm_s / 1000
    h, h_conv, h_rad = heat_transfer(d, v, air_speed, (t0 + t_freeze) / 2, t_air, glue)
    biot = h * (d / 2) / glue.k
    h_eff = 1 / (1 / h + (d / 2) / (4 * glue.k))   # core lags the surface a little when Biot ~ 0.1
    theta = math.log((t0 - t_air) / (t_freeze - t_air))
    tau = glue.rho * glue.c * d / (4 * h_eff)
    t = tau * theta
    # Upper bound if ALL the heat of fusion had to leave before the fiber counts as frozen.
    t_latent = glue.rho * glue.latent * d / (4 * h_eff * (t_freeze - t_air))
    return dict(h=h, h_conv=h_conv, h_rad=h_rad, biot=biot, tau=tau, t=t, mm=t * v_mm_s,
                mm_latent=(t + t_latent) * v_mm_s)


def take_up_mm_s(spool_rpm, spool_mm=15.2):
    """REPO: spool diameter from fred-device Spooler.diameter_to_rpm."""
    return math.pi * spool_mm * spool_rpm / 60


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--diameter", type=float, default=0.35, help="finished fiber, mm (REPO target)")
    ap.add_argument("--spool-rpm", type=float, default=31.0, help="REPO recipe")
    ap.add_argument("--nozzle-c", type=float, default=95.0, help="REPO setpoint from our heater logs")
    ap.add_argument("--air-c", type=float, default=23.0)
    ap.add_argument("--freeze-c", type=float, nargs="+", default=[51.0, 66.0, 83.0],
                    help="GUESS range: EVA melting peaks 51 and 66-87 C, one stick's softening point 83 C")
    ap.add_argument("--air", type=float, nargs="+", default=[0, 0.5, 1, 2, 4],
                    help="air speed across the fiber, m/s (GUESS until measured)")
    ap.add_argument("--pulley-mm", type=float, default=185.0, help="nozzle to first pulley (measured by Hung's team)")
    a = ap.parse_args()

    v = take_up_mm_s(a.spool_rpm)
    q = math.pi / 4 * a.diameter ** 2 * v
    print(f"Fiber {a.diameter} mm at {v:.1f} mm/s, throughput {q:.2f} mm3/s, nozzle {a.nozzle_c} C, "
          f"room {a.air_c} C, first pulley at {a.pulley_mm:.0f} mm")
    print("Finished-fiber diameter used along the whole line; the thick neck near the nozzle changes h*d "
          "only a little.\n")
    print(f"{'air m/s':>7} {'freeze C':>8} {'h W/m2K':>8} {'Biot':>5} {'time s':>6} {'dist mm':>7} "
          f"{'+latent':>7}  margin to pulley")
    for tf in a.freeze_c:
        for u in a.air:
            r = freeze(a.diameter, v, u, a.nozzle_c, tf, a.air_c)
            margin = a.pulley_mm / r["mm"]
            note = f"{margin:4.1f}x" + ("" if r["mm_latent"] < a.pulley_mm else "  (not if latent heat counts)")
            print(f"{u:7.1f} {tf:8.0f} {r['h']:8.0f} {r['biot']:5.2f} {r['t']:6.2f} {r['mm']:7.0f} "
                  f"{r['mm_latent']:7.0f}  {note}")
        print()


if __name__ == "__main__":
    main()
