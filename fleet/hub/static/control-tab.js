// Control tab: one row per FrED machine (Stop, checks, logs, reboot, remote access) and recent actions.
// Nothing starts from here: starting is on host-pi's own screen.
import { h, ago, day, bytes, toast, machineState, coreLive, coreDoing, partsOn, reading, throttleWords } from "./util.js";
import { kv, lampHead } from "./fleet-tab.js";
import { helpBtn } from "./help-tip.js";

const PINS = { 6: "heater", 5: "spool", 13: "fan", 20: "stepper" };
const ui = {};        // pi -> what this page has open for that machine
let last = null;      // { root, ctx }
let auditSig = "";

function U(pi) {
  return ui[pi] || (ui[pi] = { open: null, checks: null, logs: null, remote: false, stopping: false, busy: null });
}
function redraw() { if (last) render(last.root, last.ctx); }
const say = (r, fallback) => (r && (r.error || r.note)) || fallback;

// ------------------------------------------------------------------ actions
async function stop(pi, ctx) {
  const u = U(pi);
  u.stopping = true; redraw();
  const r = await ctx.act(pi, "stop");
  u.stopping = false;
  if (r.ok) toast(`${pi} stopped${r.killed && r.killed.length ? ": stock app ended" : ""}. Heater, fan, spool and stepper pins held low.`, true);
  else { const e = say(r, "Stop failed."); toast(`${pi}: ${e}${/12 V/.test(e) ? "" : " Use the 12 V switch."}`); }
  ctx.refresh();
}

async function simple(pi, ctx, action, done) {
  const u = U(pi);
  u.busy = action; redraw();
  const r = await ctx.act(pi, action);
  u.busy = null;
  done(r, u);
  redraw();
  ctx.refresh();
}

const runChecks = (pi, ctx) => simple(pi, ctx, "checks", (r, u) => { u.checks = { ...r, at: Date.now() / 1000 }; });
const listLogs = (pi, ctx) => simple(pi, ctx, "list_logs", (r, u) => { u.logs = r; });
const reboot = (pi, ctx) => simple(pi, ctx, "reboot", (r, u) => {
  u.open = null;
  toast(r.ok ? `${pi}: ${say(r, "Rebooting now.")} Back in about a minute.` : `Reboot ${pi}: ${say(r, "failed.")}`, !!r.ok);
});

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast(`Copied: ${text}`, true); }
  catch { toast("This browser would not copy. Select the text and copy it by hand."); }
}

// ------------------------------------------------------------------ row pieces
function btn(label, cls, onClick, why, hint) {
  return h("button", { class: "hb" + (cls ? " " + cls : ""), type: "button", disabled: !!why, title: why || hint || null,
    on: { click: onClick } }, label);
}
const spinning = (label) => [h("span", { class: "spin" }), label];

function mid(p) {
  const t = p.telemetry || {};
  const word = machineState(p).word;
  if (word === "Tripped") return [h("b", null, "Tripped"), " · fred-core cut the outputs: see the FrED tab"];
  if (word === "Running") {
    const on = coreLive(p) ? partsOn(p) : [];
    return [h("b", null, "Running"), on.length ? ` · on: ${on.join(", ")}`
      : t.app_running ? " · stock app on: the fan and spool may be moving" : ""];
  }
  if (word === "Armed") return [h("b", null, "Armed")];
  if (p.status === "offline") return [h("b", null, "Offline"), ` · last heard ${ago(p.age_s)}`];
  if (p.status === "unknown") return [h("b", null, "No data"), " · the agent has not reported since the hub started"];
  if (p.status === "stale") return [h("b", null, "Stale"), ` · last heard ${ago(p.age_s)}`];
  if (word) return [h("b", null, word), " · fred-core is not reporting, so its state is unknown"];
  const r = reading(p);
  return [h("b", null, "Idle"), r.text ? ` · ${r.text} °C` : "",
    t.last_stop ? ` · last stop ${day(t.last_stop.ts)} by ${t.last_stop.user}` : ""];
}

