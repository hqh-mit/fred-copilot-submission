"""fred-agent: runs on each Pi. Publishes telemetry to the hub and runs allow-listed commands.

Runs as root (so Stop works whoever started the FrED app), but it has no way to run an
arbitrary command: every action is a fixed function below, and each command is checked
again here (fleet.common.check_command) even though the hub checked it already.

Hardware rules:
- The ADC (MCP3008 CH0) and the camera are touched only while the FrED app is NOT running,
  because the app holds D8 as its chip select and /dev/video0.
- Stop: SIGTERM then SIGKILL the app, then hold heater/spool/fan/step pins LOW with pinctrl.
- Start: only after a fresh press of the button on GPIO23 within 30 s of the request.

Config comes from the environment (see deploy/agent.env.example).
"""
from __future__ import annotations

import collections
import glob
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from fleet import common as C
from fleet.agent import model_unit, party_lights, storage_scan

log = logging.getLogger("fred-agent")

MAX_FILE_BYTES = 20 * 1024 * 1024
ADC_PERIOD_S = 5.0
TELEMETRY_PERIOD_S = 2.0
SLOW_PERIOD_S = 30.0
STORAGE_PERIOD_S = 600.0   # what-is-on-this-Pi scan (fleet/agent/storage_scan.py)
PRESS_SAMPLES = 3   # 3 samples 50 ms apart: the button must stay down about 150 ms


def _run(args: list[str], timeout: float = 5.0) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def decode_throttled(raw: str) -> dict:
    """'throttled=0x80000' -> flags. Bits from the Raspberry Pi docs."""
    m = re.search(r"0x([0-9a-fA-F]+)", raw or "")
    if not m:
        return {"raw": None}
    v = int(m.group(1), 16)
    bits = {0: "undervolt_now", 1: "capped_now", 2: "throttled_now", 3: "softtemp_now",
            16: "undervolt_since_boot", 17: "capped_since_boot", 18: "throttled_since_boot",
            19: "softtemp_since_boot"}
    return {"raw": hex(v), **{name: bool(v >> b & 1) for b, name in bits.items()}}


def parse_pinctrl(out: str) -> dict:
    """`pinctrl get` lines -> {pin: {mode, level}}. Handles both
    ' 5: ip    pn | lo // GPIO5 = input' and ' 6: op dl pn | lo // GPIO6 = output'."""
    states = {}
    for line in (out or "").splitlines():
        m = re.match(r"\s*(\d+):\s+(\w+)\b[^|]*\|\s*(hi|lo)\b", line)
        if m:
            states[int(m.group(1))] = {"mode": m.group(2), "level": m.group(3)}
    return states


# States in which `systemctl is-active` says fred-core holds nothing. "unknown": the unit isn't installed.
CORE_STOPPED_STATES = ("inactive", "failed", "unknown")


def core_state_running(state: str) -> bool:
    """`systemctl is-active fred-core` output -> may fred-core hold the hardware? Anything but a clear stopped state
    counts as running: "activating" (starting, or waiting to restart), "deactivating" (its stop is still running)
    and "reloading" all may hold the pins. No answer (systemctl timed out) also counts: skipping one ADC read or
    refusing a start is safe, two programs on the same pins is not."""
    return (state or "").strip() not in CORE_STOPPED_STATES


# ------------------------------------------------------------------ hardware

def close_spi_file(spi) -> None:
    """Close the device file under a Blinka busio.SPI (busio.SPI._spi -> generic Linux SPI._spi -> PureIO SPI.handle).
    Never raises: a reading must not fail because of the clean-up."""
    try:
        inner = getattr(getattr(spi, "_spi", None), "_spi", None)
        fd = getattr(inner, "handle", None)
        if isinstance(fd, int) and fd >= 0:
            os.close(fd)
            inner.handle = -1
    except Exception:  # noqa: BLE001
        pass

