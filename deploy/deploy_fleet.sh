#!/usr/bin/env bash
# Put the FrED fleet (agent on every Pi, broker and hub on host-pi) onto the Pis.
# Run from jarvis, from the repo root:
#   deploy/deploy_fleet.sh hub                       # broker, hub, team site and kiosk on host-pi
#   deploy/deploy_fleet.sh voice                     # speech services and the kiosk microphone on host-pi
#   deploy/deploy_fleet.sh doctor                    # Doctor mode's camera, mic and speaker service on host-pi
#   deploy/deploy_fleet.sh agent hung-pi isaac-pi    # the agent on these Pis (do the hub first)
#   deploy/deploy_fleet.sh agents                    # the agent on all five Pis
#   deploy/deploy_fleet.sh status                    # is everything running?
# Option (before or after the subcommand):
#   --sudo-pass-file <file>           sudo password for every Pi whose login needs one
#   --sudo-pass-file <pi>=<file>      sudo password for that Pi only (repeat as needed)
# Every Pi is reached as hung-user, whose sudo needs no password (since 2026-12-03), so the
# password option is only for a Pi reached some other way. The password file is read on jarvis only: its first
# line goes to `sudo -S` over the ssh connection's input. It is never printed, never in a command
# line, never written on a Pi. Keep the file mode 600 and delete it when done.
#
# Safe to run again: existing passwords, roles.toml and autostart lines are kept.
#
# MQTT logins and passwords (nothing is stored on jarvis or in the repo, nothing is printed):
# - Each Pi logs in to the broker as its own name; the hub logs in as "hub".
# - The hub's password is made on host-pi and lives in /etc/fred-fleet/hub.env (root, 600).
# - For an agent, three ssh connections are joined by pipes, so the password only ever passes
#   through jarvis in pipe buffers:
#     1. the Pi sends its current password from /etc/fred-fleet/agent.env (an empty line if none),
#     2. host-pi keeps that password, or makes a new random one if there was none, writes its
#        hash into /etc/mosquitto/fred.passwd (with `mosquitto_passwd -U` on a file in /run, which
#        is memory), reloads mosquitto and sends the password on,
#     3. the Pi writes it into /etc/fred-fleet/agent.env (root, 600).
#   Each remote step reads its secret from its input, never from its command line.
# - Every remote step first reads a marker line from its input. If sudo did not take the
#   password line (for example a login that needs no sudo password), the step sees the password
#   instead of the marker and stops without doing anything or showing it.
#
# On the Pis: code in /opt/fred-fleet (root-owned, read-only for others), settings in
# /etc/fred-fleet, hub database in /var/lib/fred-hub, speech programs and models in /opt/fred-voice
# (host-pi). See fleet/README.md.
set -euo pipefail

PIS=(hung-pi isaac-pi baran-pi yoon-pi host-pi)   # same as FLEET in fleet/common.py
HUB=host-pi
HUB_ADDR=10.0.0.5
HUB_OWNER=host-user                               # the hub's owner login (screen, voice); not <name>-pi
OWNER_LOGIN_PIS=" "                                # none since 2026-12-03: every Pi is reached as hung-user
MARK="FRED-STREAM-7c1e"
REMOTE_SCRIPT=/opt/fred-fleet/deploy/deploy_fleet.sh
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15)

say() { echo "$*"; }
warn() { echo "WARNING: $*" >&2; }
die() { echo "$*" >&2; exit 1; }