function sshLogin(me, pi) {
  const raw = (me.user || "").trim();
  const first = raw && raw !== "unknown" ? raw.split(/[\s@.]/)[0].toLowerCase() : "";
  if (!first) return { cmd: `ssh <your-name>-user@${pi}`, hint: "The hub doesn't know who you are, so put your first name in." };
  if (`${first}-pi` === pi) return { cmd: `ssh ${pi}@${pi}`, hint: "Your own Pi: you log in as its owner." };
  return { cmd: `ssh ${first}-user@${pi}`, hint: "Your login on a teammate's Pi." };
}

function remoteBlock(pi, p, ctx) {
  const ts = ((p.telemetry || {}).net || {}).tailscale;
  const ssh = sshLogin(ctx.me, pi);
  return h("div", { class: "more remote" },
    h("div", { class: "cmd", title: ssh.hint }, h("span", { class: "lbl" }, "SSH"), h("code", null, ssh.cmd),
      btn("Copy", "sm", () => copy(ssh.cmd))),
    ts ? h("div", { class: "cmd", title: "Open in a VNC viewer while Tailscale is on. This is the Pi's own screen." },
      h("span", { class: "lbl" }, "VNC"), h("code", null, `${ts}:5900`), btn("Copy", "sm", () => copy(`${ts}:5900`)))
      : h("div", { class: "note" }, "VNC: the Tailscale address is not known yet."));
}

function confirmReboot(pi, p, ctx) {
  const running = (p.telemetry || {}).app_running;
  return h("div", { class: "more confirm", role: "group", "aria-label": `Confirm reboot of ${pi}` },
    h("span", { class: "q" }, running ? `Reboot is refused while the stock app runs on ${pi}. Stop it first.`
      : `Reboot ${pi}? It goes offline for about a minute.`),
    running ? null : btn(U(pi).busy === "reboot" ? spinning("Rebooting…") : "Reboot now", "warnbtn", () => reboot(pi, ctx),
      U(pi).busy === "reboot" ? "Sending…" : null),
    btn("Cancel", "", () => { U(pi).open = null; redraw(); }));
}

function pinWords(pins) {
  if (!pins) return null;
  return Object.entries(pins).map(([pin, st], i) => [i ? ", " : "", `${PINS[pin] || "GPIO" + pin} `,
    h("span", { class: st.level === "lo" ? "m" : "a" }, st.level || "?")]);
}

function checksBlock(pi) {
  const c = U(pi).checks;
  const close = btn("Hide", "sm", () => { U(pi).checks = null; redraw(); });
  if (!c.ok) return h("div", { class: "more result" }, h("div", { class: "note r" }, `Checks on ${pi}: ${say(c, "failed.")}`), close);
  const r = c.result || {};
  const yes = (v) => (v ? "yes" : h("span", { class: "a" }, "no"));
  const adc = r.adc;
  const tw = throttleWords(r.throttled);
  return h("div", { class: "more result" },
    h("div", { class: "note" }, `Checks run ${day(c.at)} on ${pi}. `, close),
    kv([
      ["SPI", yes(r.spi), "/dev/spidev0.0 exists (the ADC needs it)"],
      ["I²C", r.i2c == null ? h("span", { class: "m" }, "i2cdetect not installed") : r.i2c.length ? r.i2c.join(", ") : h("span", { class: "a" }, "nothing found"),
        "Addresses answering on bus 1"],
      ["Camera", yes(r.camera)],
      ["Stock app", r.app_running ? h("span", { class: "a" }, "running") : "none"],
      ["Stop pins", pinWords(r.stop_pins), "Pins Stop holds low: lo is off"],
      ["Thermistor", !adc ? (r.app_running ? h("span", { class: "m" }, "not read: the app holds the ADC") : null)
        : adc.error ? h("span", { class: "r" }, adc.error)
        : adc.temp_c == null ? h("span", { class: "a" }, `no reading at ${adc.volts} V (open or shorted)`)
        : `${adc.temp_c.toFixed(1)} °C at ${adc.volts} V`],
      ["Power", tw.length ? tw.map(([w, tone], i) => [i ? ", " : "", h("span", { class: tone }, w)]) : "OK"],
      ["CPU", r.cpu_c == null ? null : `${Math.round(r.cpu_c)} °C`],
    ]));
}

