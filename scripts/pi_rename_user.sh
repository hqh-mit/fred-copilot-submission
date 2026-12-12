#!/usr/bin/env bash
# Rename a login on one FrED Pi: user, its own group, home folder, and its sudoers.d rule.
# Naming: <name>-pi is the owner account on that person's own Pi; <name>-user is a person's
# login on any other Pi (e.g. isaac-user, hung-user).
# Run from your own machine, as a different sudo user than the one being renamed:
#   ssh <pi> 'sudo bash -s' < scripts/pi_rename_user.sh <old> <new>
# The old user must not be logged in; its leftover processes are stopped.
set -euo pipefail

old="${1:?usage: pi_rename_user.sh <old> <new>}"
new="${2:?usage: pi_rename_user.sh <old> <new>}"

if ! [[ "$new" =~ ^[a-z][a-z0-9-]{0,30}$ ]]; then
  echo "New name must be lowercase letters, digits or '-', starting with a letter." >&2; exit 1
fi
if ! id "$old" >/dev/null 2>&1; then
  id "$new" >/dev/null 2>&1 && { echo "$(hostname): $old already renamed to $new."; exit 0; }
  echo "$(hostname): no user $old." >&2; exit 1
fi
id "$new" >/dev/null 2>&1 && { echo "$(hostname): $new already exists." >&2; exit 1; }
[ "$(id -un "${SUDO_USER:-root}")" = "$old" ] && { echo "Run this as another sudo user, not $old." >&2; exit 1; }

loginctl terminate-user "$old" 2>/dev/null || true
pkill -KILL -u "$old" 2>/dev/null || true
sleep 1
pgrep -u "$old" >/dev/null && { echo "$(hostname): $old still has processes; not renamed." >&2; exit 1; }

usermod -l "$new" -d "/home/$new" -m "$old"
getent group "$old" >/dev/null && groupmod -n "$new" "$old"

rule="/etc/sudoers.d/90-fred-$old"
if [ -f "$rule" ]; then
  sed "s/^$old /$new /" "$rule" > "/etc/sudoers.d/90-fred-$new.tmp"
  if visudo -cf "/etc/sudoers.d/90-fred-$new.tmp" >/dev/null; then
    mv "/etc/sudoers.d/90-fred-$new.tmp" "/etc/sudoers.d/90-fred-$new"; chmod 440 "/etc/sudoers.d/90-fred-$new"; rm -f "$rule"
  else
    rm -f "/etc/sudoers.d/90-fred-$new.tmp"; echo "WARNING: sudoers rule for $new failed validation; old rule left." >&2
  fi
fi

for f in /etc/lightdm/lightdm.conf /etc/systemd/system/getty@tty1.service.d/autologin.conf; do
  [ -f "$f" ] && sed -i -e "s/^autologin-user=$old\$/autologin-user=$new/" -e "s/--autologin $old /--autologin $new /" "$f"
done

echo "$(hostname): renamed $old -> $new ($(id "$new"))"