usage() {
  sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

is_pi() { [[ " ${PIS[*]} " == *" $1 "* ]]; }

# =============================================================== parts that run on a Pi, as root
# The jarvis side calls these through: bash /opt/fred-fleet/deploy/deploy_fleet.sh _r_<step> ...

valid_pass() { [[ "$1" =~ ^[A-Za-z0-9]{24,128}$ ]]; }
new_pass() { python3 -c 'import secrets; print(secrets.token_hex(24))'; }

apt_need() {  # apt_need <package>...: install the ones that are missing
  local missing=() p
  for p in "$@"; do
    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || missing+=("$p")
  done
  [ "${#missing[@]}" -eq 0 ] && return 0
  say "Installing ${missing[*]} (this can take a few minutes)."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq "${missing[@]}" >/dev/null
}

# Put one login into /etc/mosquitto/fred.passwd, hashed. The password comes in a variable and goes
# to a file in /run (memory), never onto a command line.
set_mqtt_user() {  # set_mqtt_user <user> <password>
  local user="$1" pass="$2" tmpd file=/etc/mosquitto/fred.passwd
  tmpd="$(mktemp -d /run/fred-passwd.XXXXXX)"
  chmod 700 "$tmpd"
  ( umask 077; printf '%s:%s\n' "$user" "$pass" > "$tmpd/one" )
  mosquitto_passwd -U "$tmpd/one" >/dev/null
  touch "$file"
  { grep -v "^${user}:" "$file" || true; cat "$tmpd/one"; } > "$tmpd/all"
  install -m 600 -o mosquitto -g mosquitto "$tmpd/all" "$file"
  rm -rf "$tmpd"
}

r_hub() {
  local src=/opt/fred-fleet/deploy owner=$HUB_OWNER pass="" home
  [ "$(hostname)" = "$HUB" ] || die "This is $(hostname), not $HUB. Nothing was changed."
  say "1. Packages"
  apt_need mosquitto python3-paho-mqtt python3-markdown chromium curl

  say "2. Hub login and folders"
  getent group fred-hub >/dev/null || groupadd --system fred-hub
  id fred-hub >/dev/null 2>&1 || useradd --system --gid fred-hub --no-create-home \
    --home-dir /var/lib/fred-hub --shell /usr/sbin/nologin fred-hub
  install -d -m 755 -o root -g root /etc/fred-fleet
  if [ -e /etc/fred-fleet/roles.toml ]; then
    say "   Keeping the existing /etc/fred-fleet/roles.toml."
  else
    install -m 640 -o root -g fred-hub "$src/roles.example.toml" /etc/fred-fleet/roles.toml
    say "   Made /etc/fred-fleet/roles.toml from the example: put the real Tailscale logins in it."
  fi
  chgrp fred-hub /etc/fred-fleet/roles.toml; chmod 640 /etc/fred-fleet/roles.toml

  say "3. Broker logins"
  [ -r /etc/fred-fleet/hub.env ] && pass="$(sed -n 's/^FRED_MQTT_PASS=//p' /etc/fred-fleet/hub.env | head -n1)"
  if valid_pass "$pass"; then say "   Keeping the hub's broker password."; else pass="$(new_pass)"; say "   Made a new broker password for the hub."; fi
  umask 077
  cat > /etc/fred-fleet/hub.env.new <<EOF
FRED_MQTT_PASS=$pass
FRED_BROKER=127.0.0.1
FRED_ROLES=/etc/fred-fleet/roles.toml
FRED_DOCS=/opt/fred-fleet/docs
FRED_DB=/var/lib/fred-hub/hub.sqlite
FRED_SITE_PORT=8080
FRED_KIOSK_PORT=8081
FRED_LLM_URL=http://10.0.0.2:9990/v1
EOF
  umask 022
  chown root:root /etc/fred-fleet/hub.env.new; chmod 600 /etc/fred-fleet/hub.env.new
  mv /etc/fred-fleet/hub.env.new /etc/fred-fleet/hub.env
  set_mqtt_user hub "$pass"
  pass=""
  cat > /etc/mosquitto/fred.acl.new <<'EOF'
# Written by deploy_fleet.sh. The hub sees and sends everything under fred/;
# each Pi (logged in as its own name) only its own fred/<name>/... topics.
user hub
topic readwrite fred/#

pattern readwrite fred/%u/#
EOF
  install -m 600 -o mosquitto -g mosquitto /etc/mosquitto/fred.acl.new /etc/mosquitto/fred.acl
  rm -f /etc/mosquitto/fred.acl.new
  install -m 644 -o root -g root "$src/mosquitto-fred.conf" /etc/mosquitto/conf.d/fred.conf
  # 10.0.0.5 only exists once the wired link is up, so keep retrying instead of giving up at boot.
  install -d -m 755 /etc/systemd/system/mosquitto.service.d
  cat > /etc/systemd/system/mosquitto.service.d/fred.conf <<'EOF'
# Written by deploy_fleet.sh: keep retrying until the wired address 10.0.0.5 exists.
[Unit]
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0
[Service]
Restart=on-failure
RestartSec=5
EOF

  say "4. Services"
  install -m 644 -o root -g root "$src/fred-hub.service" /etc/systemd/system/fred-hub.service
  install -m 644 -o root -g root "$src/fred-ask.service" /etc/systemd/system/fred-ask.service
  systemctl daemon-reload
  systemctl enable --quiet mosquitto fred-hub
  # fred-ask is started, never restarted here: a restart drops the question it is holding.
  # After a change to fleet/hub/ask_keeper.py, restart it by hand between questions.
  systemctl enable --quiet --now fred-ask
  systemctl restart mosquitto
  systemctl restart fred-hub

  say "5. Tailscale (tailnet only, never Funnel)"
  if command -v tailscale >/dev/null; then
    tailscale serve --bg --https=443 http://127.0.0.1:8080 >/dev/null
    tailscale serve status || true
  else
    warn "tailscale is not installed; the team site is only on 127.0.0.1:8080."
  fi

  say "6. Kiosk on the touchscreen"
  home="$(getent passwd "$owner" | cut -d: -f6)"
  if [ -z "$home" ]; then
    warn "No $owner login here; kiosk not set up."
  else
    local dir="$home/.config/labwc" file line
    file="$dir/autostart"
    line="$(grep 'fred-kiosk' "$src/kiosk-autostart")"
    install -d -m 755 -o "$owner" -g "$(id -gn "$owner")" "$home/.config" "$dir"
    if [ ! -e "$file" ]; then
      # labwc runs only the first autostart it finds unless started with -m (merge). Without
      # merge, a new personal file would hide the system one (panel, desktop), so copy it first.
      if pgrep -u "$owner" -a labwc 2>/dev/null | grep -Eq -- ' (-m|--merge-config)( |$)'; then
        : > "$file"
      else
        cp /etc/xdg/labwc/autostart "$file" 2>/dev/null || : > "$file"
      fi
    fi
    if grep -qF "$line" "$file"; then
      say "   Kiosk line already there."
    else
      { grep -v '# fred-kiosk$' "$file" || true; echo "$line"; } > "$file.new"
      mv "$file.new" "$file"
      say "   Added the kiosk line to $file (starts at the next login, or reboot host-pi)."
    fi
    chown "$owner:$(id -gn "$owner")" "$file"; chmod 644 "$file"
  fi

  say "7. Result"
  say "   mosquitto: $(systemctl is-active mosquitto || true)"
  say "   fred-hub:  $(systemctl is-active fred-hub || true)"
  say "   fred-ask:  $(systemctl is-active fred-ask || true)"
}

# Step 2 of the agent password relay (see the header): runs on the hub. Reads the Pi's current
# password from its input, sends the password to use on its output. Messages go to stderr only.
r_hub_user() {
  local pi="${1:-}" pass=""
  exec 3>&1 1>&2
  is_pi "$pi" || die "Unknown Pi '$pi'."
  [ -f /etc/mosquitto/conf.d/fred.conf ] || die "The broker is not set up on $HUB yet. Run: deploy/deploy_fleet.sh hub"
  IFS= read -r pass || true
  if valid_pass "$pass"; then say "   Keeping $pi's broker password."; else pass="$(new_pass)"; say "   Made a new broker password for $pi."; fi
  set_mqtt_user "$pi" "$pass"
  systemctl reload mosquitto 2>/dev/null || systemctl restart mosquitto
  printf '%s\n' "$pass" >&3
}

# Step 1 of the relay: runs on the agent Pi. Sends its current password, or an empty line.
r_get_pass() {
  local pass=""
  [ -r /etc/fred-fleet/agent.env ] && pass="$(sed -n 's/^FRED_MQTT_PASS=//p' /etc/fred-fleet/agent.env | head -n1)"
  valid_pass "$pass" || pass=""
  printf '%s\n' "$pass"
}

# Step 3 of the relay: runs on the agent Pi. Reads the password from its input.
r_agent() {
  local pi="${1:-}" machine broker owner dir py pass="" since
  is_pi "$pi" || die "Unknown Pi '$pi'."
  [ "$(hostname)" = "$pi" ] || die "This is $(hostname), not $pi. Nothing was changed."
  IFS= read -r pass || true
  valid_pass "$pass" || die "No broker password came from $HUB; nothing was changed on $pi."
  owner="$pi"; [ "$pi" = "$HUB" ] && owner=$HUB_OWNER
  dir="/home/$owner/Desktop/fred"
  if [ "$pi" = "$HUB" ]; then machine=0; broker=127.0.0.1; else machine=1; broker=$HUB_ADDR; fi

  apt_need python3-paho-mqtt
  if [ "$machine" = 1 ]; then
    py="$dir/fred-venv/bin/python"
    [ -x "$py" ] || die "No FrED venv at $dir/fred-venv on $pi; set up the FrED app first. Nothing was changed."
  else
    py=/usr/bin/python3   # host-pi has no ADC or camera, so no Blinka needed
  fi
  "$py" -c 'import paho.mqtt.client' 2>/dev/null \
    || die "$py can't load paho-mqtt (was fred-venv made with --system-site-packages?). Nothing was changed."

  install -d -m 755 -o root -g root /etc/fred-fleet
  umask 077
  cat > /etc/fred-fleet/agent.env.new <<EOF
FRED_PI=$pi
FRED_OWNER=$owner
FRED_DIR=$dir
FRED_MACHINE=$machine
FRED_BROKER=$broker
FRED_MQTT_PASS=$pass
EOF
  umask 022
  pass=""
  chown root:root /etc/fred-fleet/agent.env.new; chmod 600 /etc/fred-fleet/agent.env.new
  mv /etc/fred-fleet/agent.env.new /etc/fred-fleet/agent.env

  sed "s|@FRED_PYTHON@|$py|" /opt/fred-fleet/deploy/fred-agent.service > /etc/systemd/system/fred-agent.service
  chmod 644 /etc/systemd/system/fred-agent.service
  systemctl daemon-reload
  systemctl enable --quiet fred-agent
  since="$(date +%s)"
  systemctl restart fred-agent
  # Wait for the agent itself to say it reached the broker (up to 20 s), not a fixed time.
  for _ in $(seq 40); do
    journalctl -u fred-agent --since "@$since" -o cat --no-pager 2>/dev/null | grep -q "connected to broker" && break
    sleep 0.5
  done
  if journalctl -u fred-agent --since "@$since" -o cat --no-pager 2>/dev/null | grep -q "connected to broker"; then
    say "   $pi: agent $(systemctl is-active fred-agent || true), connected to the broker."
  else
    say "   $pi: agent $(systemctl is-active fred-agent || true), NOT connected to the broker yet. Last lines:"
    journalctl -u fred-agent -n 5 -o cat --no-pager || true
  fi
}

# Speech for voice mode, host-pi only: whisper-server (speech to text, fred-stt, 127.0.0.1:8091) and the Piper wrapper
# fleet/voice/tts_server.py (text to speech, fred-tts, 127.0.0.1:8092), both as the system user fred-voice.
# whisper.cpp and Piper were set up by hand in the owner's home, which a service with ProtectHome=yes can't read, so
# the program, libraries, model, Piper venv and voice are copied into /opt/fred-voice (root-owned, read-only for
# others). Big files are copied again only when the original changed. Also installs the Chromium rule that lets the
# kiosk page (http://127.0.0.1:8081) use the microphone without asking at every Chromium start.
VOICE_DIR=/opt/fred-voice
VOICE_NAME=en_US-lessac-medium

put_file() {  # put_file <mode> <src> <dst>: copy when missing or changed. Written beside it and renamed, so a running
              # program keeps its old copy until it restarts.
  local mode="$1" src="$2" dst="$3"
  if [ -f "$dst" ] && ! [ "$src" -nt "$dst" ] && [ "$(stat -Lc %s "$src")" = "$(stat -c %s "$dst")" ]; then
    return 0
  fi
  install -p -m "$mode" -o root -g root "$src" "$dst.new"
  mv -f "$dst.new" "$dst"
  say "   Copied ${dst##*/}."
}

voice_result() {  # voice_result <unit> <yes|no> <address>
  if [ "$2" = yes ]; then
    say "   $1: $(systemctl is-active "$1" || true), answering on $3."
  else
    say "   $1: $(systemctl is-active "$1" || true), NOT answering on $3 yet. Last lines:"
    journalctl -u "$1" -n 5 -o cat --no-pager || true
  fi
}

r_voice() {
  local src=/opt/fred-fleet/deploy d=$VOICE_DIR home wsrc venv vsrc f lib stamp end stt=no tts=no
  [ "$(hostname)" = "$HUB" ] || die "This is $(hostname), not $HUB. Nothing was changed."
  home="$(getent passwd "$HUB_OWNER" | cut -d: -f6)" || true
  [ -n "$home" ] || die "No $HUB_OWNER login on $HUB. Nothing was changed."
  wsrc="$home/whisper.cpp"; venv="$home/piper-env"; vsrc="$home/piper-voices/$VOICE_NAME.onnx"
  for f in "$wsrc/build/bin/whisper-server" "$wsrc/models/ggml-base.en.bin" "$venv/bin/python3" "$vsrc" "$vsrc.json"; do
    [ -e "$f" ] || die "Missing $f (whisper.cpp and Piper are set up by hand as $HUB_OWNER). Nothing was changed."
  done
  for lib in libwhisper libggml libggml-base libggml-cpu; do
    compgen -G "$wsrc/build/bin/$lib.so*" >/dev/null \
      || die "Missing $wsrc/build/bin/$lib.so* (whisper.cpp must be built with shared libraries). Nothing was changed."
  done

  say "1. Packages"
  apt_need curl ffmpeg                            # whisper-server --convert needs ffmpeg

  say "2. Speech login and folders"
  getent group fred-voice >/dev/null || groupadd --system fred-voice
  id fred-voice >/dev/null 2>&1 || useradd --system --gid fred-voice --no-create-home \
    --home-dir /nonexistent --shell /usr/sbin/nologin fred-voice
  install -d -m 755 -o root -g root "$d" "$d/whisper" "$d/piper"

  say "3. Speech to text: whisper-server, its libraries and the base.en model"
  put_file 755 "$wsrc/build/bin/whisper-server" "$d/whisper/whisper-server"
  for f in "$wsrc"/build/bin/lib*.so*; do put_file 644 "$f" "$d/whisper/${f##*/}"; done
  put_file 644 "$wsrc/models/ggml-base.en.bin" "$d/whisper/ggml-base.en.bin"

  say "4. Text to speech: the Piper venv and the $VOICE_NAME voice"
  stamp="$d/piper-env/.copied-by-deploy"          # made after each copy: anything newer in $venv means copy again
  if [ ! -x "$d/piper-env/bin/python3" ] || [ ! -e "$stamp" ] \
     || [ -n "$(find "$venv" -newer "$stamp" -not -path '*/__pycache__*' -print -quit)" ]; then
    say "   Copying $venv (a minute or two)."
    rm -rf "$d/piper-env.new" "$d/piper-env.old"
    cp -a "$venv" "$d/piper-env.new"
    touch "$d/piper-env.new/.copied-by-deploy"
    [ -e "$d/piper-env" ] && mv "$d/piper-env" "$d/piper-env.old"
    mv "$d/piper-env.new" "$d/piper-env"
    rm -rf "$d/piper-env.old"
  else
    say "   Keeping $d/piper-env (nothing changed in $venv since the last copy)."
  fi
  put_file 644 "$vsrc" "$d/piper/$VOICE_NAME.onnx"
  put_file 644 "$vsrc.json" "$d/piper/$VOICE_NAME.onnx.json"
  chown -R root:root "$d"
  chmod -R go+rX,go-w "$d"

  say "5. Services and the kiosk microphone rule"
  install -m 644 -o root -g root "$src/fred-stt.service" /etc/systemd/system/fred-stt.service
  install -m 644 -o root -g root "$src/fred-tts.service" /etc/systemd/system/fred-tts.service
  install -d -m 755 -o root -g root /etc/chromium/policies/managed
  install -m 644 -o root -g root "$src/chromium-voice-policy.json" /etc/chromium/policies/managed/fred-voice.json
  systemctl daemon-reload
  systemctl enable --quiet fred-stt fred-tts
  systemctl restart fred-stt fred-tts

  say "6. Result (waiting up to 60 s for both to answer)"
  end=$((SECONDS + 60))
  while [ "$SECONDS" -lt "$end" ]; do
    if [ "$stt" = no ] && curl -sf -o /dev/null --max-time 2 http://127.0.0.1:8091/; then stt=yes; fi
    if [ "$tts" = no ] && curl -sf -o /dev/null --max-time 2 http://127.0.0.1:8092/health; then tts=yes; fi
    [ "$stt" = yes ] && [ "$tts" = yes ] && break
    sleep 1
  done
  voice_result fred-stt "$stt" 127.0.0.1:8091
  voice_result fred-tts "$tts" 127.0.0.1:8092
  say "   The kiosk browser picks up the microphone rule at its next start (reboot host-pi or log in again)."
}

# Doctor mode's media service on host-pi. A systemd USER service of host-user, because the USB mic and speaker are
# reached through that login's sound system (deploy/fred-doctor.service says more). Starting it opens no device: the
# camera and mic stay closed until someone starts doctor mode.
r_doctor() {
  local src=/opt/fred-fleet/deploy owner=$HUB_OWNER home uid dir end up=no
  [ "$(hostname)" = "$HUB" ] || die "This is $(hostname), not $HUB. Nothing was changed."
  home="$(getent passwd "$owner" | cut -d: -f6)" || true
  [ -n "$home" ] || die "No $owner login on $HUB. Nothing was changed."
  uid="$(id -u "$owner")"
  [ -S "/run/user/$uid/bus" ] || die "$owner is not logged in on $HUB (the touchscreen desktop). Nothing was changed."
  as_owner() { runuser -u "$owner" -- env HOME="$home" XDG_RUNTIME_DIR="/run/user/$uid" "$@"; }

  say "1. Packages"
  apt_need ffmpeg python3-pil curl

  say "2. Service for $owner"
  dir="$home/.config/systemd/user"
  as_owner install -D -m 644 "$src/fred-doctor.service" "$dir/fred-doctor.service"
  as_owner systemctl --user daemon-reload
  as_owner systemctl --user enable --quiet fred-doctor
  as_owner systemctl --user restart fred-doctor

  say "3. Result (waiting up to 30 s for it to answer)"
  end=$((SECONDS + 30))
  while [ "$SECONDS" -lt "$end" ]; do
    if curl -sf -o /dev/null --max-time 2 http://127.0.0.1:8093/status; then up=yes; break; fi
    sleep 1
  done
  if [ "$up" = yes ]; then
    say "   fred-doctor: $(as_owner systemctl --user is-active fred-doctor || true), answering on 127.0.0.1:8093."
  else
    say "   fred-doctor: NOT answering on 127.0.0.1:8093. Last lines:"
    journalctl "_SYSTEMD_USER_UNIT=fred-doctor.service" -n 8 -o cat --no-pager || true
  fi
}

case "${1:-}" in
  _r_hub) r_hub; exit ;;
  _r_doctor) r_doctor; exit ;;
  _r_hub_user) r_hub_user "${2:-}"; exit ;;
  _r_get_pass) r_get_pass; exit ;;
  _r_agent) r_agent "${2:-}"; exit ;;
  _r_voice) r_voice; exit ;;
