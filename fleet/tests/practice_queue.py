"""Sample tests for the practice hub's Tests tab. Nothing here is real: names are shaped on the Pi tests of 4 Dec 2026.

seed(hub) writes finished jobs straight into the queue's table with past times, joins three live jobs through the
real TestQueue (one running on the LLM Pis, two waiting) and keeps them alive from a thread, the way a runner would.
One finished job is left "lost" with a restore command, so the "Not restored" line shows.
"""
import json
import threading
import time
import uuid

from fleet import common as C

ME = {"user": "Hung", "login": None, "role": "admin"}
LLM = list(C.FRED_MACHINES)
RESTORE = "ssh yoon-pi-admin sudo systemctl start fred-llm-api"

# (name, by, pis, hours ago it started, minutes it took, status, exit code, extra)
PAST = [
    ("Copilot end-to-end", "Claude: Distributed Llama thread", LLM + [C.HUB], 1.0, 23, "done", 0, {}),
    ("GPU diagnosis", "Claude: Pi GPU thread", LLM, 1.7, 38, "done", 0, {}),
    ("Swift 27B per-Pi slices", "Claude: Swift 27B thread", LLM, 2.6, 35, "stopped", 143,
     {"stopped_by": "Hung", "restore": RESTORE, "restored": 1}),
    ("CPU window 2", "Claude: Pi CPU thread", LLM, 3.9, 33, "failed", 1, {}),
    ("Copilot end-to-end", "Claude: Distributed Llama thread", LLM + [C.HUB], 5.3, 8, "lost", None, {"restore": RESTORE}),
    ("Vision load test", "Hung", [C.HUB], 8.0, 9, "done", 0, {}),
    ("Swift 27B on 4 Pis", "Claude: Swift 27B thread", LLM, 11.0, 221, "done", 0, {}),
    ("Qwen 9B GPQA, Q8", "Claude: 9B thread", LLM, 27.0, 0, "cancelled", None, {"stopped_by": "Hung"}),
    ("Qwen 9B GPQA, Q4", "Claude: 9B thread", LLM, 30.0, 96, "done", 0, {}),
]


def seed(hub, clock=time.time) -> None:
    q, now = hub.queue, clock()
    for name, by, pis, hours, took_min, status, code, extra in PAST:
        start = now - hours * 3600
        ran = status != "cancelled"
        row = {"id": uuid.uuid4().hex[:8], "job_key": uuid.uuid4().hex, "name": name,
               "needs": json.dumps(["llm"] + [p for p in pis if p not in LLM] if set(LLM) <= set(pis) else pis),
               "pis": json.dumps(pis), "by_label": by, "user": "Hung", "host": "jarvis",
               "cmd": "./run.sh", "log": f"/mnt/models/fred-llm/practice/{name.lower().replace(' ', '-')}.log",
               "status": status, "seq": start, "queued_ts": start - 120,
               "start_ts": start if ran else None, "end_ts": start + took_min * 60 if ran else start + 2400,
               "beat_ts": start + took_min * 60 if ran else None, "exit_code": code, **extra}
        with hub.db_lock:
            hub.db.execute(f"INSERT INTO queue_jobs({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                           tuple(row.values()))
            hub.db.commit()
    live = [
        {"name": "Swift 27B per-Pi slices", "needs": ["llm"], "by": "Claude: Swift 27B thread", "host": "jarvis",
         "log": "/mnt/models/fred-llm/work/build/lead/slices/pi27b/run.log", "restore": RESTORE,
         "progress": "split 2 of 4"},
        {"name": "Copilot end-to-end", "needs": ["llm", C.HUB], "by": "Claude: Distributed Llama thread", "host": "jarvis"},
        {"name": "CPU window 3", "needs": ["llm"], "by": "Claude: Pi CPU thread", "host": "jarvis"},
    ]
    jobs = [(q.join(ME, body), body) for body in live]
    with hub.db_lock:      # make the running one look 15 minutes old, and the waiting ones 12 and 45
        for (j, _), back in zip(jobs, (900, 720, 2700)):
            hub.db.execute("UPDATE queue_jobs SET queued_ts = queued_ts - ?, start_ts = start_ts - ? WHERE id = ?",
                           (back, back, j["id"]))
        hub.db.commit()

    def keep_alive():
        n = 0
        while True:
            n += 1
            for (j, body) in jobs:
                beat = {"id": j["id"], "key": j["key"]}
                if body.get("progress"):
                    beat["progress"] = f"split {2 + (n // 20) % 2} of 4"
                q.beat(ME, beat)
            time.sleep(3)

    threading.Thread(target=keep_alive, name="practice-queue", daemon=True).start()
