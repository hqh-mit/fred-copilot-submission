#!/usr/bin/env bash
# Add a teammate's personal login to one FrED Pi, and make the shared data folder.
# Naming: <name>-pi is the owner account on that person's own Pi; <name>-user is a
# person's login on other Pis (hung-user, isaac-user, baran-user, christian-user).
# Run from your own machine:
#   ssh <pi> 'sudo bash -s' < scripts/pi_add_user.sh <username> "<ssh public key line>"
#   ssh <pi> 'sudo bash -s' < scripts/pi_add_user.sh <username>   # password login instead; prints a one-time password
# Safe to run again: existing users and keys are left in place.
set -euo pipefail

user="${1:?usage: pi_add_user.sh <username> [ssh-public-key]}"
key="${2:-}"

if ! [[ "$user" =~ ^[a-z][a-z0-9-]{0,30}$ ]]; then
  echo "Username must be lowercase letters, digits or '-', starting with a letter." >&2; exit 1
fi

# Groups a FrED user needs: admin rights, GPIO/SPI/I2C hardware, the camera, serial, audio, Wi-Fi control.
groups=(sudo gpio spi i2c video dialout audio plugdev netdev input render)
have_groups=()
for g in "${groups[@]}"; do getent group "$g" >/dev/null && have_groups+=("$g"); done

if id "$user" >/dev/null 2>&1; then
  echo "User $user already exists; updating groups and key."
else
  adduser --disabled-password --gecos "" "$user" >/dev/null
  echo "Created user $user."
  if [ -z "$key" ]; then
    pw="$(tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 12)"
    echo "$user:$pw" | chpasswd
    chage -d 0 "$user"   # must pick a new password at first login
    echo "One-time password for $user: $pw   (they must change it at first login)"
  fi
fi
usermod -aG "$(IFS=,; echo "${have_groups[*]}")" "$user"

if [ -n "$key" ]; then
  home="$(getent passwd "$user" | cut -d: -f6)"
  install -d -m 700 -o "$user" -g "$user" "$home/.ssh"
  touch "$home/.ssh/authorized_keys"
  grep -qxF "$key" "$home/.ssh/authorized_keys" || echo "$key" >> "$home/.ssh/authorized_keys"
  chown "$user:$user" "$home/.ssh/authorized_keys"; chmod 600 "$home/.ssh/authorized_keys"
  echo "SSH key installed for $user."
  # Key-only accounts have no password, so sudo must not ask for one.
  # Access is already gated by their SSH key and the Tailscale share.
  if passwd -S "$user" | awk '{exit ($2=="P")}'; then
    rule="/etc/sudoers.d/90-fred-$user"
    echo "$user ALL=(ALL) NOPASSWD: ALL" > "$rule.tmp"
    if visudo -cf "$rule.tmp" >/dev/null; then mv "$rule.tmp" "$rule"; chmod 440 "$rule"; echo "sudo without password enabled for $user (key-only account)."
    else rm -f "$rule.tmp"; echo "WARNING: sudoers rule failed validation; not installed." >&2; fi
  fi
fi

# Shared data folder: everyone in group 'fred' can read and write; new files keep the group.
getent group fred >/dev/null || groupadd fred
usermod -aG fred "$user"
for u in $(getent group sudo | cut -d: -f4 | tr ',' ' '); do usermod -aG fred "$u"; done
install -d -m 2775 -g fred /srv/fred
setfacl -d -m g:fred:rwX /srv/fred 2>/dev/null || true
echo "Shared data folder: /srv/fred (group fred)."
echo "Done on $(hostname): $user in groups: $(id -nG "$user")"