esac

# =============================================================== the jarvis side

declare -A PASS_FOR=()
PASS_ALL=""

ssh_target() {
  echo "hung-user@$1"   # passwordless sudo on all five Pis (key-only account, scripts/pi_add_user.sh)
}

pass_file_for() {
  [[ "$OWNER_LOGIN_PIS" == *" $1 "* ]] || return 0   # hung-user logins: sudo needs no password
  echo "${PASS_FOR[$1]:-$PASS_ALL}"
}

need_pass() {  # need_pass <pi>...: stop early if a Pi needs a sudo password we don't have
  local pi
  for pi in "$@"; do
    if [[ "$OWNER_LOGIN_PIS" == *" $pi "* ]] && [ -z "$(pass_file_for "$pi")" ]; then
      die "$pi is reached as its owner login, whose sudo needs a password. Add --sudo-pass-file <file> (or $pi=<file>)."
    fi
  done
}

send_pass() {  # first line of the file, with a newline; printf is built in, so not on any command line
  local line=""
  IFS= read -r line < "$1" || [ -n "$line" ] || die "The sudo password file $1 is empty."
  printf '%s\n' "$line"
}

# as_root <pi> <bash commands>: run as root on the Pi. Our input is passed on to the commands.
as_root() {
  local pi="$1" cmd="$2" target pf payload
  target="$(ssh_target "$pi")"
  payload="IFS= read -r m; [ \"\$m\" = $MARK ] || { echo 'sudo did not take the password line as expected; nothing was done.' >&2; exit 3; }; $cmd"
  pf="$(pass_file_for "$pi")"
  if [ -n "$pf" ]; then
    { send_pass "$pf"; echo "$MARK"; cat; } | ssh "${SSH_OPTS[@]}" "$target" "sudo -S -k -p '' bash -c $(printf %q "$payload")"
  else
    { echo "$MARK"; cat; } | ssh "${SSH_OPTS[@]}" "$target" "sudo -n bash -c $(printf %q "$payload")"
  fi
}

