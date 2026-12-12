# Pi 4 vs Pi 5 for FrED (note for the course staff)

Written 2026-12-04. Not a decision for this project: we finish on our Pi 4s. It is a suggestion for future FrED kits.

## Suggestion

**Buy the Pi 5 (4 GB) instead of the Pi 4 (4 GB) for future FrED kits.** At the 4 GB size the two cost almost the
same (~$98–100 vs ~$110–118, Dec 2026), and the Pi 5 has about twice the memory bandwidth, which is the limit we hit
running a language model on the FrED Pis. It also has a faster CPU and a fan header.

Things to check before switching (not tested by us):
- The stock FrED app uses `RPi.GPIO`, which does not support the Pi 5. The `rpi-lgpio` package is meant as a drop-in
  replacement; the app, SPI ADC and camera need a bring-up test on a Pi 5.
- The Pi 5 runs hotter (~10–12 W under load vs ~6–7 W) and needs the Active Cooler, plus a 27 W USB-C supply.

## Our bottlenecks against the Pi 5

Pi 4 numbers are measured on our four FrED Pis (Qwen3.5 9B, distributed-llama, 3–4 Dec 2026). Pi 5 numbers are
quoted from the sources below or estimated, and labelled.

| Our bottleneck (measured on our Pi 4s) | Pi 4 | Pi 5 | Helps? |
|---|---|---|---|
| **Memory speed**: each token reads ~1.12 GB of weights per Pi; we get ~2.75–3.0 GB/s, flat after 3 threads | LPDDR4, 32-bit bus; our STREAM test 4.0–5.6 GB/s | LPDDR4X; ~2× bandwidth (Raspberry Pi); one STREAM table ~10–11 GB/s (quoted) | **Yes, ~2×.** The main one |
| **No dot-product instruction**: slow prompt reading, needs a workaround kernel | Cortex-A72, 1.8 GHz, no dot-product | Cortex-A76, 2.4 GHz, has dot-product; bigger caches | **Yes** |
| **RAM 4 GB per Pi**: forced a 4-Pi split and a patch to keep the word table on disk | 4 GB | 2/4/8/16 GB | **Yes**, at 8–16 GB |
| **Heat**: 84–85 °C, throttled 17–76% of writing time, costs ~8–9% of compute | ~6–7 W under load, no fans | ~10–12 W under load, fan header | **No, worse without a fan** |
| **Network**: ~22–29 ms sync per token | Gigabit | Gigabit | **No change** |
| **Disk**: word table read from the SD card | SD / USB | Also PCIe for NVMe | **Yes**, with NVMe |
| **GPU** | VideoCore VI, shares memory | VideoCore VII, Vulkan 1.3, shares memory | Same idea |

## Speed estimates (not measured)

Assuming a Pi 5 reaches the same share of its STREAM peak as our Pi 4s do:
- Qwen3.5 9B on 4 Pis: ~4–5.5 tokens/s (Pi 4, measured: 2.2–2.3).
- Swift 27B at 3.5 bits on 4× 8 GB Pi 5: ~1.5–2 tokens/s (Pi 4: about 1, estimated).
- 9B on one 16 GB Pi 5, no network: ~1.2–1.5 tokens/s.

## Prices (US$, list prices reported early Dec 2026)

Prices rose three times in 2026 because of memory costs. Check the official page before buying.

| Board | Price |
|---|---|
| Pi 4, 4 GB | ~$98–100 |
| Pi 5, 4 GB | ~$110–118 |
| Pi 5, 8 GB | ~$175–183 |
| Pi 5, 16 GB | $385 (since 2 Nov 2026; launched at $120) |

## Sources

- https://www.raspberrypi.com/news/benchmarking-raspberry-pi-5/
- https://zbotic.in/raspberry-pi-5-benchmarks-real-performance-numbers-vs-pi-4/
- https://forum.digikey.com/t/raspberry-pi-5-vs-other-models-memory-tests/53453
- https://specpicks.com/reviews/raspberry-pi-4-8gb-vs-pi-5-local-llm-tokens-per-second-2026
- https://www.pcworld.com/article/3275871/ouch-the-raspberry-pi-5-just-hit-an-eye-watering-385.html
- https://chipradar.io/blog/rpi-5-price-history-2026
- https://travis.media/blog/buying-your-first-raspberry-pi-5/
- https://www.omgubuntu.co.uk/2026/04/raspberry-pi-4-3gb-announced
- https://www.tomshardware.com/raspberry-pi/component-shortages-drive-raspberry-pi-prices-up-by-up-to-23-percent-escalating-lpddr4-lpddr5-costs-trigger-the-third-price-hike-of-the-year
