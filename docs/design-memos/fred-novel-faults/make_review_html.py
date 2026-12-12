"""Build the answer-key review page from novel_set.jsonl (questions) and REVIEW.md (plain titles and reasons).

    python3 make_review_html.py          # writes review_keys.html (standalone) and review_keys_inline.html (chat)
"""
import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
items = [json.loads(l) for l in open(HERE / "novel_set.jsonl")]
review = (HERE / "REVIEW.md").read_text()
plain = {}
for m in re.finditer(r"### (\d+)\. (.+?)(?: · \*\*medium confidence\*\*)?\n.*?\*\*Why:\*\* (.+?)\n", review, re.S):
    plain[f"nf-{int(m.group(1)):03d}"] = (m.group(2).strip(), m.group(3).strip())
assert len(plain) == len(items), len(plain)

GROUPS = {
    "tree-visible numbers": ("A", "Clue in numbers the tree can read", "A fair head-to-head: tree and model see the same thing."),
    "log-only numbers": ("B", "Clue in the log, outside the tree's 13 numbers", "Timing and repeats. If the tree loses here, the fix may be a new log column, not a model."),
    "harmless words": ("C", "Readings healthy; the words are just an oddity", "Checks that unusual words don't scare a model into calling you."),
    "deciding words": ("D", "The deciding clue is something the operator said", "The tree can't win these by design. Each is also run with the words removed."),
}
RULE_COVERED = {"nf-002": "stall", "nf-004": "stuck", "nf-010": "frozen"}
SPOKEN = {"nf-024", "nf-025"}


def choice(c):
    code, _, desc = c.partition(" (")
    desc = desc.rstrip(")").replace("flag a person", "call a person")
    return code, desc[:1].upper() + desc[1:]


def physics(why):
    m = re.search(r"(?:Number check|Check):\s*(.*?)(?:Reasoning, not a measurement\.|Physics reasoning, not measured FrED evidence\.|$)", why, re.S)
    return m.group(1).strip() if m else ""


data = []
for r in items:
    title, reason = plain[r["id"]]
    tags = []
    if r["confidence"] == "medium":
        tags.append(["warn", "Medium confidence"])
    if r["id"] in RULE_COVERED:
        tags.append(["dim", f"Also caught by the '{RULE_COVERED[r['id']]}' stop rule"])
    if r["id"] in SPOKEN:
        tags.append(["info", "Spoken request"])
    g = GROUPS[r["slice"]]
    data.append(dict(n=int(r["id"][3:]), id=r["id"], group=g[0], title=title, situation=r["question"],
                     choices=[choice(c) for c in r["choices"]], answer="ABCD".index(r["answer"]),
                     why=reason, physics=physics(r["why"]), tags=tags))
data.sort(key=lambda d: ("ABCD".index(d["group"]), d["n"]))
for i, d in enumerate(data, 1):
    d["seq"] = i