remote() {  # remote <pi> <step> [args]: run a step of this script on the Pi (it must be copied there)
  local pi="$1"; shift
  as_root "$pi" "[ -f $REMOTE_SCRIPT ] || { echo 'The fleet code is not on $pi yet (deploy the hub first for agents).' >&2; exit 4; }
    exec bash $REMOTE_SCRIPT $*"
}

# Copy fleet/ (no tests, no caches), sim/ (the hub imports its rules) and deploy/ to /opt/fred-fleet; for the hub
# also the team docs.
copy_code() {
  local pi="$1" extra=() f
  if [ "$pi" = "$HUB" ]; then
    for f in docs/TODO.md docs/TEAM.md; do [ -f "$f" ] && extra+=("$f"); done
  fi
  say "Copying the fleet code to $pi:/opt/fred-fleet"
  tar -cz --owner=0 --group=0 \
      --exclude=__pycache__ --exclude='*.pyc' --exclude=fleet/tests --exclude='sim/test_*.py' \
      --exclude=deploy/roles.toml --exclude='deploy/*.env' \
      fleet sim deploy "${extra[@]}" \
    | as_root "$pi" 'set -e
      install -d -m 755 -o root -g root /opt/fred-fleet
      rm -rf /opt/fred-fleet/.incoming; install -d -m 700 /opt/fred-fleet/.incoming
      tar -xz --no-same-owner --no-same-permissions -C /opt/fred-fleet/.incoming
      cd /opt/fred-fleet
      for d in fleet sim deploy docs; do
        [ -e ".incoming/$d" ] || continue
        rm -rf "$d.old"; [ -e "$d" ] && mv "$d" "$d.old"; mv ".incoming/$d" "$d"; rm -rf "$d.old"
      done
      rm -rf .incoming
      printf "what: Fleet agent and hub code (fleet/, sim/ and deploy/ from the repo)\nwho: deploy/deploy_fleet.sh\nused-by: fred-agent, fred-hub on host-pi\nkind: code\n" > .label
      chown -R root:root /opt/fred-fleet; chmod -R u=rwX,go=rX /opt/fred-fleet'
}

