"""Practice hub: the real hub code and static files, with five fake Pis in memory. No MQTT, no hardware.

States on purpose: hung-pi idle at room temperature, isaac-pi running the app, baran-pi with an odd thermistor
reading (about 11 C), yoon-pi stale (stops reporting), host-pi the hub (got hot since boot).
A start on any machine "presses" the fake button 6 s after arming.
Tier 3 uses a fake model that answers after 6 s with a fixed sample (it never reads the data).

fred-core (the FrED tab): each FrED machine also runs a REAL fleet.core.fred_core.Core on FakeHardware (heater model
30 times faster than life), ticked at 10 Hz in a thread, wired to the hub in memory. Start takes two presses on the touchscreen page
(run with --kiosk), as on host-pi.
baran-pi's core starts at 210 C, so it trips at once; Clear trip works once it has cooled below 180 C (about 15 s).
yoon-pi's core stops reporting after 20 s, like its agent.

Voice (the Copilot bar): speech is faked. Whatever is recorded, "speech to text" returns the line last posted to
POST /practice/heard {"text": "..."} (practice port only; default "what is the temperature on hung-pi"), and "text
to speech" returns 0.3 s of silence (one piece per phrase when the page asks for the stream). The model is shown as
offline. The real grammar and VoiceBridge run. With --tts-url, replies are spoken by a real fred-tts server instead
(fleet/voice/tts_server.py on a spare port, e.g. http://127.0.0.1:18592), whole or phrase by phrase.

The Tests tab gets sample tests (fleet/tests/practice_queue.py): one running, two waiting, nine finished.

Doctor mode: with ffmpeg on this machine, a real fred-doctor runs inside this process on generated devices (a test
picture and a hum, never a real camera or mic), so photos and clips are real files. Without ffmpeg: FakeMedia.

Storage tab: --storage <folder> loads <pi>.json lists (made by fleet/agent/storage_scan.py); without it the tab says
"No list yet" for every Pi.

Model buttons (Advisor tab): fake model services on the fake Pis; a new model "loads" for 8 s. The states above
refuse a switch, as the real hub would; --calm has every Pi online and idle and no tests queued, so it can be tried.

usage: python -m fleet.tests.practice_hub --port 18501 [--calm] [--kiosk] [--tts-url http://127.0.0.1:18592] [--storage <folder>]
"""
import argparse
import base64
import io
import wave
import json
import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from fleet import common as C  # noqa: E402
from fleet.agent.fred_agent import Agent, decode_throttled  # noqa: E402
from fleet.core import api  # noqa: E402
from fleet.core.fred_core import Core  # noqa: E402
from fleet.core.hardware import FakeHardware  # noqa: E402
from fleet.hub.hub import Hub, make_handler  # noqa: E402
from fleet.hub.voice import VoiceBridge  # noqa: E402
from fleet.hub.model_switch import ModelSwitch  # noqa: E402
from fleet.hub.tier3 import Tier3  # noqa: E402
from fleet.hub.fault_why import Why  # noqa: E402
from fleet.tests.test_model_switch import FakeHost  # noqa: E402
from fleet import llm_modes as M  # noqa: E402
from fleet.tests.test_fleet import FakeHW  # noqa: E402
from fleet.tests import practice_queue  # noqa: E402

# a real (1x1 pixel) JPEG for the photo tile and the fake camera frames
JPG = base64.b64decode(b"/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcp"
                       b"LDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAA"
                       b"AAAAAAD/2gAIAQEAAD8AKp//2Q==")
CORE_SPEEDUP = 30.0