CSS = """
*{box-sizing:border-box}
.wrap{max-width:860px;margin:0 auto;font-family:var(--font-sans);color:var(--foreground);line-height:1.5}
h1{font-size:20px;margin:4px 0 6px;font-weight:600}
.lede{color:var(--muted-foreground);margin:0 0 10px;font-size:14px}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13px;color:var(--muted-foreground);margin-bottom:14px}
.legend b{color:var(--foreground);font-weight:600}
.bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:8px 0 12px}
.seg{display:inline-flex;border:1px solid var(--border);border-radius:var(--radius);overflow:hidden}
.seg button{border:0;border-radius:0}
button{font:inherit;font-size:14px;min-height:44px;padding:0 16px;cursor:pointer;color:var(--foreground);
  background:var(--secondary);border:1px solid var(--border);border-radius:var(--radius)}
button:hover{border-color:var(--ring)}
button.on{background:var(--primary);color:var(--primary-foreground);border-color:var(--primary)}
.count{font-size:13px;color:var(--muted-foreground);margin-left:auto}
.strip{display:grid;grid-template-columns:repeat(auto-fill,minmax(44px,1fr));gap:6px;margin-bottom:14px}
.strip button{padding:0;font-family:var(--font-mono);font-size:13px;min-height:44px;position:relative}
.strip .grp{position:absolute;top:2px;left:5px;font-size:9px;color:var(--muted-foreground)}
.strip button.ok{border-color:var(--success);color:var(--success)}
.strip button.chg{border-color:var(--warning);color:var(--warning)}
.strip button.cur{outline:2px solid var(--ring);outline-offset:1px}
.ghead{margin:22px 0 4px;font-size:15px;font-weight:600}
.ghead small{display:block;font-weight:400;color:var(--muted-foreground);font-size:13px}
.card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:16px;margin:10px 0}
.card.ok{border-color:var(--success)}
.card.chg{border-color:var(--warning)}
.top{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.num{font-family:var(--font-mono);color:var(--muted-foreground);font-size:13px}
.title{font-size:17px;font-weight:600}
.tags{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 0}
.tag{font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid var(--border);color:var(--muted-foreground)}
.tag.warn{color:var(--warning);border-color:var(--warning)}
.tag.info{color:var(--info);border-color:var(--info)}
.lab{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted-foreground);margin:14px 0 4px}
.sit{margin:0;padding:10px 12px;border-left:3px solid var(--border);background:var(--code-background);
  border-radius:0 var(--radius) var(--radius) 0;font-size:14px}
ol.ch{list-style:none;margin:0;padding:0;display:grid;gap:6px}
ol.ch li{display:flex;gap:10px;align-items:baseline;padding:8px 10px;border:1px solid var(--border);border-radius:var(--radius);font-size:14px}
ol.ch li .L{font-family:var(--font-mono);color:var(--muted-foreground);width:14px}
ol.ch li code{font-family:var(--font-mono);font-size:12px;color:var(--muted-foreground);margin-left:auto;white-space:nowrap}
ol.ch li.ans{border-color:var(--success);background:var(--accent-surface,transparent)}
ol.ch li.ans .pick{color:var(--success);font-weight:600;font-size:12px;white-space:nowrap}
.why{margin:0;font-size:14px}
details{margin-top:10px;font-size:13px;color:var(--muted-foreground)}
summary{cursor:pointer;min-height:28px}
.act{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;align-items:center}
.act button.ok.on{background:var(--success);border-color:var(--success);color:var(--success-foreground,#000)}
.act button.chg.on{background:var(--warning);border-color:var(--warning);color:var(--warning-foreground,#000)}
textarea,input{font:inherit;font-size:14px;color:var(--foreground);background:var(--background);border:1px solid var(--border);
  border-radius:var(--radius);padding:8px 10px;width:100%}
textarea{min-height:64px;margin-top:8px;display:none}
.card.chg textarea{display:block}
.nav{display:flex;justify-content:space-between;gap:8px;margin-top:6px}
.foot{margin-top:18px;padding-top:12px;border-top:1px solid var(--border)}
.foot label{font-size:14px;display:block;margin-bottom:6px}
.foot input{max-width:220px}
#out{display:none;margin-top:10px;min-height:120px;font-family:var(--font-mono);font-size:12px}
.src{font-size:12px;color:var(--muted-foreground);margin-top:14px}
.hide{display:none}
"""

STANDALONE_ROOT = """
:root{--background:#04090b;--foreground:#e4eef0;--muted-foreground:#9db2b6;--card:#071115;--secondary:#0b171b;
--border:rgba(120,200,210,.30);--ring:#82b3ba;--primary:#82b3ba;--primary-foreground:#04090b;--success:#7fd1b9;
--success-foreground:#04090b;--warning:#ffb547;--warning-foreground:#04090b;--info:#a7acff;--code-background:#0b171b;
--accent-surface:rgba(127,209,185,.08);--radius:6px;
--font-sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;--font-mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
html,body{background:var(--background);margin:0}
body{padding:20px 16px 40px}
"""