function logsBlock(pi) {
  const l = U(pi).logs;
  const close = btn("Hide", "sm", () => { U(pi).logs = null; redraw(); });
  if (!l.ok) return h("div", { class: "more result" }, h("div", { class: "note r" }, `Logs on ${pi}: ${say(l, "failed.")}`), close);
  const files = [...(l.files || [])].sort((a, b) => b.mtime - a.mtime);
  return h("div", { class: "more result" },
    h("div", { class: "note" }, `${files.length} CSV log${files.length === 1 ? "" : "s"} on ${pi} (/srv/fred and the app folder). `, close),
    files.length ? h("table", { class: "tbl" },
      h("thead", null, h("tr", null, h("th", null, "Name"), h("th", null, "Size"), h("th", null, "Date"), h("th", null, ""))),
      h("tbody", null, files.map((f) => h("tr", null,
        h("td", null, f.name), h("td", { class: "m" }, bytes(f.bytes)), h("td", { class: "m" }, day(f.mtime)),
        h("td", null, h("a", { class: "hb sm", download: "", title: "Download through the hub (up to 20 MB)",
          href: `/api/file?pi=${encodeURIComponent(pi)}&name=${encodeURIComponent(f.name)}` }, "Download"))))))
      : h("div", { class: "empty" }, "No CSV logs found."));
}

// ------------------------------------------------------------------ one row
function row(pi, p, ctx) {
  const u = U(pi), t = p.telemetry || {};
  const ms = machineState(p);
  const online = p.status === "online";
  const notOn = online ? null : `${pi} is ${p.status === "unknown" ? "not reporting yet" : p.status}.`;
  const rebootWhy = notOn || (t.app_running ? "Refused while the stock app is running: stop it first."
    : coreLive(p) ? "Refused while fred-core runs on this Pi." : null);
  const end = h("div", { class: "end" },
    btn(u.stopping ? spinning("Stopping…") : "Stop", "stop", () => stop(pi, ctx),
      u.stopping ? "Sending…" : ctx.can("stop") ? null : "Your role may not stop.",
      "One press: stops the machine and holds heater, fan, spool and stepper pins low."),
    ctx.can("checks") ? btn(u.busy === "checks" ? spinning("Checking…") : "Run checks", "", () => runChecks(pi, ctx),
      notOn || (u.busy === "checks" ? "Running…" : null), "SPI, I²C, camera, stock app, stop pins, thermistor, power") : null,
    ctx.can("list_logs") ? btn(u.busy === "list_logs" ? spinning("Listing…") : "Logs", "", () => listLogs(pi, ctx),
      notOn || (u.busy === "list_logs" ? "Listing…" : null), "List the run logs (CSV) on this Pi") : null,
    ctx.can("reboot") ? btn("Reboot", "", () => { u.open = u.open === "reboot" ? null : "reboot"; redraw(); }, rebootWhy,
      "Two presses. The Pi is offline for about a minute.") : null,
    btn("Remote", u.remote ? "pri" : "", () => { u.remote = !u.remote; redraw(); }, null, "SSH command and VNC address"));
  return h("div", { class: `crow ${ms.cls}` },
    h("div", { class: "id" }, lampHead(pi, p)),
    h("div", { class: "mid" }, mid(p)),
    end,
    u.open === "reboot" ? confirmReboot(pi, p, ctx) : null,
    u.checks ? checksBlock(pi) : null,
    u.logs ? logsBlock(pi) : null,
    u.remote ? remoteBlock(pi, p, ctx) : null);
}

