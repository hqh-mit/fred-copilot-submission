#!/usr/bin/env bash
# Give every login on this Pi a prompt that shows the Pi's name as a coloured badge,
# so nobody types a command on the wrong Pi. Each Pi gets its own colour.
#   ssh <pi> 'sudo bash -s' < scripts/pi_prompt.sh
# Safe to run again. Undo: delete /etc/fred-prompt.sh (the hook line in each .bashrc then does nothing).
set -euo pipefail

cat > /etc/fred-prompt.sh <<'EOF'
# FrED: coloured Pi name in the prompt (installed by fred-copilot scripts/pi_prompt.sh)
case "$(hostname)" in
  hung-pi)   _fred_bg=44 ;;  # blue
  isaac-pi)  _fred_bg=42 ;;  # green
  baran-pi)  _fred_bg=43 ;;  # yellow
  yoon-pi)   _fred_bg=45 ;;  # magenta
  host-pi) _fred_bg=46 ;;  # cyan
  *)         _fred_bg=41 ;;  # red: unknown Pi
esac
if [ "$(id -u)" -eq 0 ]; then _fred_user='\[\e[1;31m\]\u\[\e[0m\]'; else _fred_user='\u'; fi
PS1='\[\e[1;30;'"$_fred_bg"'m\] \h \[\e[0m\] '"$_fred_user"':\[\e[1;34m\]\w\[\e[0m\]\$ '
case "$TERM" in xterm*|rxvt*) PS1="\[\e]0;\u@\h: \w\a\]$PS1" ;; esac
unset _fred_bg _fred_user
EOF
chmod 644 /etc/fred-prompt.sh

hook='[ -f /etc/fred-prompt.sh ] && . /etc/fred-prompt.sh  # FrED prompt'
for rc in /etc/skel/.bashrc /root/.bashrc /home/*/.bashrc; do
  [ -f "$rc" ] && [ ! -L "$rc" ] || continue
  grep -qF '/etc/fred-prompt.sh' "$rc" || printf '\n%s\n' "$hook" >> "$rc"
done
echo "$(hostname): prompt installed for $(ls /home | tr '\n' ' ')root"
