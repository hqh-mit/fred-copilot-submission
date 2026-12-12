#!/usr/bin/env bash
# One-time setup for client-pi, run from a USB stick on the Pi itself:
#   sudo bash /media/$USER/*/client_pi_setup.sh
# Turns on SSH, adds the jarvis login key, sets the wired switch address, and optionally joins eduroam.
# Holds no passwords. Safe to run again. Results are saved next to this script in client_pi_result.txt.
set -uo pipefail
ADDR="${1:-10.0.0.5}"
KEY='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKln2DcxK7b6K37opYHrjHF8UtjaG0Oj/TsnmJnlLXGb jarvis-to-fred-pis'

[ "$(id -u)" = 0 ] || { echo "Run it with: sudo bash $0" >&2; exit 1; }
case "$(hostname)" in
  hung-pi|isaac-pi|baran-pi|yoon-pi) echo "This is $(hostname), not client-pi. Nothing was changed." >&2; exit 1;;
esac
user="${SUDO_USER:-}"
[ -n "$user" ] && [ "$user" != root ] || { echo "Run it with sudo from your normal login." >&2; exit 1; }
home="$(getent passwd "$user" | cut -d: -f6)"
group="$(id -gn "$user")"
out="$(cd "$(dirname "$0")" && pwd)/client_pi_result.txt"

echo "1. Turning on SSH"
systemctl enable --now ssh

echo "2. Adding the login key for $user"
install -d -m 700 -o "$user" -g "$group" "$home/.ssh"
touch "$home/.ssh/authorized_keys"
grep -qxF "$KEY" "$home/.ssh/authorized_keys" || echo "$KEY" >> "$home/.ssh/authorized_keys"
chown "$user:$group" "$home/.ssh/authorized_keys"; chmod 600 "$home/.ssh/authorized_keys"

echo "3. Setting the wired address to $ADDR"
eth="$(nmcli -t -f UUID,TYPE con show | awk -F: '$2=="802-3-ethernet"{print $1; exit}')"
if [ -z "$eth" ]; then
  nmcli con add type ethernet ifname eth0 con-name fred-switch
  eth="$(nmcli -g connection.uuid con show fred-switch)"
fi
nmcli con mod "$eth" ipv4.method manual ipv4.addresses "$ADDR/24" ipv4.never-default yes ipv6.never-default yes \
  connection.autoconnect yes connection.autoconnect-priority 10
nmcli con up "$eth"

echo "4. eduroam (optional)"
read -rp "Kerberos username, or just press Enter to skip: " kerb
if [ -n "$kerb" ]; then
  read -rsp "Kerberos password (nothing shows while you type): " pw; echo
  nmcli con delete eduroam >/dev/null 2>&1
  nmcli con add type wifi ifname wlan0 con-name eduroam ssid eduroam wifi-sec.key-mgmt wpa-eap \
    802-1x.eap ttls 802-1x.phase2-auth mschapv2 802-1x.identity "${kerb%@mit.edu}@mit.edu" 802-1x.password "$pw"
  unset pw
  nmcli --wait 45 con up eduroam || echo "eduroam did not connect; see the result file."
fi

{
  echo "date: $(date)"
  echo "user: $user    hostname: $(hostname)"
  echo "ssh: $(systemctl is-active ssh)"
  ip -br addr
  nmcli dev status
  ping -c 2 -W 2 10.0.0.1 >/dev/null 2>&1 && echo "hung-pi over the switch: OK" || echo "hung-pi over the switch: FAILED"
  ping -c 2 -W 3 1.1.1.1 >/dev/null 2>&1 && echo "internet: OK" || echo "internet: none"
  echo "--- last Wi-Fi log lines"
  journalctl -u NetworkManager -u wpa_supplicant -n 30 --no-pager
} > /tmp/client_pi_result.txt 2>&1
cp /tmp/client_pi_result.txt "$out" 2>/dev/null && sync || echo "Couldn't write to the USB stick; the result is in /tmp/client_pi_result.txt"
echo; echo "===== DONE. Send Claude these lines ====="
sed '/^--- last/,$d' /tmp/client_pi_result.txt
