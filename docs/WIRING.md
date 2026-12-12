# FrED wiring and bring-up

How to take a mechanically assembled FrED to a running stock machine, and then where the Copilot add-ons connect. Repeat it for each of the four FrEDs.

Sources: the FrED manual, chapters 7–8 (FrED_2025_User_Manual_rev20261011.pdf from the course site, pp. 21–29; not in this public copy), and the pin constants in [mit-fredfactory/fred-device](https://github.com/mit-fredfactory/fred-device) (`extruder.py`, `spooler.py`, `fan.py`), read on 2026-11-30.

## 0. Rules while wiring

- **Unplug the power supply before you connect or disconnect anything on the PCB.** The stepper driver can be destroyed if the stepper cable is moved while it has power.
- **The thermistor must be seated in the heater block before the heater is ever turned on.** The stock code has no over-temperature cutoff. In open-loop heater mode it applies whatever PWM is set, whatever the temperature.
- Put the sleeve on (step 1.7) only after section 3 passes, so a bad connection is still easy to reach.

## 1. Stock wiring (manual ch. 7)

All connections go from the extruder, fans, spool motor and camera down to the PCB and Pi in the drawer.

| # | From | To (PCB label) | Polarity | Check |
|---|---|---|---|---|
| 1.1 | Two red braided wires from the extruder (heater) | **heater** screw terminals | Either way | Twist split strands. Tug test after tightening. |
| 1.2 | Fan wires | **fan** | Red → **V~**, black → **G** | Backwards, the fans don't spin. |
| 1.3 | White wires from the extruder (thermistor) | **thermistor** | Either way | |
| 1.4 | Stepper motor cable from the extruder | **stepper** | Keyed plug | Fully seated. Power off. |
| 1.5 | DC motor (spool) wires | **DC motor** | Red → **V~** | Includes the encoder lines, which go to the plug next to it if there is a second one. |
| 1.6a | 12 V supply | **POWER SUPPLY** (GND, 12V) | Check polarity | Connect last. Find out whether the PCB also powers the Pi through its header. |
| 1.6 | USB camera | Any USB port on the Pi | | Plug it in **before** boot. The code opens camera index 0 (`/dev/video0`). |
| 1.7 | Slide the drawer in, text facing forward. Then gather the cables in the sleeve. | | | Don't pull any wire out. |

## 2. Raspberry Pi setup (manual ch. 8)

You can do this before section 1, on a bench.

1. **Flash the SD card** with Raspberry Pi Imager: device **Raspberry Pi 4**, OS **Raspberry Pi OS (64-bit)** with desktop.
   - Use the desktop version because the FrED app is a PyQt GUI. Lite has no screen.
   - Use 64-bit because distributed-llama (tier 3) needs it.
   - The current default (Trixie, Python 3.13) works. It was tested on fred1 on 2026-12-01: RPi.GPIO 0.7.1 builds, and every pinned library imports. An earlier version of this guide said to use Legacy (Bookworm); that was wrong.
   - Use the same image on all four Pis.
   - **Hostname: `fred1` … `fred4`, not `pi`** as the manual says. With four machines all named `pi`, `pi.local` collides on the network.
   - Username `pi`, with the same password on all four. Time zone America/New_York, keyboard `us`, Wi-Fi country US.
   - Wi-Fi: Imager can't set up an enterprise network such as MIT SECURE, which needs a login. Use a phone hotspot or another WPA2 password network, or plug in Ethernet.
   - **Enable SSH** with password authentication.
2. **First boot** with a monitor (micro-HDMI) or the touchscreen, plus a keyboard and mouse.
3. **Enable interfaces:** `sudo raspi-config` → Interface Options → enable **SPI** (stock FrED needs it), and **I2C** too (the add-on sensors need it). Reboot.
4. **Install the FrED software:**
   ```bash
   mkdir -p ~/Desktop/fred && cd ~/Desktop/fred
   git clone https://github.com/mit-fredfactory/fred-device.git
   python3 -m venv --system-site-packages fred-venv
   source fred-venv/bin/activate
   cd fred-device && sh setup_install.sh
   ```
   **Before running it**, install PyQt5 and spidev from the system with `sudo apt install -y python3-pyqt5 python3-spidev`. Otherwise pip may try to compile PyQt5, which can take hours on a Pi. The venv sees the system packages through `--system-site-packages`, and Trixie's PyQt5 is the pinned 5.15.11.
   The script prints `[: unexpected operator` warnings because it uses bash syntax but runs under `sh`. They're harmless: it just reinstalls packages it already has.
5. **Run it:** `sh start_fred.sh` (with the venv active, from `~/Desktop/fred/fred-device`).

## 3. Bring-up checks (power on, one subsystem at a time)

Do these in order. Stop at the first failure.

| Check | How | Pass |
|---|---|---|
| Pi sees SPI | `ls /dev/spidev*` | `/dev/spidev0.0` and `/dev/spidev0.1` |
| Pi sees the camera | `ls /dev/video*` | `/dev/video0` exists |
| App starts | `sh start_fred.sh` | GUI opens with no "Error while starting the device" box |
| Fans | Start at 50% on launch | Both spin and blow toward the fiber path |
| Thermistor (heater still off) | Temperature plot | Reads near room temperature (about 20–25 °C) and is steady. A value far off or jumping means a loose thermistor wire. |
| Camera | Camera view in the GUI | Live image of the fiber path; adjust the background card |
| Spool motor | Open-loop DC motor control, low PWM | Spool turns the right way; encoder speed reading is nonzero |
| Stepper | Set a low extrusion speed | Motor turns smoothly and doesn't just buzz |
| Heater (last) | Closed loop, low setpoint (65 °C), set Kp first | Temperature rises and settles. **Stay at the machine.** If the reading doesn't rise within about 30 s, turn it off: the thermistor isn't in the block or the heater isn't connected. |
| Motor calibration | "Calibrate motor" in the GUI | Writes `motor_slope` / `motor_intercept` to `calibration.yaml` |

When every row passes, the stock FrED works, which is the tier 0 baseline.

## 4. Pins: what the stock FrED uses (BCM numbers)

From the `fred-device` source. Treat these as taken.

| BCM GPIO | Header pin | Use |
|---|---|---|
| 1 | 28 | Spool encoder chip select (manual CS) |
| 5 | 29 | Spool DC motor PWM |
| 6 | 31 | Heater PWM (1 Hz) |
| 8, 9, 10, 11 | 24, 21, 19, 23 | SPI0: MCP3008 ADC (thermistor on CH0) and spool encoder |
| 13 | 33 | Fan PWM |
| 16, 20 | 36, 38 | Stepper DIR, STEP |
| 17, 27, 22 | 11, 13, 15 | Stepper microstep M0, M1, M2 |

## 5. Copilot add-ons: proposed connections (after section 3 passes)

The FrED PCB has a 16-pin header that copies the Pi's pins 1–16: 3.3V, 5V, GPIO2/3/4/14/15/17/18/22/23/27 and GND. That comes from the photo on manual p. 22, not from a schematic. Every add-on below uses a pin on that header. Still to check: whether MCP3008 channels CH1–CH7 are routed to any connector.

| Part (BOM line) | Bus / pin | Connect to | Notes |
|---|---|---|---|
| LIS3DH accelerometer (9) | I2C1, address 0x18 | VIN → 3.3 V (pin 1), GND → pin 6, SDA → GPIO2 (pin 3), SCL → GPIO3 (pin 5) | Mount it rigidly on the tower or the extruder, not on a cable. |
| INA219 current sensor (10) | I2C1, address 0x40 (same bus) | Same 4 wires as the LIS3DH. **In series** in the spool motor's red V~ wire: PCB V~ → **Vin+**, **Vin−** → motor red. | One INA219 reads one load. Use the spool motor (it shows tension and jams). Max 26 V. |
| NeoPixel Stick (6) | GPIO18 (pin 12), PWM0 | DIN ← GPIO18, 5VDC ← 5 V (pin 2), GND ← pin 14 | The 3.3 V data line usually works at 5 V power. If it flickers, add a 74AHCT125 level shifter. The `rpi_ws281x` library needs `sudo`. |
| Push-to-talk button (7) | GPIO23 (pin 16) | Button between the pin and GND (pin 14) | Internal pull-up, active low. |
| Stop button (7) | GPIO4 (pin 7) | Button between the pin and GND (pin 9) | Internal pull-up, active low. Stop acts at once. |
| Second heater thermistor + ambient thermistor | MCP3008 CH1, CH2 (if routed) | Same divider as the stock thermistor: 100 kΩ fixed resistor to 3.3 V, NTC to GND | If CH1–CH7 aren't reachable on the PCB, you need a separate ADC. An ADS1115 on the same I2C bus (0x48) works but **isn't in the BOM**. |
| USB speaker (8), USB mic | USB | Any free Pi USB port | Voice is optional and comes last. |

Check the I2C bus with `sudo apt install i2c-tools && i2cdetect -y 1`. You should see `18` and `40`.

fred-core reads the INA219 and the dashboard shows it as spool current (FrED tab and host-pi screen). The mA figure
assumes the breakout's 0.1 Ω resistor. To confirm the wiring, run the spool: the current should rise, and rise
further when the spool is dragged.

## 6. Fleet network (for tier 3; needed only after section 3 passes on all four)

TL-SG105 switch, one Cat6 cable to each Pi's Ethernet port. Keep Wi-Fi for internet and SSH. Give the wired ports static addresses, for example 10.0.0.1–10.0.0.4:

```bash
sudo nmcli con mod "Wired connection 1" ipv4.method manual ipv4.addresses 10.0.0.N/24
sudo nmcli con up "Wired connection 1"
```

Test it with `ping 10.0.0.2` from fred1.
