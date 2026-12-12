#!/bin/bash
# pilog.sh: one line of everything relevant about a Pi every INTERVAL seconds, for any LLM test on the FrED Pis.
# Kept with fleet/queue/pilog.py, which streams it over ssh for every queued test (written by the Pi GPU thread, 5 Dec 2026).
# Read-only: it changes nothing on the Pi. Start it before a run, kill it after (pkill -f "[p]ilog.sh").
#   usage: pilog.sh [interval seconds, default 2] [samples, default 6000]  > pilog-<pi>.log
# Each line is "key=value" pairs so later tools can pick any column by name:
#   t        epoch seconds                       temp     SoC temperature, deg C
#   arm v3d core   measured clocks, MHz          volt     core voltage, V
#   thr      throttle flags (hex, 0x0 = none)    load     1-minute load
#   avail free cache   memory, MB                swap     swap used, MB
#   si so    MB swapped in / out since the last line (any value above 0 during a run means memory pressure)
#   maj      major page faults since the last line (pages read back from disk)
#   cpu0..3  busy share of each core since the last line, %
#   gpu      V3D busy share since the last line, % (from the kernel's gpu_stats; "-" if the kernel has none)
#   rx tx    MB received / sent on eth0 since the last line
INTERVAL=${1:-2}; N=${2:-6000}
mhz() { vcgencmd measure_clock "$1" 2>/dev/null | awk -F= '{printf "%d", $2/1e6}'; }
vm() { awk '$1=="pswpin"{a=$2} $1=="pswpout"{b=$2} $1=="pgmajfault"{c=$2} END{print a, b, c}' /proc/vmstat; }
cpus() { awk '/^cpu[0-9]/{print $2+$3+$4+$7+$8, $2+$3+$4+$5+$6+$7+$8}' /proc/stat | tr '\n' ' '; }
net() { cat /sys/class/net/eth0/statistics/rx_bytes /sys/class/net/eth0/statistics/tx_bytes 2>/dev/null | tr '\n' ' '; }
GS=$(ls /sys/bus/platform/drivers/v3d/*/gpu_stats 2>/dev/null | head -1)
gpuns() { [ -n "$GS" ] && awk 'NR>1{s+=$4} END{printf "%.0f", s}' "$GS" 2>/dev/null || echo 0; }   # summed queue runtimes, ns
PAGE_MB=$(( $(getconf PAGESIZE) / 1024 )); PAGE_MB=$(awk -v k=$PAGE_MB 'BEGIN{print k/1024}')
read pi po pm <<< "$(vm)"; pc=($(cpus)); pn=($(net)); pg=$(gpuns); pt=$(date +%s.%N)
for i in $(seq "$N"); do
  sleep "$INTERVAL"
  read si so mj <<< "$(vm)"; c=($(cpus)); n=($(net)); g=$(gpuns); now=$(date +%s.%N)
  line="t=$(date +%s) temp=$(vcgencmd measure_temp 2>/dev/null | tr -dc '0-9.') arm=$(mhz arm) v3d=$(mhz v3d) core=$(mhz core)"
  line="$line volt=$(vcgencmd measure_volts core 2>/dev/null | tr -dc '0-9.') thr=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2) load=$(cut -d' ' -f1 /proc/loadavg)"
  line="$line $(awk '/MemAvailable/{a=$2} /MemFree/{f=$2} /^Cached/{c=$2} /SwapTotal/{st=$2} /SwapFree/{sf=$2} END{printf "avail=%d free=%d cache=%d swap=%d", a/1024, f/1024, c/1024, (st-sf)/1024}' /proc/meminfo)"
  line="$line $(awk -v a=$si -v b=$pi -v c=$so -v d=$po -v e=$mj -v f=$pm -v p=$PAGE_MB 'BEGIN{printf "si=%.1f so=%.1f maj=%d", (a-b)*p, (c-d)*p, e-f}')"
  for k in 0 1 2 3; do
    line="$line cpu$k=$(awk -v b=${c[$((2*k))]} -v t=${c[$((2*k+1))]} -v pb=${pc[$((2*k))]} -v pt=${pc[$((2*k+1))]} 'BEGIN{printf "%d", ((t-pt) > 0 ? 100*(b-pb)/(t-pt) : 0)}')"
  done
  if [ -n "$GS" ]; then line="$line gpu=$(awk -v g=$g -v pg=$pg -v a=$now -v b=$pt 'BEGIN{printf "%d", ((a-b) > 0 ? (g-pg)/((a-b)*1e7) : 0)}')"; else line="$line gpu=-"; fi
  line="$line $(awk -v r=${n[0]:-0} -v pr=${pn[0]:-0} -v x=${n[1]:-0} -v px=${pn[1]:-0} 'BEGIN{printf "rx=%.2f tx=%.2f", (r-pr)/1048576, (x-px)/1048576}')"
  echo "$line"
  pi=$si; po=$so; pm=$mj; pc=("${c[@]}"); pn=("${n[@]}"); pg=$g; pt=$now
done
