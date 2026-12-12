"""Shared by the fleet agent (on each Pi) and the hub (on host-pi).

Pure Python, no hardware imports, so it can be unit-tested anywhere.
Holds: the fleet list, MQTT topic names, the thermistor formula copied from
fred-device/extruder.py, the action allow-list with who may run what, command
checks, and the start-button arming state machine.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

AGENT_VERSION = "0.1.0"

# name -> wired address on the gigabit switch. host-pi is the hub, not a FrED machine.
FLEET = {
    "hung-pi": "10.0.0.1",
    "isaac-pi": "10.0.0.2",
    "baran-pi": "10.0.0.3",
    "yoon-pi": "10.0.0.4",
    "host-pi": "10.0.0.5",
}
HUB = "host-pi"
FRED_MACHINES = [p for p in FLEET if p != HUB]

# BCM pins the stock app drives (docs/WIRING.md section 4). Stop holds these LOW.
PIN_HEATER = 6
PIN_SPOOL_PWM = 5
PIN_FAN = 13
PIN_STEP = 20
STOP_PINS = (PIN_HEATER, PIN_SPOOL_PWM, PIN_FAN, PIN_STEP)
# Presence button for remote start: GPIO23 (header pin 16) to GND, internal pull-up, active low.
PIN_PRESENCE = 23
ARM_WINDOW_S = 30.0

# Commands older than this are refused (stops a delayed or replayed message from acting).
MAX_COMMAND_AGE_S = 30.0


def topic(pi: str, kind: str) -> str:
    """fred/<pi>/<kind>: telemetry, online, cmd, reply, snapshot, file."""
    return f"fred/{pi}/{kind}"


# ---------------------------------------------------------------- thermistor
# Same constants and formula as fred-device/extruder.py Thermistor (lines 86-118).
T_REF_K = 298.15
R_REF_OHM = 100_000.0
BETA_K = 3977.0
V_SUPPLY = 3.3
R_FIXED_OHM = 100_000.0


def thermistor_c(volts: float) -> float | None:
    """CH0 volts -> degrees C. None where the stock app would return 0 (open or shorted)."""
    if volts is None or volts < 0.0001 or volts >= V_SUPPLY:
        return None
    resistance = (V_SUPPLY - volts) * R_FIXED_OHM / volts
    ln = math.log(resistance / R_REF_OHM)
    return 1.0 / (ln / BETA_K + 1.0 / T_REF_K) - 273.15


# ---------------------------------------------------------------- roles and actions
ROLES = ("admin", "operator", "viewer", "kiosk")
ALL = frozenset(ROLES)
OPS = frozenset({"admin", "operator"})


@dataclass(frozen=True)
class Action:
    name: str
    roles: frozenset
    label: str
    hardware: bool = False          # can move a motor or heat something
    refuse_while_app: bool = False  # refused while the FrED app is running
    timeout_s: float = 10.0
    machines_only: bool = False     # only on FrED machines, not the hub


ACTIONS = {a.name: a for a in [
    Action("snapshot", ALL, "Camera photo", refuse_while_app=True, timeout_s=15, machines_only=True),
    Action("stop", ALL, "Stop", timeout_s=12, machines_only=True),
    Action("checks", OPS, "Run checks", timeout_s=20),
    Action("list_logs", OPS, "List run logs"),
    Action("get_log", OPS, "Download log", timeout_s=30),
    Action("reboot", OPS, "Reboot", refuse_while_app=True),
    Action("start_app", OPS, "Start FrED app", hardware=True, refuse_while_app=True,
           timeout_s=ARM_WINDOW_S + 20, machines_only=True),
    Action("cancel_arm", OPS, "Cancel start", machines_only=True),
    # One step of a model switch (fleet/agent/model_unit.py). Allowed while the FrED app or fred-core runs (Hung,
    # 9 Dec 2026): it only stops and starts model services and touches no pins, camera or outputs.
    Action("llm_model", OPS, "Change model", timeout_s=120),
]}
# Only the hub's own code may send these: its checks (fleet/hub/model_switch.py) cover all the Pis at once.
HUB_ONLY = frozenset({"llm_model"})


def public_action(name) -> str:
    """A name asked for over the web: hub-only actions look like unknown ones."""
    return "" if str(name) in HUB_ONLY else str(name or "")


def allowed(role: str, action: str) -> bool:
    a = ACTIONS.get(action)
    return bool(a) and role in a.roles


def check_command(cmd: dict, now: float, seen_ids: set, is_machine: bool = True) -> str | None:
    """Return None if the command may run, else a plain-words reason. Runs on the agent."""
    if not isinstance(cmd, dict):
        return "Not a command."
    a = ACTIONS.get(cmd.get("action"))
    if a is None:
        return f"Unknown action {cmd.get('action')!r}."
    if a.machines_only and not is_machine:
        return f"{a.label} only works on a FrED machine."
    role = cmd.get("role")
    if role not in a.roles:
        return f"{role or 'unknown'} may not {a.label.lower()}."
    if not cmd.get("user"):
        return "Command has no user."
    cid = cmd.get("id")
    if not cid or not isinstance(cid, str):
        return "Command has no id."
    if cid in seen_ids:
        return "Command already handled."
    ts = cmd.get("ts")
    # Stop is always safe, so a wrong clock on the Pi must never block it (the id check still
    # stops a replay). Every other action must be fresh.
    if a.name != "stop" and (not isinstance(ts, (int, float)) or abs(now - ts) > MAX_COMMAND_AGE_S):
        return "Command is too old or the clocks disagree."
    return None


# ---------------------------------------------------------------- start-button arming
@dataclass
class Arming:
    """Remote start needs a second step within `window` seconds (stock app: the GPIO23 press; fred-core: the second
    touchscreen press).

    idle -> armed(user, deadline) -> pressed -> idle (the caller starts the app)
                                  -> expired -> idle
    A press seen while idle does nothing. Only one arming at a time per machine.
    """
    state: str = "idle"
    user: str | None = None
    cmd_id: str | None = None
    deadline: float = 0.0
    log: list = field(default_factory=list)
    window: float = ARM_WINDOW_S

    def arm(self, user: str, cmd_id: str, now: float) -> str | None:
        if self.state == "armed" and now < self.deadline:
            return f"Already waiting for {self.user} to press the button."
        self.state, self.user, self.cmd_id = "armed", user, cmd_id
        self.deadline = now + self.window
        self.log.append((now, "armed", user))
        return None

    def press(self, now: float) -> bool:
        """Call on a falling edge of the presence button. True means: start now."""
        if self.state == "armed" and now <= self.deadline:
            self.state = "pressed"
            self.log.append((now, "pressed", self.user))
            return True
        return False

    def tick(self, now: float) -> bool:
        """True once when the window runs out with no press."""
        if self.state == "armed" and now > self.deadline:
            self.state = "expired"
            self.log.append((now, "expired", self.user))
            return True
        return False

    def cancel(self, now: float) -> None:
        if self.state == "armed":
            self.log.append((now, "cancelled", self.user))
        self.reset()

    def reset(self) -> None:
        self.state, self.user, self.cmd_id, self.deadline = "idle", None, None, 0.0

    def remaining(self, now: float) -> float:
        return max(0.0, self.deadline - now) if self.state == "armed" else 0.0


def now() -> float:
    return time.time()
