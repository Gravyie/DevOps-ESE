// plumb ui: polls the local server, renders plain-English incidents. No framework, no build step.
"use strict";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const S = { ov: null, inc: [], open: new Set(), limit: 8, busy: new Set() };

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

let toastT;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast on" + (err ? " err" : "");
  clearTimeout(toastT);
  toastT = setTimeout(() => (t.className = "toast"), err ? 6000 : 3500);
}

function dur(ms) {
  if (ms == null) return "";
  const s = Math.max(1, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}m`;
}
function ago(ms) {
  if (!ms) return "never";
  const s = (Date.now() - ms) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.max(1, Math.floor(s / 60))} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
function when(ms) {
  const d = new Date(ms), today = new Date();
  return d.toDateString() === today.toDateString() ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

// ── status ──
function renderStatus() {
  const o = S.ov, inc = S.inc;
  if (!o) return;
  $("#demo").hidden = !o.demo;
  $("#ctx").textContent = o.demo ? "demo" : `${o.account} · ${o.region} · you: ${o.me}`;
  $("#autofix").checked = o.autofix;
  $("#autofix-state").textContent = o.autofix ? "on" : "off";

  const need = inc.filter((i) => ["needs-you", "reported", "off", "problem"].includes(i.state));
  const working = inc.filter((i) => i.state === "working");
  const res = o.stacks.reduce((n, s) => n + (s.resources || []).length, 0);
  const h = $("#headline"), sub = $("#sub");
  if (!o.stacks.length) {
    h.innerHTML = "Not watching any stacks yet.";
    sub.innerHTML = `Pick a CloudFormation stack to protect: <code>plumb watch &lt;stack-name&gt;</code>`;
  } else if (working.length) {
    h.innerHTML = `Plumb is <em>fixing</em> a change right now.`;
    sub.textContent = `${working[0].what}. ${working[0].where}.`;
  } else if (need.length) {
    h.innerHTML = need.length > 1 ? `${need.length} changes need <em>you</em>.` : `1 change needs <em>you</em>.`;
    sub.textContent = "Plumb did not undo these by itself. Each one below says why, and what you can do.";
  } else {
    h.innerHTML = `Everything <span class="ok">matches Git</span>.`;
    sub.textContent = `${o.stacks.length} stack${o.stacks.length > 1 ? "s" : ""}, ${res} resources. If anyone changes one by hand, Plumb notices within seconds${o.autofix ? " and undoes risky changes by itself" : ""}.`;
  }
  const st = o.stats, f = [];
  f.push(`Auto-fix <b>${o.autofix ? "on" : "off"}</b>`);
  if (st.changes_7d) f.push(`<b>${st.changes_7d}</b> changes caught this week`);
  if (st.auto_fixed_7d) f.push(`<b>${st.auto_fixed_7d}</b> undone automatically`);
  if (st.median_notice_ms != null) f.push(`noticed in <b>~${dur(st.median_notice_ms)}</b>`);
  if (st.median_fix_ms != null) f.push(`put back in <b>~${dur(st.median_fix_ms)}</b>`);
  $("#facts").innerHTML = f.map((x) => `<li>${x}</li>`).join("");
  $("#checked").textContent = o.last_check ? `full comparison ${ago(o.last_check)}` : "";
  if (o.dashboard) { $("#dash").href = o.dashboard; $("#dash").hidden = false; }
}

// ── pieces ──
const badge = (i) => {
  let label = i.state_label;
  if (i.state === "fixed" && i.mttr_ms != null && i.resolved_by === "policy") label = `Fixed in ${dur(i.mttr_ms)}`;
  return `<span class="badge s-${i.state}">${esc(label)}</span>`;
};
function diffTable(i) {
  if (!i.diff || !i.diff.length) return "";
  return `<table class="diff"><tr><th>In Git</th><th>Live</th><th>Property</th></tr>${i.diff.map((d) =>
    `<tr><td class="git">${esc(d.git)}</td><td class="live">${esc(d.live)}</td><td class="path">${esc(d.path)}</td></tr>`).join("")}</table>`;
}
function actions(i) {
  const b = [];
  if (i.can_undo) b.push(`<button class="btn ink" data-act="undo" data-id="${i.id}" title="Plumb changes it back to what the template in Git says, then checks">Undo: match Git</button>`);
  if (i.can_keep) b.push(`<button class="btn" data-act="keep" data-id="${i.id}" title="Plumb leaves it alone for 72 hours while you update the template in Git">Keep it, I'll update Git</button>`);
  return b.length ? `<div class="actions">${b.join("")}</div>` : "";
}
function steps(i) {
  if (!i.steps.length) return "";
  return `<ol class="steps">${i.steps.map((s) => `<li><span class="t">${s.t ? clock(s.t) : ""}</span>${esc(s.text)}</li>`).join("")}</ol>`;
}
function why(i) {
  return i.why ? `<p class="why"><b>Rule ${esc(i.rule_id || "")}</b> (${esc(i.severity || "")}): ${esc(i.why)}</p>` : "";
}
const meta = (i) => `${esc(i.where)} · ${esc(i.who)} · ${ago(i.changed_at || i.detected_at)}`;

