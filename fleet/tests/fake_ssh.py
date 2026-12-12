"""Stand-in for ssh in the Pi logger tests (FRED_QUEUE_SSH="python3 fleet/tests/fake_ssh.py"). Never touches a Pi.

Called as: fake_ssh.py [ssh options...] HOST "bash -s INTERVAL SAMPLES", with pilog.sh on stdin.
- FAKE_SSH_DIR: writes HOST.pid (its own pid) and HOST.argv there.
- FAKE_SSH_FAIL: comma list of hosts that fail like an unreachable Pi (ssh's exit 255).
Otherwise prints a pilog-style line every 0.05 s until it is killed.
"""
import json
import os
import sys
import time

argv = sys.argv[1:]
host = argv[-2]
cmd = argv[-1]
sys.stdin.read()  # the script, as real ssh would send it
if cmd == "bash -s temp":
    # FAKE_SSH_TEMP="host=70|66|58;host2=55": one reading per call, the last one repeats (thousandths of a degree).
    tdir = os.environ.get("FAKE_SSH_TEMP_DIR", os.getcwd())
    spec = {}
    for part in os.environ.get("FAKE_SSH_TEMP", "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            spec[k.strip()] = v.strip().split("|")
    if host in os.environ.get("FAKE_SSH_FAIL", "").split(","):
        sys.exit(255)
    seq = spec.get(host, ["55"])
    cf = os.path.join(tdir, host + ".temp-count")
    n = int(open(cf).read()) if os.path.exists(cf) else 0
    open(cf, "w").write(str(n + 1))
    print(int(float(seq[min(n, len(seq) - 1)]) * 1000))
    sys.exit(0)
if cmd == "bash -s hygiene":
    hdir = os.environ.get("FAKE_SSH_HYGIENE_DIR")
    if hdir:
        with open(os.path.join(hdir, host + ".ran"), "w") as f:
            json.dump(argv, f)
    if host in os.environ.get("FAKE_SSH_FAIL", "").split(","):
        print(f"ssh: connect to host {host} port 22: No route to host", file=sys.stderr)
        sys.exit(255)
    spec = {}
    for part in os.environ.get("FAKE_SSH_HYGIENE", "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            spec[k.strip()] = v.strip()
    reply = spec.get(host, "OK")
    for line in reply.split("|"):
        print(line, flush=True)
    sys.exit(0)
rec = os.environ.get("FAKE_SSH_DIR")
if rec:
    with open(os.path.join(rec, host + ".argv"), "w") as f:
        json.dump(argv, f)
    with open(os.path.join(rec, host + ".pid"), "w") as f:
        f.write(str(os.getpid()))
if host in os.environ.get("FAKE_SSH_FAIL", "").split(","):
    print(f"ssh: connect to host {host} port 22: No route to host", file=sys.stderr)
    sys.exit(255)
i = 0
while True:
    i += 1
    print(f"t={int(time.time())} temp={60 + i % 3} arm=1800 v3d=500 core=500 volt=0.9 thr=0x{'4' if i % 2 else '0'} "
          f"load=3.1 avail=1500 free=200 cache=900 swap=0 si=0.0 so=0.0 maj=1 cpu0=90 cpu1=80 cpu2=70 cpu3=60 "
          f"gpu=- rx=0.50 tx=0.25", flush=True)
    time.sleep(0.05)