JS = r"""
const D = __DATA__;
const KEY = 'fred-novel-keys-v1';
let S = {}; try { S = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) {} };
let mode = 'one', cur = 0;
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const GH = __GROUPS__;
function card(d) {
  const st = S[d.id] || {};
  const ch = d.choices.map((c, i) => `<li class="${i === d.answer ? 'ans' : ''}"><span class="L">${'ABCD'[i]}</span>
    <span>${esc(c[1])}</span>${i === d.answer ? '<span class="pick">✓ council answer</span>' : ''}<code>${esc(c[0])}</code></li>`).join('');
  const tags = d.tags.map(t => `<span class="tag ${t[0]}">${esc(t[1])}</span>`).join('');
  return `<article class="card ${st.v || ''}" data-id="${d.id}">
    <div class="top"><span class="num">#${d.seq} · group ${d.group} · ${d.id}</span><span class="title">${esc(d.title)}</span></div>
    ${tags ? `<div class="tags">${tags}</div>` : ''}
    <div class="lab">What the copilot sees</div><p class="sit">${esc(d.situation)}</p>
    <div class="lab">Choices</div><ol class="ch">${ch}</ol>
    <div class="lab">Why</div><p class="why">${esc(d.why)}</p>
    ${d.physics ? `<details><summary>Physics check</summary><p>${esc(d.physics)}</p></details>` : ''}
    <div class="act"><button class="ok ${st.v === 'ok' ? 'on' : ''}" data-v="ok">Looks right</button>
      <button class="chg ${st.v === 'chg' ? 'on' : ''}" data-v="chg">Change it</button></div>
    <textarea placeholder="What should the answer be, and why?">${esc(st.note || '')}</textarea>
  </article>`;
}
function render() {
  $('#strip').innerHTML = D.map((d, i) => { const v = (S[d.id] || {}).v || '';
    return `<button class="${v} ${mode === 'one' && i === cur ? 'cur' : ''}" data-i="${i}" title="${esc(d.title)}"><span class="grp">${d.group}</span>${d.seq}</button>`; }).join('');
  if (mode === 'one') {
    const d = D[cur], g = GH[d.group];
    $('#main').innerHTML = `<div class="ghead">${d.group}. ${esc(g[0])}<small>${esc(g[1])}</small></div>${card(d)}
      <div class="nav"><button id="prev" ${cur === 0 ? 'disabled' : ''}>← Previous</button>
      <span class="count">${cur + 1} of ${D.length}</span><button id="next" ${cur === D.length - 1 ? 'disabled' : ''}>Next →</button></div>`;
  } else {
    let h = '', last = '';
    D.forEach(d => { if (d.group !== last) { last = d.group; const g = GH[d.group];
      h += `<div class="ghead">${d.group}. ${esc(g[0])}<small>${esc(g[1])}</small></div>`; } h += card(d); });
    $('#main').innerHTML = h;
  }
  const ok = D.filter(d => (S[d.id] || {}).v === 'ok').length, chg = D.filter(d => (S[d.id] || {}).v === 'chg').length;
  $('#tally').textContent = `${ok} look right · ${chg} to change · ${D.length - ok - chg} not yet read`;
  $('#one').classList.toggle('on', mode === 'one'); $('#all').classList.toggle('on', mode === 'all');
}
document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.id === 'one' || b.id === 'all') { mode = b.id; render(); return; }
  if (b.id === 'prev') { cur--; render(); return; }
  if (b.id === 'next') { cur++; render(); return; }
  if (b.dataset.i !== undefined) { cur = +b.dataset.i; if (mode === 'all') { mode = 'one'; } render(); window.scrollTo(0, 0); return; }
  if (b.dataset.v) { const id = b.closest('.card').dataset.id; S[id] = S[id] || {};
    S[id].v = S[id].v === b.dataset.v ? '' : b.dataset.v; save();
    if (mode === 'one' && S[id].v === 'ok' && cur < D.length - 1) cur++;
    render(); return; }
  if (b.id === 'copy') {
    const lines = ['FrED new-fault keys, my review:'];
    D.forEach(d => { const st = S[d.id] || {};
      if (st.v === 'chg') lines.push(`#${d.seq} (${d.id}) ${d.title}: CHANGE. ${st.note || '(no note)'}`); });
    const ok = D.filter(d => (S[d.id] || {}).v === 'ok').map(d => d.seq);
    const open = D.filter(d => !(S[d.id] || {}).v).map(d => d.seq);
    lines.push(`Look right: ${ok.length ? ok.join(', ') : 'none'}`);
    if (open.length) lines.push(`Not reviewed: ${open.join(', ')}`);
    const stick = $('#stick').value.trim(); if (stick) lines.push(`Glue stick length: ${stick}`);
    const t = lines.join('\n'), out = $('#out'); out.value = t; out.style.display = 'block'; out.select();
    try { navigator.clipboard.writeText(t).then(() => { b.textContent = 'Copied ✓'; }, () => { b.textContent = 'Select the text below and copy'; }); }
    catch (err) { b.textContent = 'Select the text below and copy'; }
  }
});
document.addEventListener('input', e => {
  if (e.target.tagName === 'TEXTAREA' && e.target.closest('.card')) { const id = e.target.closest('.card').dataset.id;
    S[id] = S[id] || {}; S[id].note = e.target.value; save(); }
  if (e.target.id === 'stick') { S._stick = e.target.value; save(); }
});
$('#stick').value = S._stick || '';
render();
"""