function renderNeeds() {
  const need = S.inc.filter((i) => ["needs-you", "reported", "off", "problem"].includes(i.state));
  $("#needs").hidden = !need.length;
  $("#needs-hint").textContent = need.length ? "Undo puts it back the way Git says. Keep leaves it for 72h while you update Git." : "";
  $("#needs-list").innerHTML = need.map((i) => `
    <article class="card ${i.state === "problem" ? "problem" : ""}">
      ${badge(i)}
      <h3>${esc(i.what)}</h3>
      <div class="meta">${meta(i)}</div>
      ${diffTable(i)}
      <p class="say">${esc(i.outcome)}</p>
      ${actions(i)}
    </article>`).join("");
}

function renderFeed() {
  const list = S.inc.slice(0, S.limit);
  $("#more").hidden = S.inc.length <= S.limit;
  if (!list.length) {
    $("#feed").innerHTML = `<p class="empty">Nothing has changed outside your pipeline yet.${S.ov && S.ov.example ? " Try one of the buttons below." : ""}</p>`;
    return;
  }
  $("#feed").innerHTML = list.map((i) => {
    const open = S.open.has(i.id);
    return `<article class="item ${open ? "open" : ""}" data-id="${i.id}">
      <button class="row" data-toggle="${i.id}" aria-expanded="${open}">
        <span class="when">${when(i.detected_at)}</span>
        <span><span class="what">${esc(i.what)}</span><span class="meta">${meta(i)}</span></span>
        ${badge(i)}
        <span class="chev">›</span>
      </button>
      ${open ? `<div class="detail">
        <p class="say">${esc(i.outcome)}</p>
        ${diffTable(i)}${why(i)}${steps(i)}
        ${i.mttd_ms != null ? `<p class="hint">Noticed ${dur(i.mttd_ms)} after the change${i.mttr_ms != null ? `, put back ${dur(i.mttr_ms)} after it` : ""}.</p>` : ""}
        ${actions(i)}
        <div class="ids">id ${esc(i.id)} · ${esc(i.resource_type || "")} ${esc(i.physical_id || "")}${i.event_name ? " · " + esc(i.event_name) : ""}</div>
      </div>` : ""}
    </article>`;
  }).join("");
}

function renderTry() {
  const o = S.ov;
  $("#try").hidden = !(o && o.example);
  const items = [
    ["open-ssh", "Open SSH to the internet", "Risky: Plumb should undo it by itself"],
    ["public-bucket", "Turn off bucket protection", "Risky: Plumb should undo it by itself"],
    ["versioning-off", "Turn off bucket versioning", "Risky: Plumb should undo it by itself"],
    ["rate-limit", "Change the rate limit 250 → 100000", "Maybe on purpose: Plumb should ask you"],
    ["untag", "Remove the cost-center tag", "Low risk: Plumb should only report it"],
  ];
  if (!$("#try-grid").children.length)
    $("#try-grid").innerHTML = items.map(([k, t, e]) => `<button class="try" data-try="${k}"><b>${t}</b><span>${e}</span></button>`).join("");
}

