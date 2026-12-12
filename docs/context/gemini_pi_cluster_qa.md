# Gemini Q&A: running an LLM on a Raspberry Pi 4 cluster

Source: Gemini AI Mode conversation, pasted by Hung into a Claude Code session on 2026-11-23.
Gemini's answers are below with only the UI chrome removed (source cards, "Try without personalization", and similar).
They are Gemini's claims and have not been verified. Several conflict with the Claude review in
[claude_design_conversation.md](claude_design_conversation.md). See "Known conflicts" at the end.

---

## Q1. Running an LLM on a cluster of four Raspberry Pi 4 Model B boards

You can run an LLM across a four-node Pi 4B cluster. It is useful for learning distributed inference, or for fitting a model that is larger than one Pi's RAM. Token generation will be slow, because everything runs on the CPU and goes over 1 Gbps Ethernet.

**How to run it on a four-Pi cluster**
- **distributed-llama (dllama):** splits each layer across the nodes (tensor parallelism). Node counts must be powers of two (1, 2, 4, 8…). A root node coordinates and slices the weights. Workers connect over IP and port. It uses q40 models with q80 buffers.
- **llama.cpp RPC backend:** build with `GGML_RPC=ON`. A master `llama-server` offloads layers and tensors over TCP to `rpc-server` worker processes. RPC mainly pools memory so a larger model fits. It does not speed up inference, and every node must run the same build.
- **Single-node baseline (Ollama or llama.cpp):** test small quantized models (1B–3B, Gemma or Qwen) on one Pi 4 before clustering.

**Practical constraints**
- Each Pi 4B has a quad-core 1.5 GHz ARM CPU, up to 8 GB RAM and gigabit Ethernet. Syncing across nodes adds latency to every token.
- Splitting a model across nodes mainly adds capacity, not speed.
- Use a 64-bit OS and wire all nodes to a gigabit switch. Keep the software versions identical on every node. Use mmap plus mlock to avoid swap stalls on the SD card.

## Q2. "Wired gigabit switch, 4 GB RAM"

That gives 16 GB of total RAM, of which about 12–13 GB is usable. That fits 7B–9B models at Q4, or 12B–14B models at Q3 or Q2.

| Feature | distributed-llama | llama.cpp RPC |
|---|---|---|
| Parallelism | Tensor parallel (all 4 CPUs at once) | Pipeline or layer offload (sequential over TCP) |
| Speed on 4 nodes | Faster | Slower; mainly pools RAM |
| Node count | Power of 2 | Any |
| Model support | Converted dllama models only (Q40/Q80) | Any GGUF |

- Leave about 0.8–1 GB free on each Pi to avoid the OOM killer.
- **Sweet spot:** 7B–9B models at 4-bit (about 4.5–5.5 GB), such as Qwen 7B/8B, Llama 3.1 8B or Gemma 9B.
- **Upper limit:** 12B–14B models at 3 or 4 bits (about 7–9 GB), such as Qwen 14B Q3_K_M or Mistral Nemo 12B Q4_K_M. Prompt processing will be slow.
- **Setup:** Raspberry Pi OS Lite 64-bit (saves about 500 MB per node), static IPs, and Wi-Fi off with `rfkill block wifi`. Build with `-DGGML_NATIVE=ON` and copy the binary to the other nodes with scp. Use active cooling and a 5 V/3 A supply per Pi.

## Q3. What about Swift 1.5 / Qwen 3.8?

It is too large. The smallest Swift 1.5 release is Qwen3.8-27B. The other is Qwen3.8-Flash-Next (125B main model plus a 51B n-gram table).
- 27B at 4-bit needs about 14.3–17 GB for the weights alone, which is more than the 12–13 GB usable.
- A 2-bit build at about 9–11 GB might load, but would run at about 0.1–0.4 tok/s with poorer reasoning.
- Flash-Next needs 58–120 GB.
- Alternatives: Gemma 4 E4B or 12B (Q4_K_M or Q3_K_M), Qwen 3.5 or Qwen 3 at 8B or 14B (Q3_K_M).