BODY = """<div class="wrap">
<h1>New-fault questions: check the answer keys</h1>
<p class="lede">25 situations the simulator never produced. For each, the copilot sees the situation and must pick one of
four actions. The council's answer is marked. Mark each <b>Looks right</b> or <b>Change it</b> (with a note), then copy
your answers at the bottom and paste them to Claude. Physics and stock-code reasoning, not measured on a FrED.</p>
<div class="legend"><span><b>Call</b> = do nothing and call you</span><span><b>Stay silent</b> = change nothing, keep
watching</span><span><b>Stop</b> = heater and motors off, and call you</span></div>
<div class="bar"><span class="seg"><button id="one">One at a time</button><button id="all">Show all</button></span>
<span class="count" id="tally"></span></div>
<div class="strip" id="strip"></div>
<div id="main"></div>
<div class="foot"><label for="stick">How long is one glue stick? (question __STICKQ__ assumes 100 mm)</label>
<input id="stick" placeholder="e.g. 100 mm">
<div class="act"><button id="copy">Copy my answers</button></div>
<textarea id="out" readonly></textarea>
<p class="src">Source: docs/design-memos/fred-novel-faults/novel_set.jsonl (council of Fable and Neon, 4 Dec 2026;
lead's physics checks in LEDGER.md). Groups: A tree-visible numbers, B log-only numbers, C harmless words, D deciding
words. Your marks are kept in this browser only.</p>
</div>"""


def page(standalone):
    groups = {v[0]: [v[1], v[2]] for v in GROUPS.values()}
    js = JS.replace("__DATA__", json.dumps(data)).replace("__GROUPS__", json.dumps(groups))
    root = STANDALONE_ROOT if standalone else ""
    body = BODY.replace("__STICKQ__", str(next(d["seq"] for d in data if d["id"] == "nf-012")))
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>FrED new-fault answer keys</title><style>{root}{CSS}</style></head>'
            f'<body>{body}<script>{js}</script></body></html>')


(HERE / "review_keys.html").write_text(page(True))
(HERE / "review_keys_inline.html").write_text(page(False))
print(len(data), "questions")
