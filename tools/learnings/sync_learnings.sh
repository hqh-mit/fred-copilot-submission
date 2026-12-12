#!/usr/bin/env bash
# Copy the learning log to the hub on host-pi, then read Hung's marks and the notes back (docs/learnings/FORMAT.md §2).
#   tools/learnings/sync_learnings.sh              a timer run (the tab says Stale after 1 h)
#   tools/learnings/sync_learnings.sh --manual     a copy by hand (Stale after 24 h)
#   tools/learnings/sync_learnings.sh --dry-run    build the bundle and list what would be copied; nothing leaves jarvis
# Pause: touch ~/fred-learnings/PAUSED (then only a sync.json saying "paused" is sent). Resume: delete that file.
# Exit 0 = done, 2 = the privacy check stopped the copy, 1 = any other failure. Every run adds one line to
# ~/.cache/fred-learnings-sync.log. Undo: the newest 20 changed copies of docs/learnings in ~/.cache/fred-learnings-backups/.
# For tests: FRED_LEARNINGS_ROOT (default ~/fred-learnings), FRED_HUB_SSH (the command that runs a shell command on
# host-pi as hung-user), FRED_HUB_URL (the hub's web address).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${FRED_LEARNINGS_ROOT:-$HOME/fred-learnings}"
FINDINGS="$ROOT/docs/learnings"
STATE="${FRED_LEARNINGS_STATE:-$ROOT/.state}"
# The tailnet name is not written in the repo: ask Tailscale for the machine called host-pi.
hub_url_from_tailscale() {
  tailscale status --json 2>/dev/null | python3 -c 'import json, sys
d = json.load(sys.stdin)
for p in [d.get("Self") or {}, *(d.get("Peer") or {}).values()]:
    if p.get("HostName") == "host-pi" and p.get("DNSName"):
        print("https://" + p["DNSName"].rstrip(".")); break' 2>/dev/null
}
HUB_URL="${FRED_HUB_URL:-$(hub_url_from_tailscale)}"
HUB_URL="${HUB_URL:-http://127.0.0.1:8080}"   # not found in Tailscale: right on host-pi itself (else set FRED_HUB_URL)
read -r -a HUB_SSH <<< "${FRED_HUB_SSH:-ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15 hung-user@host-pi}"
CACHE="$HOME/.cache"
LOG="$CACHE/fred-learnings-sync.log"
BACKUPS="$CACHE/fred-learnings-backups"
LAST="$CACHE/fred-learnings-last-sync.json"    # sync.json of the last good copy (kept for paused or failed runs)
KEEP=20

# Run as root on host-pi (no single quotes inside). The hub reads /var/lib/fred-hub/learnings (env FRED_LEARNINGS).
# Swap in the new folder in one move, keeping the previous one as learnings.old; the hub needs no restart.
R_SWAP='set -e; H=/var/lib/fred-hub; rm -rf "$H/learnings.new"; mkdir "$H/learnings.new";
tar -xzf - --no-same-owner -C "$H/learnings.new"; chown -R fred-hub:fred-hub "$H/learnings.new";
rm -rf "$H/learnings.old"; if [ -e "$H/learnings" ]; then mv "$H/learnings" "$H/learnings.old"; fi;
mv "$H/learnings.new" "$H/learnings"'
# Replace only sync.json (paused, or this copy failed), keeping the findings already there.
R_STATUS='set -e; D=/var/lib/fred-hub/learnings; mkdir -p "$D"; cat > "$D/sync.json.new";
chown fred-hub:fred-hub "$D" "$D/sync.json.new"; mv -f "$D/sync.json.new" "$D/sync.json"'

on_hub() { "${HUB_SSH[@]}" "sudo -n sh -c '$1'"; }

manual=0
dry=0
for arg in "$@"; do
  case "$arg" in
    --manual) manual=1 ;;
    --dry-run) dry=1 ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (use --manual, --dry-run)" >&2; exit 1 ;;
  esac
done
interval=900
[ "$manual" = 1 ] && interval=0
mode=timer
[ "$manual" = 1 ] && mode=manual
[ "$dry" = 1 ] && mode=dry-run

mkdir -p "$CACHE"
tmp=""
result="stopped early"
finish() {
  local code=$?
  [ -n "$tmp" ] && rm -rf -- "$tmp"
  printf '%s %s exit %d: %s\n' "$(date +%Y-%m-%dT%H:%M:%S)" "$mode" "$code" "$result" >> "$LOG"
}
trap finish EXIT
fail() {  # fail <exit code> <message>
  result="failed: $2"
  echo "sync_learnings: $2" >&2
  exit "$1"
}

status_json() {  # status_json <paused 0|1> <error text>: the last good copy's sync.json with paused and error set
  python3 - "$LAST" "$1" "$2" "$interval" <<'PY'
import datetime, json, sys
last, paused, error, interval = sys.argv[1:5]
try:
    with open(last, encoding="utf-8") as fh:
        d = json.load(fh)
except (OSError, ValueError):
    d = {"synced": datetime.datetime.now().isoformat(timespec="seconds"), "interval_s": int(interval), "held_back": 0}
d.update(paused=paused == "1", error=error or None)
print(json.dumps(d))
PY
}