## Q4. Fastest and most useful model on this setup?

Gemini recommends distributed-llama with native Q40 models:

| Model | dllama size | Est. speed (4× Pi 4B) | Best for |
|---|---|---|---|
| Qwen 3.5 9B (Q40) | 8.0 GB | ~1.5–2.5 tok/s | Most useful overall |
| Qwen 3 8B (Q40) | 6.7 GB | ~2–3 tok/s | Best balance, more context headroom |
| DeepSeek R1 Distill Llama 8B (Q40) | 6.32 GB | ~2–3 tok/s | Step-by-step reasoning |
| Llama 3.2 3B (Q40) | 3.4 GB | ~4–6 tok/s | Fastest cluster option |

Models under 2B run as fast or faster on a single Pi (about 7–8 tok/s), because network latency outweighs the compute gained. Clustering pays off at the 8B–9B tier, which does not fit on one 4 GB board. (Gemini cites Jeff Geerling, "I regret building a $3000 Pi AI Cluster": llama.cpp RPC is very slow, and distributed-llama is slightly better.)

## Q5. Can they connect over Wi-Fi?

Yes. Neither tool cares about the medium, as long as the nodes can reach each other over TCP.
- **Latency (dllama):** the nodes sync several times per layer. Wi-Fi adds jitter, half-duplex airtime contention and 3–15+ ms round trips, against under 0.5 ms wired.
- **Throughput (RPC):** Pi 4 Wi-Fi gets about 40–90 Mbps in practice, against about 940 Mbps wired. Loading the model takes minutes instead of 15–20 s.
- **If you must use Wi-Fi:** force 5 GHz and turn off power saving with `sudo iw wlan0 set power_save off`.
- **Hybrid:** use Ethernet through the switch for cluster traffic, and Wi-Fi for internet and SSH.

## Q6. Is Wi-Fi only slower at startup, and fine once running?

No. Wi-Fi slows every token. A 7B–9B model has about 28–36 layers, and dllama syncs twice per layer, so there are 60–70+ round trips per token. At 5–20 ms per sync, speed can drop from about 2–3 tok/s to under 0.5–1 tok/s. Long prompts also stall, because large activation tensors cross the network during prefill. Wi-Fi is fine for testing or batch jobs. Use wired for interactive chat.

## Q7. What would you need to connect 8 Pis? Two gigabit switches?

- **Recommended:** one 8-port unmanaged gigabit switch. If all 8 ports are taken, use Wi-Fi for internet, or buy a 16-port switch.
- **Alternative:** daisy-chain two 5-port switches. Each gives one port to the link, leaving 4 + 4 = 8. This adds under 0.01 ms of latency, and dllama all-reduce packets are small (a few KB), so the shared link won't be a bottleneck.
- **Extras:** 8 patch cables (plus 1 jumper), 8 × 5 V/3 A supplies or a 120–150 W USB-C PD hub or a PoE+ switch with HATs, and a stacked case with fans.
- 8 × 4 GB = 32 GB of cluster RAM, which opens up 14B–32B models.

---

## Known conflicts with the Claude review (claude_design_conversation.md)

| Gemini claim | Claude's finding |
|---|---|
| Q4_K, Q3_K_M and similar quantizations, and "any GGUF" | distributed-llama accepts only Q40 or F32 weights. K-quants apply only to llama.cpp. |
| Qwen 14B at about 7–9 GB | The distributed-llama README lists the 14B at 10.9 GB. |
| "Qwen 3.5 9B (Q40) 8.0 GB" and other model names | Not checked against the current dllama model list. Confirm before relying on them. |
| Small all-reduce packets, "a few KB" | Plausible for a single token. Prefill moves much more data. Benchmark it. |
| 2–3 tok/s for 8B on 4× Pi 4 | Claude's estimate is similar (about 2–3), derived from about 6–8 tok/s on Pi 5 runs. No measurement of this exact setup has been published. Benchmark it. |
| An 8-Pi cluster | An 8-Pi cluster is a valid dllama size. The project currently plans 4 Pis, one per group member's FrED. |