class Hardware:
    """Real Pi hardware. Tests use a fake with the same methods."""

    def __init__(self, owner: str, fred_dir: str):
        self.owner = owner
        self.fred_dir = Path(fred_dir)
        self._presence_ready = False

    # --- fred-core (headless FrED core, fleet/core/fred_core.py)
    def core_running(self) -> bool:
        """True unless fred-core.service is surely stopped: it holds the ADC, encoder and camera."""
        return core_state_running(_run(["systemctl", "is-active", "fred-core"], timeout=3))

    # --- FrED app process
    def app_pids(self) -> list[int]:
        """PIDs of a running FrED app: a python process whose argv ends in main.py under fred-device."""
        pids = []
        for d in glob.glob("/proc/[0-9]*"):
            try:
                argv = Path(d, "cmdline").read_bytes().split(b"\0")
                argv = [a.decode(errors="replace") for a in argv if a]
                if not argv or "python" not in os.path.basename(argv[0]):
                    continue
                if not any(a.endswith("main.py") for a in argv[1:]):
                    continue
                try:
                    cwd = os.readlink(Path(d, "cwd"))
                except OSError:
                    cwd = ""
                if "fred-device" in cwd or any("fred-device" in a for a in argv):
                    pids.append(int(os.path.basename(d)))
            except (OSError, ValueError):
                continue
        return pids

    def start_app(self) -> str:
        """Start the stock app in the owner's desktop session, so it shows on the screen and VNC.

        It runs under the owner's systemd user manager, not under this agent, so restarting
        the agent never kills a run.
        """
        dev = self.fred_dir / "fred-device"
        py = self.fred_dir / "fred-venv" / "bin" / "python"
        if not (dev / "main.py").exists() or not py.exists():
            raise RuntimeError(f"FrED app not found in {dev}")
        args = ["systemd-run", "--user", f"--machine={self.owner}@.host", "--unit=fred-app",
                "--collect", "--quiet", f"--property=WorkingDirectory={dev}", str(py), "main.py"]
        r = subprocess.run(args, capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "systemd-run failed")
        return "fred-app"

    def kill_app(self, grace_s: float = 3.0) -> list[int]:
        pids = self.app_pids()
        _run(["systemctl", "--user", f"--machine={self.owner}@.host", "stop", "fred-app"], timeout=grace_s + 2)
        for pid in self.app_pids():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        end = time.time() + grace_s
        while time.time() < end and self.app_pids():
            time.sleep(0.1)
        for pid in self.app_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.2)
        return pids

    # --- pins
    def pins_low(self, pins) -> list[int]:
        """Drive every pin LOW. One failing pin never stops the others. Returns the pins that failed."""
        failed = []
        for p in pins:
            try:
                r = subprocess.run(["pinctrl", "set", str(p), "op", "dl"], capture_output=True, timeout=5)
                if r.returncode != 0:
                    failed.append(p)
            except (OSError, subprocess.SubprocessError):
                failed.append(p)
        return failed

    def pin_states(self, pins) -> dict:
        return parse_pinctrl(_run(["pinctrl", "get", ",".join(str(p) for p in pins)]))

    def presence_level(self) -> int | None:
        if not self._presence_ready:
            subprocess.run(["pinctrl", "set", str(C.PIN_PRESENCE), "ip", "pu"], capture_output=True, timeout=5)
            self._presence_ready = True
            time.sleep(0.01)
        out = _run(["pinctrl", "lev", str(C.PIN_PRESENCE)], timeout=2)
        return int(out) if out in ("0", "1") else None

    # --- sensors
    def read_ch0_volts(self) -> float:
        """Read MCP3008 CH0 the same way the app does (Blinka, D8 as chip select), then release."""
        import board, busio, digitalio  # noqa: E401  (from fred-venv)
        import adafruit_mcp3xxx.mcp3008 as MCP
        from adafruit_mcp3xxx.analog_in import AnalogIn
        spi = busio.SPI(clock=board.SCK, MISO=board.MISO, MOSI=board.MOSI)
        cs = digitalio.DigitalInOut(board.D8)
        try:
            ch = AnalogIn(MCP.MCP3008(spi, cs), MCP.P0)
            vals = sorted(ch.voltage for _ in range(10))
            return vals[len(vals) // 2]
        finally:
            # Blinka's SPI.deinit() only drops its object: the /dev/spidev0.0 file that Adafruit_PureIO opened with
            # os.open() stays open. One leaked file per reading filled the agent's 1024 limit, and every FrED then
            # reported "ADC read failed: Too many open files" (seen live on 4 Dec 2026). Close it ourselves.
            close_spi_file(spi)
            for obj in (cs, spi):
                try:
                    obj.deinit()
                except Exception:
                    pass

    def camera_present(self) -> bool:
        return os.path.exists("/dev/video0")

    def snapshot_jpeg(self) -> bytes:
        import cv2
        cap = cv2.VideoCapture(0)
        try:
            if not cap.isOpened():
                raise RuntimeError("camera did not open")
            frame = None
            for _ in range(6):  # let auto-exposure settle
                ok, f = cap.read()
                if ok:
                    frame = f
            if frame is None:
                raise RuntimeError("camera gave no frame")
            h, w = frame.shape[:2]
            if w > 640:
                frame = cv2.resize(frame, (640, int(h * 640 / w)))
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if not ok:
                raise RuntimeError("JPEG encode failed")
            return buf.tobytes()
        finally:
            cap.release()

    def cpu_c(self) -> float | None:
        try:
            return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000.0
        except (OSError, ValueError):
            return None

    def throttled(self) -> dict:
        return decode_throttled(_run(["vcgencmd", "get_throttled"]))

    def system(self) -> dict:
        mem = {}
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0])
        except (OSError, ValueError):
            pass
        du = shutil.disk_usage("/")
        try:
            uptime = float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError):
            uptime = None
        total = mem.get("MemTotal") or 0
        return {
            "load1": round(os.getloadavg()[0], 2),
            "mem_used_pct": round(100 * (1 - mem.get("MemAvailable", 0) / total), 1) if total else None,
            "disk_used_pct": round(100 * du.used / du.total, 1),
            "uptime_s": uptime,
        }

    def network(self) -> dict:
        eth = _run(["ip", "-4", "-br", "addr", "show", "eth0"]).split()
        return {
            "eth0": eth[2].split("/")[0] if len(eth) > 2 else None,
            "eth0_up": len(eth) > 1 and eth[1] == "UP",
            "wifi": _run(["iwgetid", "-r"]) or None,
            "tailscale": (_run(["tailscale", "ip", "-4"]).splitlines() or [None])[0],
        }

    def i2c_scan(self) -> list[str] | None:
        if not shutil.which("i2cdetect"):
            return None
        out = _run(["i2cdetect", "-y", "1"], timeout=10)
        return re.findall(r"\b([0-7][0-9a-f])\b", "\n".join(l.split(":", 1)[1] for l in out.splitlines()[1:] if ":" in l))

    def log_roots(self) -> dict:
        return {"srv": Path("/srv/fred"), "app": self.fred_dir / "fred-device"}

    def reboot(self) -> None:
        subprocess.Popen(["systemctl", "reboot"])


