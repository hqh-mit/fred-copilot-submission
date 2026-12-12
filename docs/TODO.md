# To do

Updated 2026-12-04. Project due 2026-12-09.

## Remote view (full desktop over Tailscale)
- [x] hung-pi (`HUNG-PI-TAILNET-ADDRESS:5900`)
- [ ] host-pi (`host-pi.YOUR-TAILNET.ts.net:5900`): tick when Hung has connected from the laptop
- [x] isaac-pi and baran-pi: on, Tailscale only (2026-12-03, owners OK)
- [x] yoon-pi: on, Tailscale only (2026-12-03)

## Fleet site (https://host-pi.YOUR-TAILNET.ts.net, tailnet only)
- [x] **Fleet agents could not read the thermistor or run actions** (found 2026-12-04 04:15): every thermistor reading leaked one `/dev/spidev0.0` file, so after about 1.5 h each FrED agent hit its 1024-file limit and reported "Too many open files" for readings, checks and, very likely, Stop. Fixed (`close_spi_file` in `fleet/agent/fred_agent.py`) and the agent redeployed to hung-pi, isaac-pi, baran-pi and yoon-pi at 04:20; hung-pi then held 7 files, steady. Check `ls /proc/$(systemctl show -p MainPID --value fred-agent)/fd | wc -l` stays small after a day.
- [x] Broker, hub and site on host-pi; agents on all five Pis; all reporting (2026-12-03)
- [ ] Share host-pi with the three teammates: Tailscale admin console → Machines → host-pi → Share
- [ ] Check each teammate shows as an operator, not a viewer (their Tailscale login must match `/etc/fred-fleet/roles.toml` on host-pi)
- [x] Kiosk on the touchscreen: came back on its own as `host-user` after the rename (2026-12-03)
- [ ] **Check later: large packets between Wi-Fi devices on eduroam.** On 2026-12-03 the site hung on Hung's laptop: requests arrived, but replies over ~1,200 bytes were dropped between two eduroam Wi-Fi devices. Fixed on host-pi only with `TS_DEBUG_MTU=1100` in `/etc/default/tailscaled` (backup `tailscaled.bak-mtu`); the laptop then worked. To check: (1) the same probably affects VNC and anything large to the other Pis from a laptop on eduroam; apply the same line on hung-pi, isaac-pi, baran-pi and yoon-pi (owners agreed to all Pi work on 2026-12-03); (2) `TS_DEBUG_MTU` is an undocumented debug setting, so re-check after every Tailscale update; (3) see if a teammate on eduroam Wi-Fi hits it before their Pi is changed. Test: `tailscale ping --size 1250 <laptop>` from the Pi; a reply means the path is fine.
- [ ] Fill in [TEAM.md](TEAM.md): who does what
- [ ] Wire a push button to GPIO23 (pin 16) and GND (pin 14) on each FrED that should start from the site
- [ ] First real Stop/Start test, with someone at the machine and the 12 V supply unplugged: paste the real `pinctrl get 5,6,13,20` output into `fleet/tests`, and confirm the heater stays off between the app exiting and the pins going LOW

## Buy
- [ ] USB HDMI capture dongle (MS2109), one for all Pis
- [ ] Micro-HDMI to HDMI cable for the Pi 4
- [ ] Optional: small HDMI screen. Use HDMI for the picture, and don't connect any touch pins to the GPIO header.

## Pis
- [x] yoon-pi: `ssh yoon-pi` works, wired 10.0.0.4, I2C on, logins hung-user/isaac-user/baran-user/christian-user (2026-12-03)
- [x] isaac-pi: wired address 10.0.0.2 (set 2026-12-03) (baran-user and christian-user logins done 2026-12-03)
- [x] baran-pi: wired address 10.0.0.3 (set 2026-12-03)
- [ ] isaac-pi and host-pi: plug in the USB camera if they need one
- [ ] baran-pi: check the thermistor wires. CH0 read 1.13 V (about 11 °C) on 12-01..02, but 1.471 V (20.2 °C, same as isaac-pi) on 12-03 at 20:10. If nobody touched it, the connection may be loose.
- [ ] Tell teammates their login is now `<name>-user` (e.g. `ssh isaac-user@yoon-pi`)
- [x] host-pi: isaac-user, baran-user, christian-user created 2026-12-03
- [ ] host-pi: share it with the three teammates in the Tailscale admin console (Machines → host-pi → Share)
- [ ] Decide whether teammates keep sudo on hung-pi (Hung's eduroam password is readable with sudo)
- [x] Christian: login is `christian-user` (naming rule, 2026-12-03)
- [ ] Teammates: accept the remaining Tailscale invites
- [ ] Optional: phone hotspot as backup Wi-Fi

## Tell the course staff
- [ ] Suggest Pi 5 (4 GB) instead of Pi 4 for future FrED kits: about the same price, ~2× memory bandwidth. Note and caveats: [context/pi4_vs_pi5.md](context/pi4_vs_pi5.md)

## Cleanup
- [ ] Revoke the Tailscale join code once every Pi has joined
- [ ] Delete the Tailscale API token

## Run the FrEDs (someone at the machine)
- [ ] Stock wiring, bring-up checks and motor calibration: [WIRING.md](WIRING.md) sections 1 to 3