function rowSig(pi, p, ctx) {
  const t = p.telemetry || {};
  const r = reading(p);
  const u = U(pi);
  return JSON.stringify([p.status, p.status === "online" ? "" : ago(p.age_s), t.app_running, t.arm && [t.arm.state, t.arm.user],
    t.last_stop, (t.net || {}).tailscale, r.text, coreLive(p), coreDoing(p), partsOn(p), u, ctx.me,
    ["stop", "checks", "list_logs", "reboot"].map(ctx.can)]);
}

// ------------------------------------------------------------------ recent actions
// The hub writes a "sent" row and then a result row; show a "sent" row only while it has no result yet.
function settled(audit) {
  return audit.filter((a) => a.ok != null || !audit.some((b) => b.ok != null && b.ts >= a.ts
    && b.pi === a.pi && b.action === a.action && b.user === a.user));
}

// Plain words for what the hub records on its own (the Pi actions bring their own labels).
const HUB_WORDS = { core_adopt: "Took FrED's settings", core_mode_kept: "Kept FrED's mode", model: "Switch model",
  tier3_run: "Ask the Advisor", tier3_approve: "Approve proposal", tier3_dismiss: "Dismiss proposal",
  core_mode: "Switch mode", core_setpoints: "Change settings", core_stop: "Stop fred-core", core_tier2: "AI steps in on or off",
  core_rule_remove: "Remove a learned rule", tier2_call: "AI asked about a fault", tier2_action: "AI changed a setting",
  tier2_stop: "AI stopped a FrED" };
const actionWords = (s, a) => (s.actions[a] || {}).label || HUB_WORDS[a]
  || String(a).replace(/[_-]+/g, " ").replace(/^./, (c) => c.toUpperCase());

function auditTable(s) {
  const rows = settled(s.audit);
  if (!rows.length) return h("div", { class: "empty" }, "No actions yet.");
  const word = (ok) => (ok === 1 || ok === true ? h("span", { class: "ok" }, "Done")
    : ok === 0 || ok === false ? h("span", { class: "r" }, "Failed") : h("span", { class: "m" }, "Sent"));
  return h("table", { class: "tbl" },
    h("thead", null, h("tr", null, ["Time", "Who", "Machine", "Action", "Result"].map((x) => h("th", null, x)))),
    h("tbody", null, rows.map((a) => h("tr", { title: a.detail || null },
      h("td", { class: "m" }, day(a.ts)), h("td", null, a.user), h("td", null, a.pi),
      h("td", null, actionWords(s, a.action)), h("td", null, word(a.ok))))));
}

// ------------------------------------------------------------------ tab
export function render(root, ctx) {
  last = { root, ctx };
  const s = ctx.state;
  if (!root.querySelector(".ctl-rows")) {
    auditSig = "";
    root.replaceChildren(h("div", { class: "stack" },
      h("section", { class: "pnl" },
        h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Machines"), helpBtn("control_machines"), h("span", { class: "rule" }),
          h("span", { class: "ctr" }, "Stop is one press. Start is on the host-pi screen. The 12 V switch is the real e-stop.")),
        h("div", { class: "ctl-note" }), h("div", { class: "ctl-rows" })),
      h("section", { class: "pnl" },
        h("div", { class: "ph" }, h("h2", { class: "lbl" }, "Recent actions"), helpBtn("control_actions"), h("span", { class: "rule" }),
          h("span", { class: "ctr" }, "Hover a row for details")),
        h("div", { class: "ctl-audit" }))));
  }
  const note = root.querySelector(".ctl-note");
  const viewer = !ctx.can("checks");
  note.replaceChildren(viewer ? h("div", { class: "note" }, `Your role (${ctx.me.role}) can look and press Stop. `
    + "Checks, logs and reboot need operator access: ask Hung.") : "");
  const pis = s.order.filter((pi) => s.pis[pi].machine);
  ctx.keyed(root.querySelector(".ctl-rows"), pis.map((pi) => ({
    key: pi, sig: rowSig(pi, s.pis[pi], ctx), build: () => row(pi, s.pis[pi], ctx) })));
  const as = JSON.stringify(s.audit);
  if (as !== auditSig) { auditSig = as; root.querySelector(".ctl-audit").replaceChildren(auditTable(s)); }
}