# ------------------------------------------------------------------ agent
class Agent:
    def __init__(self, name: str, hw, publish, is_machine: bool, clock=time.time):
        self.name = name
        self.hw = hw
        self.model_host = model_unit.Host()     # systemd on this Pi, for model switches (tests replace it)
        self.publish = publish  # publish(kind, payload_bytes_or_dict, retain=False)
        self.is_machine = is_machine
        self.clock = clock
        self.arming = C.Arming()
        self.lock = threading.Lock()        # serialises ADC, camera and start
        self.seen: set[str] = set()
        self.seen_order: collections.deque = collections.deque()
        self.stop_epoch = 0   # bumped by every Stop; a start that overlaps a Stop undoes itself
        self.adc: dict | None = None
        self.adc_note = "not read yet"
        self.slow: dict = {}
        self.last_slow = 0.0
        self.last_adc = 0.0
        self.last_stop: dict | None = None
        self.stop_pins_held = False

    # --- replies
    def reply(self, cmd: dict, ok: bool, final: bool = True, **body) -> None:
        self.publish("reply", {"id": cmd.get("id"), "action": cmd.get("action"), "ok": ok,
                               "final": final, "ts": self.clock(), **body})

    # --- telemetry
    def poll_adc(self, app_running: bool) -> None:
        if not self.is_machine:
            return
        if app_running:
            self.adc_note = "FrED app is running: temperature is in the app (open VNC)"
            return
        if getattr(self.hw, "core_running", lambda: False)():
            # fred-core owns the ADC chip select; its own telemetry carries the temperature.
            self.adc_note = "fred-core is running: temperature is in its telemetry"
            return
        if self.clock() - self.last_adc < ADC_PERIOD_S:
            return
        self.last_adc = self.clock()
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.hw.app_pids():          # app started since the last check
                return
            v = self.hw.read_ch0_volts()
            t = C.thermistor_c(v)
            self.adc = {"volts": round(v, 4), "temp_c": None if t is None else round(t, 2), "ts": self.clock()}
            self.adc_note = "" if t is not None else "thermistor open or shorted"
        except Exception as e:  # noqa: BLE001  a sensor fault must not stop telemetry
            self.adc = None
            self.adc_note = f"ADC read failed: {e}"
        finally:
            self.lock.release()

    def telemetry(self) -> dict:
        now = self.clock()
        pids = self.hw.app_pids() if self.is_machine else []
        self.poll_adc(bool(pids))
        if now - self.last_slow > SLOW_PERIOD_S:
            self.slow = {"throttled": self.hw.throttled(), "net": self.hw.network()}
            self.last_slow = now
        return {
            "pi": self.name, "ts": now, "agent": C.AGENT_VERSION, "machine": self.is_machine,
            "app_running": bool(pids), "app_pids": pids,
            "adc": self.adc if not pids else None, "adc_note": self.adc_note,
            "cpu_c": self.hw.cpu_c(), "camera": self.hw.camera_present() if self.is_machine else None,
            **self.hw.system(), **self.slow,
            "arm": {"state": self.arming.state, "user": self.arming.user,
                    "remaining_s": round(self.arming.remaining(now), 1)},
            "last_stop": self.last_stop, "stop_pins_held": self.stop_pins_held,
        }

    # --- commands
    def handle(self, cmd: dict) -> None:
        reason = C.check_command(cmd, self.clock(), self.seen, self.is_machine)
        if reason:
            log.warning("refused %s: %s", cmd.get("action"), reason)
            self.reply(cmd if isinstance(cmd, dict) else {}, False, error=reason)
            return
        self.seen.add(cmd["id"])
        self.seen_order.append(cmd["id"])
        while len(self.seen_order) > 5000:      # forget the oldest ids first
            self.seen.discard(self.seen_order.popleft())
        action = C.ACTIONS[cmd["action"]]
        log.info("%s by %s (%s)", action.name, cmd["user"], cmd["role"])
        if action.refuse_while_app and self.hw.app_pids():
            self.reply(cmd, False, error=f"{action.label} is refused while the FrED app is running.")
            return
        if action.refuse_while_app and getattr(self.hw, "core_running", lambda: False)():
            # fred-core holds the camera and the outputs: a snapshot, the stock app or a reboot would fight it.
            self.reply(cmd, False, error=f"{action.label} is refused while fred-core is running.")
            return
        try:
            getattr(self, "do_" + action.name)(cmd)
        except Exception as e:  # noqa: BLE001  report every failure to the person
            log.exception("%s failed", action.name)
            self.reply(cmd, False, error=f"{action.label} failed: {e}")

    def do_stop(self, cmd: dict) -> None:
        """Every step runs even if an earlier one fails: pins LOW, close the app, pins LOW again
        (the app's PWM threads could have driven them until it died), then read back."""
        problems = []
        self.stop_epoch += 1          # first: any start in flight will see this and undo itself
        self.arming.cancel(self.clock())
        try:
            self.hw.pins_low(C.STOP_PINS)
        except Exception as e:  # noqa: BLE001
            problems.append(f"first pins LOW: {e}")
        killed = []
        try:
            killed = self.hw.kill_app()
        except Exception as e:  # noqa: BLE001
            problems.append(f"closing the app: {e}")
        try:
            failed = self.hw.pins_low(C.STOP_PINS) or []
            if failed:
                problems.append(f"pinctrl failed on GPIO {', '.join(map(str, failed))}")
        except Exception as e:  # noqa: BLE001
            problems.append(f"pins LOW: {e}")
        self.stop_pins_held = True
        # The actions above happen at once. Before answering, wait (bounded) for any start that was
        # in flight to finish undoing itself, so "off" in the reply is true when it is sent.
        if self.lock.acquire(timeout=8):   # stays under the hub's 12 s wait for a Stop answer
            self.lock.release()
        else:
            problems.append("a start was still in progress")
        if self.hw.app_pids():
            try:
                self.hw.kill_app()
                self.hw.pins_low(C.STOP_PINS)
            except Exception as e:  # noqa: BLE001
                problems.append(f"closing a late start: {e}")
        try:
            states = self.hw.pin_states(C.STOP_PINS)
        except Exception as e:  # noqa: BLE001
            states = {}
            problems.append(f"reading pins back: {e}")
        still = self.hw.app_pids()
        ok = not problems and not still and all(
            states.get(p, {}).get("level") == "lo" and states.get(p, {}).get("mode") == "op" for p in C.STOP_PINS)
        self.last_stop = {"ts": self.clock(), "user": cmd["user"], "ok": ok, "killed": killed}
        self.reply(cmd, ok, killed=killed, still_running=still, pins=states, problems=problems,
                   error=None if ok else "Stop could not confirm everything is off. Use the 12 V switch.")

    def do_snapshot(self, cmd: dict) -> None:
        if not self.hw.camera_present():
            self.reply(cmd, False, error="No camera on this Pi.")
            return
        with self.lock:
            if self.hw.app_pids():
                self.reply(cmd, False, error="The FrED app is using the camera.")
                return
            jpg = self.hw.snapshot_jpeg()
        self.publish("snapshot", jpg)
        self.reply(cmd, True, bytes=len(jpg))

    def do_checks(self, cmd: dict) -> None:
        app = bool(self.hw.app_pids())
        result = {
            "spi": os.path.exists("/dev/spidev0.0"),
            "camera": self.hw.camera_present(),
            "i2c": self.hw.i2c_scan(),
            "app_running": app,
            "throttled": self.hw.throttled(),
            "cpu_c": self.hw.cpu_c(),
        }
        if self.is_machine:
            result["stop_pins"] = self.hw.pin_states(C.STOP_PINS)
            result["presence_button_level"] = self.hw.presence_level()
            if not app:
                with self.lock:
                    try:
                        v = self.hw.read_ch0_volts()
                        result["adc"] = {"volts": round(v, 4), "temp_c": C.thermistor_c(v)}
                    except Exception as e:  # noqa: BLE001
                        result["adc"] = {"error": str(e)}
        self.reply(cmd, True, result=result)

    def _log_files(self) -> list[dict]:
        files = []
        for root_name, root in self.hw.log_roots().items():
            if not root.is_dir():
                continue
            for p in sorted(root.rglob("*.csv"))[:500]:
                if p.is_file():
                    st = p.stat()
                    files.append({"name": f"{root_name}/{p.relative_to(root)}", "bytes": st.st_size,
                                  "mtime": st.st_mtime})
        return files

    def do_list_logs(self, cmd: dict) -> None:
        self.reply(cmd, True, files=self._log_files())

    def do_get_log(self, cmd: dict) -> None:
        name = str((cmd.get("args") or {}).get("name", ""))
        root_name, _, rel = name.partition("/")
        root = self.hw.log_roots().get(root_name)
        if root is None or not rel:
            self.reply(cmd, False, error="Unknown log.")
            return
        path = (root / rel).resolve()
        if root.resolve() not in path.parents or path.suffix != ".csv" or not path.is_file():
            self.reply(cmd, False, error="Unknown log.")
            return
        if path.stat().st_size > MAX_FILE_BYTES:
            self.reply(cmd, False, error="Log is larger than 20 MB; copy it with scp.")
            return
        data = path.read_bytes()
        self.publish(f"file/{cmd['id']}", data)
        self.reply(cmd, True, bytes=len(data), name=name)

    def do_llm_model(self, cmd: dict) -> None:
        ok, text = model_unit.step(self.name, cmd.get("args") or {}, self.model_host)
        self.reply(cmd, ok, **({"note": text} if ok else {"error": text}))

    def do_reboot(self, cmd: dict) -> None:
        self.reply(cmd, True, note="Rebooting now.")
        self.hw.reboot()

    def do_cancel_arm(self, cmd: dict) -> None:
        self.arming.cancel(self.clock())
        self.reply(cmd, True, note="Start cancelled.")

    def do_start_app(self, cmd: dict) -> None:
        """Arm, wait for a fresh press on GPIO23, then start the app. Fails closed."""
        epoch = self.stop_epoch
        err = self.arming.arm(cmd["user"], cmd["id"], self.clock())
        if err:
            self.reply(cmd, False, error=err)
            return
        level = self.hw.presence_level()
        if level is None:
            self.arming.cancel(self.clock())
            self.reply(cmd, False, error="Could not read the start button (GPIO23).")
            return
        self.reply(cmd, True, final=False, note=f"Press the start button on {self.name} within "
                   f"{int(C.ARM_WINDOW_S)} s.", remaining_s=C.ARM_WINDOW_S)
        # A press is a fresh release-then-press: the button must read 1 (released) first, then 0 for
        # PRESS_SAMPLES samples in a row (about 150 ms). A held or shorted button never counts, and
        # a single noise glitch on a long wire doesn't either.
        seen_release = level == 1
        lows = 0
        while True:
            now = self.clock()
            if self.arming.state != "armed":
                self.reply(cmd, False, error="Start was cancelled.")
                return
            if self.arming.tick(now):
                self.arming.reset()
                self.reply(cmd, False, error="No button press within 30 s. Nothing was started.")
                return
            level = self.hw.presence_level()
            if level == 1:
                seen_release, lows = True, 0
            elif level == 0 and seen_release:
                lows += 1
                if lows >= PRESS_SAMPLES and self.arming.press(now):
                    break
            else:
                lows = 0
            time.sleep(0.05)
        with self.lock:
            self.arming.reset()
            if self.stop_epoch != epoch:
                self.reply(cmd, False, error="Stop was pressed. Nothing was started.")
                return
            if self.hw.app_pids():
                self.reply(cmd, False, error="The FrED app is already running.")
                return
            self.stop_pins_held = False
            unit = self.hw.start_app()
            if self.stop_epoch != epoch:
                # A Stop arrived while the app was launching: it may have seen nothing to close.
                # Undo the start so Stop never reports "off" while the app comes up.
                problems = []
                try:
                    self.hw.kill_app()
                except Exception as e:  # noqa: BLE001
                    problems.append(f"closing the app: {e}")
                try:
                    failed = self.hw.pins_low(C.STOP_PINS) or []
                    if failed:
                        problems.append(f"pinctrl failed on GPIO {', '.join(map(str, failed))}")
                except Exception as e:  # noqa: BLE001
                    problems.append(f"pins LOW: {e}")
                self.stop_pins_held = True
                if problems or self.hw.app_pids():
                    self.reply(cmd, False, problems=problems, error="Stop was pressed while the app was "
                               "starting, and closing it again did not fully work. Use the 12 V switch.")
                else:
                    self.reply(cmd, False, error="Stop was pressed while the app was starting. "
                               "It was closed again and the pins are held LOW.")
                return
        self.reply(cmd, True, note=f"Button pressed. FrED app started by {cmd['user']}: "
                   "fan and spool are now running.", unit=unit)


