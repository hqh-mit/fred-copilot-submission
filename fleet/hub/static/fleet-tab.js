// Fleet tab: one panel per Pi, FrED machines first and host-pi (the hub) last.
import { h, svg, ago, day, getJSON, toast, machineState, coreLive, coreDoing, CPU_HOT_C, reading, throttleWords } from "./util.js";
import { ledStrip } from "./led-strip.js";
import { helpBtn } from "./help-tip.js";

const HIST_MIN = 60;
const HIST_EVERY_MS = 60000;
const hist = {};      // pi -> { at, rows, loading }
const photos = {};    // pi -> { ts, el }: one <img> per photo, so a redraw never refetches it
const pending = {};   // pi -> true while "Take photo" waits
const ages = {};      // pi -> the "N s ago" element, updated on every poll
let last = null;      // { root, ctx } of the last draw, for redraws after a history fetch
let moreOpen = false; // "Details" opens on every card at once, so the rows stay level
try { moreOpen = sessionStorage.getItem("fred-fleet-more") === "1"; } catch {}

// ------------------------------------------------------------------ small pieces
export function uptime(s) {
  if (s == null) return "unknown";
  const d = Math.floor(s / 86400), hr = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d} d ${hr} h`;
  if (hr) return `${hr} h ${m} min`;
  return `${m} min`;
}

export function kv(pairs) {
  const dl = h("dl", { class: "kv" });
  for (const [k, v, hint] of pairs) {
    if (v == null) continue;
    dl.append(h("dt", { title: hint || null }, k), h("dd", null, v));
  }
  return dl;
}

export function lampHead(name, p, extra) {
  const ms = machineState(p);
  return [h("span", { class: "lamp", title: ms.word || "Online, idle" }), h("span", { class: "pname" }, name),
    p.machine ? null : h("span", { class: "role-hub" }, "hub"),
    extra];
}

function bar(label, v, unit, thr, tone, hint) {      // tone: "", " warn-a" or " warn-r"
  const known = v != null;
  return h("div", { class: "bar" + (known ? tone : ""), title: hint },
    h("span", null, label),
    h("div", { class: "trk" },
      h("div", { class: "fill", pctw: `${known ? Math.max(0, Math.min(100, v)) : 0}%` }),
      h("div", { class: "thr", pctl: `${thr}%` })),
    h("b", null, known ? `${Math.round(v)}${unit}` : "n/a"));
}

function throttleDd(th) {
  if (!th || th.raw == null) return h("span", { class: "m" }, "unknown");
  const w = throttleWords(th);
  if (!w.length) return "OK";
  return w.map(([text, tone], i) => [i ? ", " : "", h("span", { class: tone }, text)]);
}

function lastStop(ls) {
  if (!ls) return h("span", { class: "m" }, "none since the agent started");
  return [`${day(ls.ts)} by ${ls.user} · `,
    ls.ok ? h("span", { class: "m" }, "confirmed off") : h("span", { class: "r" }, "not confirmed: use the 12 V switch")];
}

// ------------------------------------------------------------------ thermistor trace (last 60 min)
function loadHistory(pi) {
  const rec = hist[pi] || (hist[pi] = { at: 0, rows: [], loading: false });
  if (rec.loading || Date.now() - rec.at < HIST_EVERY_MS) return;
  rec.loading = true;
  getJSON(`/api/history?pi=${encodeURIComponent(pi)}&minutes=${HIST_MIN}`)
    .then((rows) => { rec.rows = rows; })
    .catch(() => {})
    .finally(() => { rec.at = Date.now(); rec.loading = false; if (last) render(last.root, last.ctx); });
}

function trace(pi) {
  const rows = ((hist[pi] && hist[pi].rows) || []).filter((r) => r[1] != null);
  if (rows.length < 2 || rows[rows.length - 1][0] - rows[0][0] < 180) return null;   // under 3 min says nothing
  const W = 300, H = 36, t1 = Date.now() / 1000, t0 = t1 - HIST_MIN * 60;
  let lo = Math.min(...rows.map((r) => r[1])), hi = Math.max(...rows.map((r) => r[1]));
  const lo0 = lo, hi0 = hi;
  if (hi - lo < 2) { const mid = (hi + lo) / 2; lo = mid - 1; hi = mid + 1; }
  const all = (hist[pi].rows || []);
  let d = "", prevGap = true;
  for (const r of all) {
    if (r[1] == null) { prevGap = true; continue; }
    const x = Math.max(0, ((r[0] - t0) / (t1 - t0)) * W);
    const y = H - 3 - ((r[1] - lo) / (hi - lo)) * (H - 6);
    d += `${prevGap ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)} `;
    prevGap = false;
  }
  return svg("svg", { class: "trace", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
    "aria-label": `Thermistor, last ${HIST_MIN} min: ${lo0.toFixed(1)} to ${hi0.toFixed(1)} °C` },
    svg("title", null, `Thermistor, last ${HIST_MIN} min: ${lo0.toFixed(1)} to ${hi0.toFixed(1)} °C. ` +
      "From the hub's history (one point every 10 s). Gaps are times the app was running or the Pi was silent."),
    svg("path", { class: "ln", d }));
}

// ------------------------------------------------------------------ camera
function photoBlock(pi, p, ctx) {
  if (coreLive(p)) return [];      // the agent refuses a photo while fred-core runs; the FrED tab has the camera
  const t = p.telemetry || {};
  const out = [];
  if (t.camera === false) out.push(h("div", { class: "photo-none" }, "No camera found on this Pi."));
  else if (p.snapshot_ts) {
    let ph = photos[pi];
    if (!ph || ph.ts !== p.snapshot_ts) {
      ph = photos[pi] = { ts: p.snapshot_ts, el: h("img", { class: "photo", alt: `Latest photo from ${pi}`,
        src: `/api/snapshot?pi=${encodeURIComponent(pi)}&t=${p.snapshot_ts}` }) };
    }
    out.push(ph.el, h("div", { class: "note" }, `Photo taken ${day(p.snapshot_ts)}, kept in the hub's memory only.`));
  } else if (t.app_running) out.push(h("div", { class: "photo-none" }, "The stock app is using the camera. Photos work when it is stopped."));
  else if (t.camera == null) out.push(h("div", { class: "photo-none" }, "Camera not known yet."));
  else out.push(h("div", { class: "photo-none" }, "No photo yet. Press Take photo."));

  if (t.camera && ctx.can("snapshot")) {
    const why = p.status !== "online" ? `${pi} is not reporting.` : t.app_running ? "The stock app is using the camera." : null;
    const btn = h("button", { class: "hb sm", type: "button", disabled: !!why || !!pending[pi],
      title: why || "Take one photo with this Pi's camera. It shows here; nothing is saved on disk.",
      on: { click: () => takePhoto(pi, ctx) } }, pending[pi] ? [h("span", { class: "spin" }), "Taking photo…"] : "Take photo");
    out.push(h("div", { class: "acts" }, btn));
  }
  return out;
}