deploy_hub() {
  need_pass "$HUB"
  say "== Hub on $HUB"
  copy_code "$HUB"
  remote "$HUB" _r_hub </dev/null
}

deploy_voice() {
  need_pass "$HUB"
  say "== Speech services on $HUB"
  copy_code "$HUB"
  remote "$HUB" _r_voice </dev/null
}

deploy_doctor() {
  need_pass "$HUB"
  say "== Doctor mode media service on $HUB"
  copy_code "$HUB"
  remote "$HUB" _r_doctor </dev/null
}

deploy_agent() {
  local pi="$1"
  is_pi "$pi" || die "Unknown Pi '$pi'. Pis: ${PIS[*]}"
  need_pass "$pi" "$HUB"
  say "== Agent on $pi"
  copy_code "$pi"
  say "Setting the broker login for $pi"
  remote "$pi" _r_get_pass </dev/null \
    | remote "$HUB" _r_hub_user "$pi" \
    | remote "$pi" _r_agent "$pi"
}

status() {
  local pi target pf
  for pi in "${PIS[@]}"; do
    target="$(ssh_target "$pi")"
    if ! ssh "${SSH_OPTS[@]}" "$target" true 2>/dev/null; then
      say "$pi: can't reach it over ssh ($target)."
      continue
    fi
    say "$pi: agent $(ssh "${SSH_OPTS[@]}" "$target" 'systemctl is-active fred-agent' 2>/dev/null || true)"
    pf="$(pass_file_for "$pi")"
    if [[ "$OWNER_LOGIN_PIS" == *" $pi "* ]] && [ -z "$pf" ]; then
      say "  (log lines need --sudo-pass-file for $pi)"
    else
      say "  last log: $(as_root "$pi" 'journalctl -u fred-agent -n 1 -o cat --no-pager' </dev/null 2>&1 || true)"
    fi
    if [ "$pi" = "$HUB" ]; then
      say "  mosquitto: $(ssh "${SSH_OPTS[@]}" "$target" 'systemctl is-active mosquitto' 2>/dev/null || true)"
      say "  fred-hub:  $(ssh "${SSH_OPTS[@]}" "$target" 'systemctl is-active fred-hub' 2>/dev/null || true)"
      say "  fred-stt:  $(ssh "${SSH_OPTS[@]}" "$target" 'systemctl is-active fred-stt' 2>/dev/null || true)"
      say "  fred-tts:  $(ssh "${SSH_OPTS[@]}" "$target" 'systemctl is-active fred-tts' 2>/dev/null || true)"
      say "  fred-doctor: $(ssh "${SSH_OPTS[@]}" "$target" 'curl -sf -o /dev/null --max-time 3 http://127.0.0.1:8093/status && echo answering || echo not answering' 2>/dev/null || true)"
      if [ -n "$pf" ]; then
        say "  tailscale serve:"
        as_root "$pi" 'tailscale serve status' </dev/null 2>&1 | sed 's/^/    /' || true
      fi
    fi
  done
}