function renderWatch() {
  const o = S.ov;
  if (!o) return;
  $("#stacks").innerHTML = o.stacks.length ? o.stacks.map((s) => {
    const bad = (s.resources || []).filter((r) => r.drift === "MODIFIED" || r.drift === "DELETED").length;
    const head = s.drift === "NOT_CHECKED" ? `<span class="badge s-kept">Not checked yet</span>`
      : bad || s.drift === "DRIFTED" ? `<span class="badge s-needs-you">${bad || "Some"} differ from Git</span>` : `<span class="badge s-fixed">Matches Git</span>`;
    return `<div class="stack"><div class="stack-head"><b>${esc(s.name)}</b>${head}</div>
      ${(s.resources || []).map((r) => `<div class="res"><span><i class="dot ${r.drift === "IN_SYNC" ? "" : r.drift === "NOT_CHECKED" ? "unk" : "bad"}"></i>${esc(r.name)}</span><span class="rid">${esc(r.id || "")}</span></div>`).join("")}
    </div>`;
  }).join("") : `<div class="stack"><p class="hint" style="margin:0">No stacks yet. Run <code>plumb watch &lt;stack-name&gt;</code>.</p></div>`;
  $("#rules").innerHTML = o.rules.length ? o.rules.map((r) => `<li><span>${esc(r.label)}</span>${r.ok ? `<span class="badge s-fixed">OK</span>` : `<span class="badge s-problem">${r.broken} broken</span>`}</li>`).join("")
    : `<li class="hint">AWS Config rules not found.</li>`;
  const cls = { "Undo automatically": "act-undo", "Ask you first": "act-ask", "Tell you": "act-tell" };
  $("#policy").innerHTML = o.policy.map((p) => `<tr><td>${esc(p.what)}<span class="w">${esc(p.why)}</span></td><td><span class="act ${cls[p.action] || ""}">${esc(p.action)}</span></td></tr>`).join("");
}

function render() { renderStatus(); renderNeeds(); renderFeed(); renderTry(); renderWatch(); }

// ── data ──
let failures = 0;
async function refresh() {
  try {
    const [ov, inc] = await Promise.all([api("/api/overview"), api("/api/incidents")]);
    S.ov = ov;
    S.inc = inc.filter((i) => i.state !== "internal");
    failures = 0;
    render();
  } catch (e) {
    if (++failures === 2) toast(`Cannot load data: ${e.message}`, true);
  }
}

// ── actions ──
document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("[data-toggle],[data-act],[data-try]");
  if (!t) return;
  if (t.dataset.toggle) {
    const id = t.dataset.toggle;
    S.open.has(id) ? S.open.delete(id) : S.open.add(id);
    renderFeed();
    return;
  }
  if (t.dataset.act) {
    const { act, id } = t.dataset;
    t.disabled = true;
    t.textContent = act === "undo" ? "Putting it back…" : "Keeping…";
    try {
      const i = await api(`/api/incidents/${id}/${act}`, {});
      toast(i.outcome || "Done");
    } catch (e) { toast(e.message, true); }
    refresh();
    return;
  }
  if (t.dataset.try) {
    document.querySelectorAll(".try").forEach((b) => (b.disabled = true));
    try {
      const r = await api("/api/try", { scenario: t.dataset.try });
      toast(`Done: ${r.what}. Now watch "What happened"…`);
      window.scrollTo({ top: $("#feed").offsetTop - 140, behavior: "smooth" });
    } catch (e) { toast(e.message, true); }
    setTimeout(() => document.querySelectorAll(".try").forEach((b) => (b.disabled = false)), 4000);
  }
});

$("#autofix").addEventListener("change", async (e) => {
  const on = e.target.checked;
  try {
    await api("/api/autofix", { on });
    toast(on ? "Auto-fix on: Plumb undoes risky changes by itself." : "Auto-fix off: Plumb only records and reports.");
  } catch (err) { toast(err.message, true); e.target.checked = !on; }
  refresh();
});

$("#check").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  b.disabled = true; b.textContent = "Comparing with Git…";
  try {
    const r = await api("/api/check", {});
    const bad = (r.stacks || []).filter((s) => s.status !== "IN_SYNC");
    toast(bad.length ? `${bad.length} stack(s) differ from Git, see below.` : "Checked: everything matches Git.");
  } catch (err) { toast(err.message, true); }
  b.disabled = false; b.textContent = "Check now";
  refresh();
});

$("#more").addEventListener("click", () => { S.limit += 20; renderFeed(); });
$("#how-close").addEventListener("click", () => { $("#how").hidden = true; localStorage.setItem("plumb.how", "hidden"); });
$("#how-open").addEventListener("click", () => { $("#how").hidden = false; localStorage.removeItem("plumb.how"); window.scrollTo({ top: 0, behavior: "smooth" }); });
$("#how").hidden = localStorage.getItem("plumb.how") === "hidden";

refresh();
setInterval(refresh, 3000);