# ------------------------------------------------------------------ storage list
def storage_loop(publish, connected, period_s: float = STORAGE_PERIOD_S, sleep=time.sleep, once: bool = False) -> None:
    """Scan this Pi's home folders and /opt at low priority and publish the list, retained, on fred/<pi>/storage."""
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)   # this thread only (Linux)
    except (OSError, AttributeError):
        pass
    while True:
        try:
            payload = storage_scan.scan()
            while not connected():
                sleep(5)
            publish("storage", payload, retain=True)
            log.info("storage list: %d items in %.1f s", len(payload["items"]), payload["took_s"])
        except Exception:  # noqa: BLE001  the list is a convenience; it must never stop the agent
            log.exception("storage scan failed")
        if once:
            return
        sleep(period_s)


# ------------------------------------------------------------------ MQTT wiring
def main() -> None:
    import paho.mqtt.client as mqtt

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    name = os.environ["FRED_PI"]
    is_machine = os.environ.get("FRED_MACHINE", "1") == "1"
    hw = Hardware(owner=os.environ["FRED_OWNER"], fred_dir=os.environ["FRED_DIR"])
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"agent-{name}")
    client.username_pw_set(name, os.environ["FRED_MQTT_PASS"])
    client.will_set(C.topic(name, "online"), json.dumps({"online": False}), qos=1, retain=True)

    def publish(kind, payload, retain=False):
        data = payload if isinstance(payload, bytes) else json.dumps(payload)
        client.publish(C.topic(name, kind), data, qos=1, retain=retain)

    agent = Agent(name, hw, publish, is_machine)
    lights = party_lights.PartyLights()

    def on_connect(c, userdata, flags, reason, props):
        log.info("connected to broker: %s", reason)
        c.subscribe(C.topic(name, "cmd"), qos=1)
        if is_machine:
            c.subscribe(C.topic(name, "lights"), qos=1)
        publish("online", {"online": True, "ts": time.time(), "agent": C.AGENT_VERSION}, retain=True)

    def on_message(c, userdata, msg):
        try:
            cmd = json.loads(msg.payload)
        except ValueError:
            return
        if msg.topic == C.topic(name, "lights"):
            return lights.message(cmd)
        threading.Thread(target=agent.handle, args=(cmd,), daemon=True).start()

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(1, 10)
    client.connect_async(os.environ.get("FRED_BROKER", "10.0.0.5"), 1883, keepalive=10)
    client.loop_start()
    if os.environ.get("FRED_STORAGE", "1") == "1":
        threading.Thread(target=storage_loop, args=(publish, client.is_connected), name="storage", daemon=True).start()
    while True:
        try:
            if client.is_connected():
                publish("telemetry", agent.telemetry())
        except Exception:  # noqa: BLE001
            log.exception("telemetry failed")
        time.sleep(TELEMETRY_PERIOD_S)


if __name__ == "__main__":
    main()