def silent_wav(seconds=0.3, rate=16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


class PracticeModel:
    """Stands in for dllama-api: a fixed sample answer after a short wait."""
    base = "fake model (practice hub)"
    SAMPLE = {
        "diagnosis": "baran-pi reads about 11 °C at room temperature while hung-pi and isaac-pi read about 20 °C. "
                     "That points to its thermistor or wiring, not the process. There is no fiber diameter in the data.",
        "scope": "one",
        "actions": [{"pi": "baran-pi", "action": "checks", "why": "Confirm the ADC reading before the next run."},
                    {"pi": "baran-pi", "action": "snapshot", "why": "See the nozzle."},
                    {"pi": "baran-pi", "action": "start_app", "why": "Restart once the thermistor is fixed."},
                    {"pi": "baran-pi", "action": "heater_pwm", "why": "Not on the list: shows a refusal."}],
        "settings": [{"pi": "baran-pi", "name": "temperature_setpoint_c", "value": 100, "why": "Small raise for the cold side."},
                     {"pi": "baran-pi", "name": "temperature_setpoint_c", "value": 180, "why": "Out of range: shows a refusal."}],
    }

    def health(self):
        return True

    WHY = {"causes": [{"why": "Cut paper left near the machine could have got into the gearbox.", "item": "N2",
                       "check": "Open the spool gearbox and look for paper bits."},
                      {"why": "The spool speed was raised shortly before the stop.", "item": "S1",
                       "check": "Compare the spool current at the old speed."}]}

    def __call__(self, messages, think=False):
        time.sleep(6)
        if str(messages[-1]["content"]).startswith("Fault on"):          # the "Why did it happen?" page
            return json.dumps(self.WHY)
        return ("<think>\nSample reasoning.\n</think>\n\n" if think else "") + json.dumps(self.SAMPLE)


class PracticeHW(FakeHW):
    def __init__(self, agent_box, **kw):
        super().__init__(**kw)
        self.agent_box = agent_box
        self.throttle = "throttled=0x0"

    def presence_level(self):
        arm = self.agent_box["agent"].arming
        if arm.state == "armed" and arm.deadline - time.time() < C.ARM_WINDOW_S - 6:
            return 0
        return 1

    def throttled(self):
        return decode_throttled(self.throttle)

    def read_ch0_volts(self):
        import random
        return self.volts + random.uniform(-0.003, 0.003)


def fake_models(hub, agents):
    """The model switch on the fake Pis."""
    hosts = {pi: FakeHost(pi, []) for pi in C.FLEET}
    for pi, ag in agents.items():
        ag.model_host = hosts[pi]
    seen = {}

    def probe(pi):
        if "fred-llm-api.service" in hosts[pi].on:
            return "27b"
        for mode, m in M.MODES.items():
            if M.unit(mode) in hosts[pi].on and pi in m.roots:
                return mode if time.time() - seen.setdefault((pi, mode), time.time()) >= 8 else None
            seen.pop((pi, mode), None)
        return None
    hosts["isaac-pi"].on = {"fred-llm-api.service"}
    for pi in ("hung-pi", "baran-pi", "yoon-pi"):
        hosts[pi].on = {"fred-llm-worker.service"}
    hub.models = ModelSwitch(hub, probe=probe)
    hub.models.start_watching()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18501)
    ap.add_argument("--kiosk", action="store_true")
    ap.add_argument("--calm", action="store_true", help="every Pi online and idle, no tests queued")
    ap.add_argument("--tts-url", help="a real fred-tts server to speak replies (default: fake silence)")
    ap.add_argument("--storage", help="folder of <pi>.json storage lists (fleet/agent/storage_scan.py output) for the Storage tab")
    ap.add_argument("--role", default="admin", choices=("admin", "operator", "viewer"), help="who the browser is")
    a = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="practice-hub-"))
    roles = tmp / "roles.toml"
    roles.write_text(f'default_role = "{a.role}"\n')   # admin by default, so Keep, Flag and Pin can be practised
    docs = tmp / "docs"
    docs.mkdir()
    (docs / "TODO.md").write_text((REPO / "docs/TODO.md").read_text())
    team = REPO / "docs/TEAM.md"
    (docs / "TEAM.md").write_text(team.read_text() if team.exists() else
        "# Who does what\n\n| Person | Owns |\n|---|---|\n| Hung | Fleet dashboard, Pis |\n| Isaac | Voice on host-pi |\n"
        "| Baran | Logger |\n| Christian | Camera diameter |\n")

    hub = Hub(str(tmp / "hub.sqlite"))
    # Learning log: a copy of the test bundle (48 real findings), marked as synced just now.
    import shutil
    learn_dir = tmp / "learnings"
    # FRED_PRACTICE_LEARNINGS=<bundle folder> shows a real bundle (from tools/learnings/bundle.py) instead.
    shutil.copytree(os.environ.get("FRED_PRACTICE_LEARNINGS") or REPO / "fleet/tests/fixtures/learnings", learn_dir)
    sync = json.loads((learn_dir / "sync.json").read_text())
    sync["synced"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    (learn_dir / "sync.json").write_text(json.dumps(sync))
    hub.learn.data_dir = learn_dir
    if not a.calm:
        practice_queue.seed(hub)  # sample tests for the Tests tab (fleet/tests/practice_queue.py)
    hub.tier3 = Tier3(hub, PracticeModel())
    hub.tier3.check_health()
    hub.why = Why(hub, simulated=True)       # the "Why did it happen?" page; invented notes below
    for place, ago, text in (("room", 3, "Cut paper for boxes on the bench between hung-pi and baran-pi"),
                             ("hung-pi", 1, "Changed the spool gearbox grease"),
                             ("baran-pi", 24, "Swapped the nozzle")):
        hub.why.add_note({"user": "practice", "role": "admin"}, place, text, ago)
    agents = {}
    volts = {"hung-pi": 1.62, "isaac-pi": 1.53, "baran-pi": 1.13, "yoon-pi": 1.452, "host-pi": 1.6}
    for pi in C.FLEET:
        box = {}
        hw = PracticeHW(box, volts=volts[pi], camera=pi in ("yoon-pi", "hung-pi"))
        if pi == "host-pi":
            hw.throttle = "throttled=0x80000"
        if pi == "isaac-pi" and not a.calm:
            hw.pids = [1234]
        (hw.root / "run-2026-12-02.csv").write_text("t,temp\n0,25\n")

        def pub(kind, payload, retain=False, pi=pi):
            data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            hub.on_mqtt(C.topic(pi, kind), data)
        ag = Agent(pi, hw, pub, is_machine=pi != C.HUB)
        box["agent"] = ag
        agents[pi] = ag

    # fred-core on every FrED machine: a real Core on fake hardware
    cores = {}
    for pi in C.FRED_MACHINES:
        hw = FakeHardware(ambient_c=22.0, speedup=CORE_SPEEDUP)
        if pi == "baran-pi":
            hw.temp_c = 210.0      # over the cutoff: trips on the first tick

        def core_pub(kind, payload, pi=pi):
            data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            hub.on_mqtt(api.core_topic(pi, kind), data)
        cores[pi] = Core(pi, hw, core_pub)

    def hub_publish(topic, payload):
        parts = topic.split("/")
        pi = parts[1]
        if len(parts) == 4 and parts[2] == "core":      # fred/<pi>/core/<kind>: straight into that Pi's core
            core = cores.get(pi)
            handler = core and {"setpoints": core.on_setpoints, "request": core.on_request,
                                "diameter": core.on_diameter}.get(parts[3])
            if handler:
                handler(json.loads(payload))
            return
        msg = json.loads(payload)
        if pi in cores:
            cores[pi].on_agent_cmd(msg)                 # STOP / STOP ALL stop the core too, as on a real Pi
        threading.Thread(target=agents[pi].handle, args=(msg,), daemon=True).start()
    hub.publish = hub_publish

    # Voice: the real grammar and VoiceBridge, with fake speech (see the module docstring).
    heard = {"text": "what is the temperature on hung-pi"}
    quiet = silent_wav()
    if a.tts_url:
        from fleet.voice import speech
        base = a.tts_url.rstrip("/")
        tts = lambda text: speech.speak(text, url=base + "/speak")                       # noqa: E731
        tts_stream = lambda text: speech.speak_stream(text, url=base + "/speak-stream")  # noqa: E731
    else:
        from fleet.voice.phrases import split
        tts = lambda text: quiet                                                         # noqa: E731
        tts_stream = lambda text: iter([quiet] * len(split(text)))                      # noqa: E731
    hub.voice = VoiceBridge(hub, stt=lambda wav: heard["text"], tts=tts, tts_stream=tts_stream,
                            health=lambda: {"stt": True, "tts": True, "model": False})
    hub.voice.start()

    # Doctor mode on generated devices (see the module docstring).
    from fleet.doctor import media as doctor_media, pipes as doctor_pipes
    from fleet.doctor.client import MediaClient
    from fleet.hub.doctor import DoctorBridge
    if doctor_pipes.find_ffmpeg():
        svc = doctor_media.Media(tmp / "doctor", fake=True)
        msrv = doctor_media.serve(svc, 0)
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        hub.doctor = DoctorBridge(hub, media=MediaClient(f"http://127.0.0.1:{msrv.server_address[1]}"))
    else:
        from fleet.tests.fake_doctor import FakeMedia
        hub.doctor = DoctorBridge(hub, media=FakeMedia())
    hub.doctor.start()

    hub.on_mqtt(C.topic("hung-pi", "snapshot"), JPG)
    for f in sorted(Path(a.storage).glob("*.json")) if a.storage else []:
        if f.stem in C.FLEET:
            hub.on_mqtt(C.topic(f.stem, "storage"), f.read_bytes())

    def loop():
        t0 = time.time()
        while True:
            for pi, ag in agents.items():
                if pi == "yoon-pi" and time.time() - t0 > 20 and not a.calm:
                    continue  # goes stale after 20 s
                hub.on_mqtt(C.topic(pi, "telemetry"), json.dumps(ag.telemetry()).encode())
            time.sleep(2)
    threading.Thread(target=loop, daemon=True).start()

    def core_loop():
        """10 Hz: move the fake hardware on, tick each core, telemetry (and a frame in shared/own) every 0.5 s."""
        t0 = last = time.time()
        n = 0
        while True:
            now = time.time()
            for pi, core in cores.items():
                core.hw.advance(now - last)
                core.tick()
                if n % 5 == 0 and not (pi == "yoon-pi" and now - t0 > 20 and not a.calm):
                    core._send("telemetry", core.telemetry())
                    if core.mode in api.LINKED_MODES:
                        core._send("frame", JPG)
            last = now
            n += 1
            time.sleep(api.CONTROL_PERIOD_S)
    threading.Thread(target=core_loop, daemon=True).start()
    threading.Thread(target=hub.core.run_heartbeat, daemon=True).start()

    fake_models(hub, agents)

    class Handler(make_handler(hub, str(roles), docs, kiosk=a.kiosk)):
        def do_POST(self):
            u = urlparse(self.path)
            if u.path == "/practice/heard":                 # what the fake speech-to-text "hears" next
                n = int(self.headers.get("Content-Length") or 0)
                text = str(json.loads(self.rfile.read(n) or b"{}").get("text") or "")
                heard["text"] = text
                return self.json({"ok": True, "heard": text})
            return super().do_POST()

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"practice hub on http://127.0.0.1:{a.port}/ (kiosk={a.kiosk})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