async function takePhoto(pi, ctx) {
  pending[pi] = true;
  if (last) render(last.root, last.ctx);
  const r = await ctx.act(pi, "snapshot");
  pending[pi] = false;
  if (!r.ok) toast(`Photo on ${pi}: ${r.error || "failed"}`);
  ctx.refresh();
}

// ------------------------------------------------------------------ one panel
function detailsBlock(pairs) {
  const el = h("details", { class: "fl-more", open: moreOpen || null }, h("summary", null, "Details"), kv(pairs));
  el.addEventListener("toggle", () => {
    if (el.open === moreOpen) return;
    moreOpen = el.open;
    try { sessionStorage.setItem("fred-fleet-more", moreOpen ? "1" : "0"); } catch {}
    for (const d of document.querySelectorAll("details.fl-more")) d.open = moreOpen;
  });
  return el;
}

function readingBlock(p) {
  const r = reading(p);
  if (r.text == null) return [h("div", { class: "reading none" }, h("span", { class: "v" }, r.note))];
  const t = p.telemetry || {};
  return [
    h("div", { class: "reading" + (r.odd ? " odd" : ""),
      title: "Thermistor on ADC channel 0, read by fred-core when it runs, otherwise by the fleet agent. " +
        "Converted with the stock app's formula. With the heater off it should sit near room temperature." },
      h("div", { class: "rleft" },
        h("div", { class: "rtop" }, h("span", { class: "v" }, r.text), h("span", { class: "u" }, "°C")),
        h("span", { class: "rlab" },
          t.adc && t.adc.ts ? `Thermistor · ${ago(Date.now() / 1000 - t.adc.ts)}` : "Thermistor")),
      h("span", { class: "src rside" },
        h("span", { title: "This Pi's CPU temperature" }, `CPU ${t.cpu_c != null ? Math.round(t.cpu_c) : "?"} °C`),
        h("span", { title: "Share of this Pi's memory in use" },
          `Memory ${t.mem_used_pct != null ? Math.round(t.mem_used_pct) : "?"} %`))),
    r.odd ? h("div", { class: "note a" }, r.note) : null,
  ];
}

