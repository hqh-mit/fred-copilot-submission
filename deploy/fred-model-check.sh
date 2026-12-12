#!/usr/bin/env bash
# Read-only check, run on a FrED Pi: which CPU cores each running dllama process, and fred-core, may use.
# Exits 1 if any dllama process may use core 0 (fred-core's core; see deploy/fred-model.slice), else 0.
# Changes nothing. Reads only /proc.
set -u

# True if the cpu list (like "0-3" or "1,3" or "1-3") includes core 0.
has_cpu0() {
  local part
  IFS=',' read -ra parts <<< "$1"
  for part in "${parts[@]}"; do
    [ "${part%%-*}" = "0" ] && return 0
  done
  return 1
}

show() {  # pid label
  local pid=$1 label=$2 cpus slice
  cpus=$(sed -n 's/^Cpus_allowed_list:[[:space:]]*//p' "/proc/$pid/status" 2>/dev/null) || return 1
  [ -n "$cpus" ] || return 1
  slice=$(sed -n 's/^0::\(.*\)$/\1/p' "/proc/$pid/cgroup" 2>/dev/null)
  printf '%-10s pid %-7s cpus %-8s %s\n' "$label" "$pid" "$cpus" "${slice:-?}"
  CPUS=$cpus
}

bad=0
found=0
for pid in $(pgrep '^dllama' 2>/dev/null); do
  CPUS=""
  show "$pid" dllama || continue
  found=$((found + 1))
  if has_cpu0 "$CPUS"; then
    echo "  ^ may use core 0: start it in fred-model.slice"
    bad=1
  fi
done
[ "$found" -eq 0 ] && echo "dllama     not running"

core=0
for pid in $(pgrep -f 'fleet\.core\.fred_core' 2>/dev/null); do
  CPUS=""
  show "$pid" fred-core && core=1
done
[ "$core" -eq 0 ] && echo "fred-core  not running"

exit "$bad"