read_back() {  # read_back marks|notes: save the hub's answer beside the findings, sorted; keep the old file on failure
  local got="$tmp/$1.got"
  curl -fsS --max-time 20 -o "$got" "$HUB_URL/api/learnings/$1" || return 1
  python3 - "$got" "$FINDINGS/$1.json" "$1" "$HERE/../.." <<'PY'
import json, os, sys
src, dst, key, code_root = sys.argv[1:5]
sys.path.insert(0, code_root)
from tools.learnings.lint import privacy_problems
try:
    with open(src, encoding="utf-8") as fh:
        data = json.load(fh)
except (OSError, ValueError) as e:
    sys.exit(f"{key}: the hub's answer is not JSON ({e})")
if not isinstance(data, dict) or data.get("ok") is not True or key not in data:
    sys.exit(f"{key}: the hub said no ({data.get('error') if isinstance(data, dict) else 'not an object'})")
items = data[key]
if isinstance(items, list) and all(isinstance(n, dict) for n in items):
    items = sorted(items, key=lambda n: (n.get("ts") or 0, n.get("n") or 0))     # oldest first, stable
text = json.dumps({key: items}, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
problems = privacy_problems(text)
if problems:
    sys.exit(f"{key}: not saved, it failed the privacy check ({'; '.join(problems)})")
try:
    with open(dst, encoding="utf-8") as fh:
        if fh.read() == text:
            print(f"{key}: unchanged")
            sys.exit(0)
except OSError:
    pass
with open(dst + ".tmp", "w", encoding="utf-8") as fh:
    fh.write(text)
os.replace(dst + ".tmp", dst)
print(f"{key}: {len(items)} saved to {dst}")
PY
}

# One sync at a time (a timer run and a manual run could meet). A dry run changes nothing, so it doesn't wait.
if [ "$dry" = 0 ]; then
  exec 9>"$CACHE/fred-learnings-sync.lock"
  flock -n 9 || fail 1 "another sync is running"
fi

# ------------------------------------------------------------------ paused: send only sync.json
if [ -e "$ROOT/PAUSED" ]; then
  json="$(status_json 1 "")" || fail 1 "could not make sync.json"
  if [ "$dry" = 1 ]; then
    echo "Paused ($ROOT/PAUSED exists). A real run would send only this sync.json: $json"
    result="paused (dry run, nothing sent)"
    exit 0
  fi
  printf '%s\n' "$json" | on_hub "$R_STATUS" || fail 1 "paused, and host-pi could not be told"
  echo "Paused: sent only sync.json to host-pi."
  result="paused: sent sync.json only"
  exit 0
fi

# ------------------------------------------------------------------ build the bundle
tmp="$(mktemp -d)" || fail 1 "could not make a temp folder"
out="$tmp/learnings"
python3 "$HERE/bundle.py" "$out" --dir "$FINDINGS" --state-dir "$STATE"
rc=$?
if [ "$rc" -ne 0 ]; then
  code=1
  why="the bundle step failed on jarvis"
  if [ "$rc" -eq 2 ]; then
    code=2
    why="the privacy check stopped the copy (run tools/learnings/lint.py on jarvis)"
  fi
  if [ "$dry" = 0 ]; then    # tell the tab, keeping the findings already on the hub
    { json="$(status_json 0 "$why")" && printf '%s\n' "$json" | on_hub "$R_STATUS"; } || echo "(host-pi was not told)" >&2
  fi
  fail "$code" "$why"
fi
read -r found held < <(python3 -c 'import json, sys
b = json.load(open(sys.argv[1], encoding="utf-8"))
print(len(b["findings"]), len(b["held_back"]))' "$out/bundle.json") || fail 1 "could not read bundle.json"
python3 - "$(date +%Y-%m-%dT%H:%M:%S)" "$interval" "$held" > "$out/sync.json" <<'PY' || fail 1 "could not write sync.json"
import json, sys
synced, interval, held = sys.argv[1:4]
print(json.dumps({"synced": synced, "interval_s": int(interval), "paused": False, "error": None, "held_back": int(held)}))
PY

if [ "$dry" = 1 ]; then
  echo "Dry run: a real run would copy these to host-pi:/var/lib/fred-hub/learnings ($found findings, $held held back):"
  (cd "$out" && find . -type f -printf '%9s bytes  %P\n' | sort -k3)
  echo "sync.json: $(cat "$out/sync.json")"
  echo "Nothing was sent, no backup was made, marks and notes were not read."
  result="dry run: $found findings, $held held back"
  exit 0
fi

# ------------------------------------------------------------------ backup (only when the findings changed)
mkdir -p "$BACKUPS" || fail 1 "could not make $BACKUPS"
fp="$(cd "$FINDINGS" && find . -type f ! -name '*.tmp' -print0 | sort -z | xargs -0 -r sha256sum | sha256sum)"
fp="${fp%% *}"
if [ "$fp" != "$(cat "$BACKUPS/.fingerprint" 2>/dev/null)" ]; then
  tar -czf "$BACKUPS/learnings-$(date +%Y%m%d-%H%M%S).tar.gz" --exclude='*.tmp' -C "$ROOT/docs" learnings
  rc=$?
  [ "$rc" -le 1 ] || fail 1 "could not save the backup"   # 1 = a file changed while tar read it: still a backup
  printf '%s\n' "$fp" > "$BACKUPS/.fingerprint"
fi
mapfile -t old < <(ls -1 "$BACKUPS"/learnings-*.tar.gz 2>/dev/null | sort -r | tail -n +$((KEEP + 1)))
[ "${#old[@]}" -eq 0 ] || rm -f -- "${old[@]}"

# ------------------------------------------------------------------ copy, then read the marks and notes back
tar -C "$out" -cz . | on_hub "$R_SWAP" || fail 1 "could not copy the bundle to host-pi"
cp -f "$out/sync.json" "$LAST"
echo "Copied $found findings to host-pi ($held held back)."
missing=""
for what in marks notes; do
  read_back "$what" || missing="$missing $what"
done
[ -z "$missing" ] || fail 1 "copied $found findings, but could not read back:$missing (the old files were kept)"
result="copied $found findings ($held held back); marks and notes read back"
exit 0
