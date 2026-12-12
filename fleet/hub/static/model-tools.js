// "What the model can do": a closed-by-default list on the Advisor tab, read from the hub (t3.tools, built in
// fleet/hub/model_tools.py from the code that really runs, so it can't drift from what the model is allowed).
import { h } from "./util.js";

const OPEN_KEY = "fred-t3-tools";
const CSS = "/static/model-tools.css";
if (!document.querySelector(`link[href="${CSS}"]`)) {
  document.head.append(h("link", { rel: "stylesheet", href: CSS }));
}

const item = (name, what, tag, title) => h("li", title ? { title } : null,
  h("code", null, name), h("span", null, what), tag ? h("span", tag.cls ? { class: tag.cls } : null, tag.txt) : null);

export function modelTools() {
  let open = false;
  try { open = sessionStorage.getItem(OPEN_KEY) === "1"; } catch {}
  const count = h("span", { class: "mt-n" });
  const body = h("div", { class: "mt-body" });
  const el = h("details", { class: "mt", open, hidden: true, on: { toggle: (e) => {
    try { sessionStorage.setItem(OPEN_KEY, e.target.open ? "1" : "0"); } catch {}
  } } }, h("summary", { title: "Everything the Advisor model can do on its own, and what needs your press." },
    "What the model can do ", count), body);
  let sig = "";
  return { el, update(t) {
    const s = JSON.stringify(t || null);
    if (s === sig) return;
    sig = s;
    el.hidden = !t;
    if (!t) return;
    const who = (x) => (x.who && x.who !== "everyone" ? { cls: "mt-who", txt: x.who } : null);
    const looks = [...(t.look || []), ...(t.spool || [])];
    count.textContent = `· ${looks.length} look-ups · ${(t.propose || []).length} proposals · ${(t.settings || []).length} settings`;
    body.replaceChildren(
      h("div", { class: "mt-grp" }, h("h3", null, "Looks up by itself"),
        h("p", null, "Read-only. Runs without asking."),
        h("ul", { class: "mt-list" }, looks.map((x) => item(x.name, x.what, who(x))))),
      h("div", { class: "mt-grp" }, h("h3", null, "Proposes, you press"),
        h("p", null, "Nothing happens until you approve it here."),
        h("ul", { class: "mt-list" }, (t.propose || []).map((x) => item(x.name, x.what)))),
      h("div", { class: "mt-grp" }, h("h3", null, "Settings it may suggest"),
        h("p", null, "Only inside these ranges."),
        h("ul", { class: "mt-list" }, (t.settings || []).map((x) => item(x.name, x.what, { cls: "mt-range", txt: x.range })))),
      h("div", { class: "mt-grp" }, h("h3", null, "Cannot do"),
        h("ul", { class: "mt-list mt-no" }, (t.cannot || []).map((x) => h("li", null, x)))),
      h("p", { class: "mt-grp mt-wide" }, t.rules || ""));
  } };
}
