#!/usr/bin/env bash
# Jarvis test for the "word table on disk" change to distributed-llama.
# Builds the original and patched code, runs Qwen3 0.6B split over 4 nodes
# (1 root + 3 workers on localhost), and compares answers and root memory.
set -euo pipefail
DL="$(cd "$(dirname "$0")" && pwd)"
MODELS="$HOME/.cache/fred-llm"
OUT="$DL/results"
mkdir -p "$MODELS" "$OUT"

if [ "${FORCE_RUN:-0}" != 1 ]; then
  AVAIL_MIB=$(awk '/MemAvailable:/{print int($2/1024)}' /proc/meminfo)
  if systemctl --user is-active --quiet fred-olmicro-bench.service fred-q9b-gpqa.service 2>/dev/null && [ "$AVAIL_MIB" -lt 10240 ]; then
    echo "ABORT: GPU sweep running and only ${AVAIL_MIB} MiB RAM available (set FORCE_RUN=1 to override)." >&2
    exit 1
  elif [ "$AVAIL_MIB" -lt 6144 ]; then
    echo "ABORT: only ${AVAIL_MIB} MiB RAM available (< 6144 MiB; set FORCE_RUN=1 to override)." >&2
    exit 1
  fi
fi

M="$MODELS/dllama_model_qwen3_0.6b_q40.m"
T="$MODELS/dllama_tokenizer_qwen3_0.6b.t"
BASE=https://huggingface.co/b4rtaz/Qwen3-0.6B-Q40-Distributed-Llama/resolve/main
if [ ! -s "$M" ]; then curl -sSfL -o "$M.part" "$BASE/dllama_model_qwen3_0.6b_q40.m?download=true"; mv "$M.part" "$M"; fi
[ -s "$T" ] || curl -sSfL -o "$T" "$BASE/dllama_tokenizer_qwen3_0.6b.t?download=true"
ls -l "$M" "$T"

for v in original patched; do
  (cd "$DL/$v" && make -s dllama >/dev/null 2>&1 || make dllama)
done

PROMPT="The extruder temperature on a fiber machine is controlled by"
run() {  # $1 = label, $2 = source dir, $3 = DLLAMA_EMBEDDING_ON_DISK value
  local label=$1 bin="$DL/$2/dllama" flag=$3 pids=()
  for p in 19991 19992 19993; do
    DLLAMA_EMBEDDING_ON_DISK=$flag "$bin" worker --port $p --nthreads 1 >"$OUT/$label.worker$p.log" 2>&1 &
    pids+=($!)
  done
  sleep 1  # workers only need to be listening; root retries are not built in
  DLLAMA_EMBEDDING_ON_DISK=$flag "$bin" inference --model "$M" --tokenizer "$T" \
    --buffer-float-type q80 --prompt "$PROMPT" --steps 64 --temperature 0 --seed 1 \
    --max-seq-len 512 --nthreads 1 \
    --workers 127.0.0.1:19991 127.0.0.1:19992 127.0.0.1:19993 >"$OUT/$label.root.log" 2>&1 &
  local root=$! maxanon=0 file=0 hwm=0
  while kill -0 $root 2>/dev/null; do
    if s=$(cat /proc/$root/status 2>/dev/null); then
      a=$(awk '/RssAnon/{print $2}' <<<"$s"); f=$(awk '/RssFile/{print $2}' <<<"$s"); h=$(awk '/VmHWM/{print $2}' <<<"$s")
      [ -n "$a" ] && [ "$a" -gt "$maxanon" ] && maxanon=$a
      [ -n "$f" ] && file=$f; [ -n "$h" ] && hwm=$h
    fi
    sleep 0.05
  done
  wait $root || echo "$label: root exited with an error"
  kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true
  grep '^🔶' "$OUT/$label.root.log" | sed 's/.*| //' | tr -d '\n' >"$OUT/$label.text"
  printf '%-22s root private RAM peak %6d MB | file pages at end %5d MB | %s\n' \
    "$label" $((maxanon/1024)) $((file/1024)) "$(grep -A2 '^Prediction' "$OUT/$label.root.log" | tail -1 | xargs)"
}

{
  run original           original 0
  run patched-flag-off   patched  0
  run patched-flag-on    patched  1
  echo
  for l in patched-flag-off patched-flag-on; do
    if cmp -s "$OUT/original.text" "$OUT/$l.text"; then echo "$l: answer identical to original"; else echo "$l: ANSWER DIFFERS"; fi
  done
  echo "Answer: $(cat "$OUT/original.text")"
} | tee "$OUT/summary.txt"