function panel(name, p, ctx, first) {
  const t = p.telemetry || {};
  const ms = machineState(p);
  const stale = p.status === "stale";
  const dim = stale || p.status === "offline" || p.status === "unknown";
  const age = h("span", { class: "ctr", title: "Time since this Pi's last telemetry message (one every 2 s)" });
  ages[name] = age;
  const head = h("div", { class: "ph" }, lampHead(name, p),
    !p.machine ? helpBtn("host_pi") : null,
    stale ? h("span", { class: "stalechip", title: "No telemetry for over 10 s" }, "Stale")
      : ms.word ? h("span", { class: `word ${ms.tone}` }, ms.word) : null,
    h("span", { class: "rule" }), age);
  const net = t.net || {};
  const slowed = Boolean(t.throttled && (t.throttled.softtemp_now || t.throttled.throttled_now));
  const memAmber = p.machine ? 98 : 90;
  const cp = (ctx.state.core && ctx.state.core.pis && ctx.state.core.pis[name]) || {};
  const ledMode = cp.led_mode || (cp.telemetry && cp.telemetry.led_mode) || "idle_ready";
  const body = h("div", { class: "body" },
    p.machine ? [
      h("div", { class: "fleet-led-row" },
        h("span", { class: "fleet-led-grp" }, ledStrip(ledMode, { compact: true }), first ? helpBtn("led_strip") : null),
        h("button", {
          class: "hb sm", type: "button",
          title: `Open ${name} full controls & setpoints`,
          on: { click: (e) => { e.stopPropagation(); location.hash = `fred/${name}`; } },
        }, "Open →"),
      ),
      h("div", null, readingBlock(p)),     // always present, so the rows line up across cards
      h("div", null, trace(name)),
    ] : null,
    h("div", { class: "bars" },
      bar("CPU", t.cpu_c, "°C", CPU_HOT_C, slowed ? " warn-r" : t.cpu_c >= CPU_HOT_C ? " warn-a" : "",
        `Processor temperature. Amber from ${CPU_HOT_C} °C, red while the Pi is slowing itself. 81–84 °C is usual on a `
        + "FrED while the AI model is working."),
      bar("Memory", t.mem_used_pct, "%", memAmber, t.mem_used_pct > memAmber ? " warn-a" : "",
        p.machine ? "Share of memory in use. Most of it holds the AI model. Amber past 98 %." : "Share of memory in use. Amber past 90 %."),
      bar("Disk", t.disk_used_pct, "%", 90, t.disk_used_pct > 90 ? " warn-a" : "", "Share of the SD card in use. Amber past 90 %.")),
    kv([
      ["Power", throttleDd(t.throttled), "From vcgencmd get_throttled: low voltage or heat, now or since boot"],
      p.machine ? ["Last stop", lastStop(t.last_stop), "The last Stop this Pi's agent ran"] : null,
      net.eth0 && !net.eth0_up ? ["Wired", h("span", { class: "a" }, "Link down"), "The lab switch link"] : null,
    ].filter(Boolean)),
    detailsBlock([
      ["Wired", net.eth0 || h("span", { class: "m" }, "none"), "Address on the lab switch (10.0.0.x)"],
      ["Wi-Fi", net.wifi || h("span", { class: "m" }, "not joined"), "Network name"],
      ["Tailscale", net.tailscale || h("span", { class: "m" }, "unknown"), "Address on the team tailnet: use it for VNC and SSH"],
      p.machine ? ["Camera", t.camera == null ? h("span", { class: "m" }, "unknown") : t.camera ? "yes" : "no"] : null,
      ["Uptime", p.telemetry ? uptime(t.uptime_s) : null],
      ["Agent", t.agent || null, "Fleet agent version on this Pi"],
    ].filter(Boolean)),
    p.machine ? h("div", null, photoBlock(name, p, ctx)) : null);
  return h("article", {
    class: `pnl ${ms.cls}${dim ? " stale" : ""}${p.machine ? " pnl-click" : ""}`,
    "aria-label": name,
    on: p.machine ? { click: (e) => { if (!e.target.closest("button,a,input,details")) location.hash = `fred/${name}`; } } : null,
  }, head, body);
}

function sigOf(name, p, ctx) {
  const t = p.telemetry || {};
  const slim = { ...t, ts: 0, load1: 0, uptime_s: Math.floor((t.uptime_s || 0) / 60),
    cpu_c: t.cpu_c == null ? null : Math.round(t.cpu_c),
    mem_used_pct: t.mem_used_pct == null ? null : Math.round(t.mem_used_pct),
    adc: t.adc && { v: t.adc.volts != null && t.adc.volts.toFixed(3), c: t.adc.temp_c != null && t.adc.temp_c.toFixed(1),
      a: Math.floor((Date.now() / 1000 - (t.adc.ts || 0)) / 10) } };
  const cp = (ctx.state.core && ctx.state.core.pis && ctx.state.core.pis[name]) || {};
  return JSON.stringify([p.status, coreLive(p), coreDoing(p), slim, p.snapshot_ts, hist[name] && hist[name].at, !!pending[name],
    ctx.can("snapshot"), cp.led_mode || (cp.telemetry && cp.telemetry.led_mode) || null]);
}

// ------------------------------------------------------------------ tab
export function render(root, ctx) {
  last = { root, ctx };
  let grid = root.querySelector(".grid");
  if (!grid) { grid = h("div", { class: "grid" }); root.replaceChildren(grid); }
  const s = ctx.state;
  const order = [...s.order].sort((a, b) => Number(!s.pis[a].machine) - Number(!s.pis[b].machine));
  for (const name of order) if (s.pis[name].machine) loadHistory(name);
  ctx.keyed(grid, order.map((name, i) => ({
    key: name, sig: sigOf(name, s.pis[name], ctx), build: () => panel(name, s.pis[name], ctx, i === 0) })));
  for (const name of order) {
    const a = s.pis[name].age_s;
    if (ages[name]) ages[name].textContent = a == null ? "never seen" : ago(a);
  }
}