# ---- arguments
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --sudo-pass-file)
      [ $# -ge 2 ] || usage 1
      spec="$2"; shift 2
      if [[ "$spec" == *=* ]] && is_pi "${spec%%=*}"; then
        [ -r "${spec#*=}" ] || die "Can't read ${spec#*=}."
        PASS_FOR["${spec%%=*}"]="${spec#*=}"
      else
        [ -r "$spec" ] || die "Can't read $spec."
        PASS_ALL="$spec"
      fi ;;
    -h|--help) usage 0 ;;
    *) args+=("$1"); shift ;;
  esac
done
set -- "${args[@]+"${args[@]}"}"

[ -d fleet ] && [ -f deploy/fred-agent.service ] || die "Run this from the repo root (the folder with fleet/ and deploy/)."

case "${1:-}" in
  hub) deploy_hub ;;
  voice) deploy_voice ;;
  doctor) deploy_doctor ;;
  agent)
    shift
    [ $# -gt 0 ] || die "Which Pi? For example: deploy/deploy_fleet.sh agent hung-pi"
    for pi in "$@"; do is_pi "$pi" || die "Unknown Pi '$pi'. Pis: ${PIS[*]}"; done
    for pi in "$@"; do deploy_agent "$pi"; done ;;
  agents) for pi in "${PIS[@]}"; do deploy_agent "$pi"; done ;;
  status) status ;;
  *) usage 1 ;;
esac
