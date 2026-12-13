// plumb console: vanilla JS with no build step. Polls the local API every 4s.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const state = { overview: null, incidents: [], filter: "all", selected: null, lastOk: 0, confirm: null };

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const tryJSON = (s) => { if (s == null || s === "" || s === "null") return null; try { return JSON.parse(s); } catch { return s; } };

function dur(ms) {
  if (ms == null) return "—";
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60), r = s % 60;
  if (m < 60) return r ? `${m}m ${r}s` : `${m}m`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}
function ago(ts) {
  if (!ts) return "—";
  const s = Math.max(0, (Date.now() - ts) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}
const clock = (ts) => new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

const STATUS = {
  RESOLVED: ["Restored", "ok"], REMEDIATING: ["Reverting", "run"], AWAITING_APPROVAL: ["Needs approval", "wait"],
  DRY_RUN: ["Dry-run", "dry"], NOTIFIED: ["Notified", ""], ESCALATED: ["Escalated", "bad"], FAILED: ["Failed", "bad"],
  DEFERRED: ["Deferred to drift loop", ""], SUPERSEDED: ["Retried", ""], EXEMPT: ["Exempt", ""], ACCEPTED: ["Accepted", ""], DETECTED: ["Detected", "run"],
};
const pill = (s) => { const [t, c] = STATUS[s] || [s, ""]; return `<span class="pill ${c}">${esc(t)}</span>`; };
const OPEN = new Set(["DETECTED", "REMEDIATING", "AWAITING_APPROVAL", "DRY_RUN", "DEFERRED", "NOTIFIED", "ESCALATED", "FAILED"]);
const HUMAN = new Set(["AWAITING_APPROVAL", "ESCALATED", "FAILED"]);

function port(r) { return r.IpProtocol === "-1" ? "all" : (r.FromPort === r.ToPort ? r.FromPort : `${r.FromPort}–${r.ToPort}`); }

// One-line human description of what changed.
function headline(i) {
  if (i.kind === "compliance") return `Config rule ${i.rule_name || i.rule_id} violated`;
  if (i.drift_status === "DELETED") return "Resource deleted outside CloudFormation";
  const d = (i.differences || [])[0] || {};
  const prop = (d.PropertyPath || "").split("/")[1] || "";
  const av = tryJSON(d.ActualValue), ev = tryJSON(d.ExpectedValue);
  if (prop === "SecurityGroupIngress" || prop === "SecurityGroupEgress") {
    const r = d.DifferenceType === "REMOVE" ? ev : av;
    const dir = prop.endsWith("Ingress") ? "Ingress" : "Egress";
    if (r && r.IpProtocol) return `${dir} ${d.DifferenceType === "REMOVE" ? "rule removed" : "opened"}: ${r.IpProtocol}/${port(r)} from ${r.CidrIp || r.CidrIpv6 || r.SourceSecurityGroupId || "?"}`;
    return `${dir} rules changed`;
  }
  if (prop === "PublicAccessBlockConfiguration") return "Bucket public-access block weakened";
  if (prop === "VersioningConfiguration") return `Versioning changed to ${av || "off"}`;
  if (prop === "Value") return `Runtime value changed ${ev ?? "?"} → ${av ?? "?"}`;
  if (prop === "Tags") return d.DifferenceType === "REMOVE" ? `Tag removed: ${(ev && ev.Key) || "?"}` : "Tags changed";
  return `${(d.DifferenceType || "changed").toLowerCase()} ${d.PropertyPath || ""}`;
}
const resLabel = (i) => `${i.logical_id || (i.resource_type || "").split("::").pop()} · ${i.physical_id || ""}`;

// network
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
async function refresh() {
  try {
    const [o, inc] = await Promise.all([api("/api/overview"), api("/api/incidents")]);
    state.overview = o; state.incidents = inc; state.lastOk = Date.now();
    render();
    if (state.selected) {
      const fresh = inc.find((x) => x.id === state.selected);
      if (fresh) renderDetail(fresh);
    }
  } catch (e) {
    $("#ctx").textContent = `cannot reach AWS: ${e.message}`;
  }
}
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = `toast show${err ? " err" : ""}`;
  clearTimeout(t._h); t._h = setTimeout(() => (t.className = "toast"), 3200);
}

// render
function render() {
  const o = state.overview, k = o.kpis;
  $("#demo-banner").hidden = !o.demo;
  $("#simulate").hidden = !o.demo;
  $("#ctx").textContent = `${o.stacks.map((s) => s.name).join(", ")} · ${o.region} · ${o.account}`;
  document.querySelectorAll("#mode button").forEach((b) => {
    b.classList.toggle("on", b.dataset.m === o.mode);
    b.setAttribute("aria-checked", b.dataset.m === o.mode);
  });
  if (o.dashboard_url) { $("#dash").href = o.dashboard_url; $("#dash").hidden = false; }

  // headline
  const drifted = o.stacks.flatMap((s) => s.resources).filter((r) => r.drift === "MODIFIED" || r.drift === "DELETED");
  const total = o.stacks.reduce((n, s) => n + s.resources.length, 0);
  const human = k.needs_human;
  if (!drifted.length && !human) {
    $("#headline").innerHTML = `Everything is <em>in plumb</em>.`;
    $("#subline").textContent = `All ${total} governed resources match their declared state in Git.${o.mode === "dry-run" ? " Dry-run is on: Plumb will detect and record, but not revert." : ""}`;
  } else {
    const n = drifted.length || human;
    $("#headline").innerHTML = `${n} ${n === 1 ? "thing is" : "things are"} <em>out of plumb</em>.`;
    $("#subline").textContent = `${drifted.length} of ${total} resources differ from Git · ${human} need${human === 1 ? "s" : ""} a human decision.`;
  }

  // 24h spark
  const now = Date.now(), buckets = new Array(24).fill(0);
  state.incidents.forEach((i) => { const h = Math.floor((now - i.detected_at) / 3600000); if (h >= 0 && h < 24) buckets[23 - h]++; });
  const max = Math.max(1, ...buckets);
  $("#spark").innerHTML = buckets.map((b, idx) => `<i class="${b && idx >= 22 ? "hot" : ""}" style="height:${Math.max(6, (b / max) * 100)}%" title="${b} detection${b === 1 ? "" : "s"}"></i>`).join("");

  // kpis
  const kp = [
    ["Open incidents", k.open, "", k.needs_human ? `${k.needs_human} need a human` : "none waiting on a human", k.needs_human > 0],
    ["Restored · 24h", k.restored_24h, `/${k.detected_24h}`, `${k.auto_24h} automatically, no human`, false],
    ["Time to detect", dur(k.mttd_p50), "", "p50 · console change → incident", false],
    ["Time to restore", dur(k.mttr_p50), "", `p95 ${dur(k.mttr_p95)} · ${k.samples} samples`, false],
  ];
  $("#kpis").innerHTML = kp.map(([t, v, s, h, a]) => `
    <div class="kpi ${a ? "alert" : ""}"><div class="k"><span>${t}</span></div>
    <div class="v">${esc(v)}<small>${esc(s)}</small></div><div class="h">${esc(h)}</div></div>`).join("");

  // loop
  const L = k.loop;
  const stages = [
    ["Sense", L.sense, "CloudTrail · AWS Config · scheduled scan"],
    ["Decide", L.decide, "remediation_policy.json → auto · approve · notify"],
    ["Act", L.act, "targeted revert · SSM Automation runbook"],
    ["Verify", L.verify, "re-detect drift → IN_SYNC or retry"],
  ];
  $("#stages").innerHTML = stages.map(([t, n, d]) => `<li class="stage"><div class="t">${t}</div><div class="n">${n}</div><div class="d">${d}</div></li>`).join("");

  // incidents
  const f = state.filter;
  const rows = state.incidents.filter((i) =>
    f === "all" ? true : f === "open" ? OPEN.has(i.status) : f === "human" ? HUMAN.has(i.status) : i.status === "RESOLVED");
  $("#rows").innerHTML = rows.length ? rows.slice(0, 60).map((i) => `
    <tr data-id="${esc(i.id)}" class="${i.id === state.selected ? "sel" : ""}">
      <td class="sev"><i class="sev-${esc(i.severity)}" title="${esc(i.severity)}"></i></td>
      <td class="when mono" title="${esc(new Date(i.detected_at).toLocaleString())}">${ago(i.detected_at)}</td>
      <td class="what"><b>${esc(headline(i))}</b><span class="mono">${esc(resLabel(i))}</span></td>
      <td class="who mono">${esc(i.actor || (i.kind === "compliance" ? "aws-config" : i.source) || "—")}</td>
      <td>${pill(i.status)}</td>
      <td class="r num" title="${i.mttr_ms == null && i.fix_ms != null ? "found by scan: detection → fixed (change time unknown)" : "change → verified IN_SYNC"}">${i.status !== "RESOLVED" ? "—" : i.mttr_ms != null ? dur(i.mttr_ms) : i.fix_ms != null ? dur(i.fix_ms) + " ·scan" : "—"}</td>
    </tr>`).join("") : `<tr><td colspan="6" class="empty">Nothing here. Infrastructure matches Git.</td></tr>`;

  // stacks
  $("#scan-at").textContent = o.last_sweep ? `scan ${ago(o.last_sweep.at)}` : "no scan yet";
  $("#stacks").innerHTML = o.stacks.map((s) => `
    <div class="stack">
      <div class="stack-h"><b>${esc(s.name)}</b>${s.drift === "IN_SYNC" ? pill("RESOLVED").replace("Restored", "In sync") : s.drift === "DRIFTED" ? `<span class="pill bad">Drifted</span>` : `<span class="pill">${esc(s.drift)}</span>`}</div>
      ${s.resources.map((r) => `
        <div class="res"><i class="dot ${r.drift === "MODIFIED" || r.drift === "DELETED" ? "bad" : r.drift === "NOT_CHECKED" ? "nc" : ""}"></i>
          <div class="n"><b>${esc(r.logical_id)}</b><span>${esc(r.physical_id)}</span></div>
          <span class="ty">${esc(r.type.split("::").slice(1).join("::"))}</span></div>`).join("")}
    </div>`).join("");

  $("#rules").innerHTML = o.rules.map((r) => `
    <li><span class="mono">${esc(r.name)}</span>${r.compliance === "COMPLIANT" ? `<span class="pill ok">Compliant</span>`
      : r.compliance === "NON_COMPLIANT" ? `<span class="pill bad">${r.noncompliant} non-compliant</span>` : `<span class="pill dry">No data yet</span>`}</li>`).join("");

  $("#exempts").innerHTML = o.exemptions.length ? o.exemptions.map((e) => `
    <li><span><span class="mono">${esc(e.resource)}</span><br><span class="muted small">${esc(e.reason)} · ${esc(e.by)}</span></span>
    <span class="muted small mono">until ${esc(new Date(e.expires_at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }))}</span></li>`).join("")
    : `<li class="none">No active exemptions.</li>`;
}

function renderDetail(i) {
  const isDrift = i.kind === "drift";
  const meta = [
    ["Resource", `${i.resource_type || ""}\n${i.physical_id || ""}`],
    isDrift && ["Stack / logical", `${i.stack} / ${i.logical_id}`],
    ["Changed by", i.actor ? `${i.actor}${i.source_ip ? `  (${i.source_ip})` : ""}` : (isDrift ? "unknown (found by scan)" : "AWS Config evaluation")],
    i.event_name && ["API call", i.event_name],
    ["Detected via", i.source],
    ["Policy", `${i.rule_id} → ${i.action}  ·  ${i.severity}`],
    i.ssm_document && ["Runbook", `${i.ssm_document}\n${i.ssm_execution_id || ""}`],
    i.mttd_ms != null && ["Time to detect", dur(i.mttd_ms)],
    i.mttr_ms != null && ["Time to restore", dur(i.mttr_ms)],
    i.mttr_ms == null && i.fix_ms != null && ["Fixed after detection", `${dur(i.fix_ms)} (found by scan; change time unknown)`],
    i.resolved_by && ["Resolved by", i.resolved_by],
    ["Incident", i.id],
  ].filter(Boolean);

  const diffs = (i.differences || []).map((d) => {
    const fmt = (v) => { const p = tryJSON(v); return p == null ? null : typeof p === "string" ? p : JSON.stringify(p, null, 2); };
    const e = fmt(d.ExpectedValue), a = fmt(d.ActualValue);
    return `<div class="diff">
      <div class="diff-path">${esc(d.PropertyPath)}<span>${esc(d.DifferenceType)}</span></div>
      <div class="diff-cols">
        <div class="diff-col c-git"><h4>Declared in Git</h4><pre class="${e == null ? "nil" : ""}">${esc(e ?? "(not present)")}</pre></div>
        <div class="diff-col c-live"><h4>Live in AWS</h4><pre class="${a == null ? "nil" : ""}">${esc(a ?? "(not present)")}</pre></div>
      </div></div>`;
  }).join("");

  const t0 = (i.timeline[0] || {}).t || i.detected_at;
  const tl = (i.timeline || []).map((t) => `
    <li><span class="ts" title="${esc(clock(t.t))}">+${dur(t.t - t0)}</span><span class="nd ${esc(t.stage)}"></span>
    <span class="bd"><b>${esc(t.stage)}</b>${esc(t.msg)}</span></li>`).join("");

  const canRevert = isDrift && ["AWAITING_APPROVAL", "NOTIFIED", "DRY_RUN", "FAILED", "ESCALATED"].includes(i.status);
  const canAccept = isDrift && OPEN.has(i.status) && i.status !== "REMEDIATING";
  const confirm = state.confirm === i.id;
  const hint = i.status === "AWAITING_APPROVAL" ? "Policy says a human decides. Revert restores Git's value. Accept keeps the live value for 72h, and you must commit it to the template before then."
    : i.status === "ESCALATED" ? "The circuit breaker stopped automation because something keeps changing this back. Find and stop that process first, then revert."
    : i.status === "DEFERRED" ? "This resource belongs to a governed stack, so the drift loop is its single writer and AWS Config only records here."
    : i.status === "RESOLVED" ? "Closed. The timeline above is the audit trail." : "";

  $("#detail").innerHTML = `
    <div class="d-top"><span>${pill(i.status)} <span class="pill"><span class="mono">${esc(i.severity)}</span></span></span><button class="x" data-close aria-label="Close">✕</button></div>
    <h3 class="d-title">${esc(headline(i))}</h3>
    <p class="d-sub">${isDrift ? "Drift" : "Compliance"} on <span class="mono">${esc(resLabel(i))}</span> · ${ago(i.detected_at)}</p>
    ${i.why ? `<div class="why"><b>Why policy says ${esc(i.action)}</b>${esc(i.why)}</div>` : ""}
    ${diffs ? `<p class="sec">Declared vs live</p>${diffs}` : ""}
    <p class="sec">Timeline</p><ol class="tl">${tl}</ol>
    <dl class="meta">${meta.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v).replace(/\n/g, "<br>")}</dd>`).join("")}</dl>
    <div class="actions">
      ${canRevert ? `<button class="btn ${confirm ? "danger-confirm" : "orange"}" data-act="revert">${confirm ? "Confirm: revert to Git" : "Revert to Git"}</button>` : ""}
      ${canAccept ? `<button class="btn" data-act="accept">Accept & codify (72h)</button>` : ""}
      ${i.physical_id ? `<button class="btn ghost" data-act="exempt">Exempt 24h</button>` : ""}
      ${hint ? `<span class="hint">${esc(hint)}</span>` : ""}
    </div>`;
}

function openDetail(id) {
  state.selected = id; state.confirm = null;
  history.replaceState(null, "", `#/incident/${id}`);
  const i = state.incidents.find((x) => x.id === id);
  if (!i) return;
  renderDetail(i);
  $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false"); $("#scrim").hidden = false;
  render();
  $("#drawer").focus();
}
function closeDetail() {
  state.selected = null;
  history.replaceState(null, "", location.pathname);
  $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); $("#scrim").hidden = true;
  render();
}

// events
$("#rows").addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) openDetail(tr.dataset.id); });
$("#scrim").addEventListener("click", closeDetail);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && state.selected) closeDetail(); });
$("#filters").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  state.filter = b.dataset.f;
  document.querySelectorAll("#filters button").forEach((x) => x.classList.toggle("on", x === b));
  render();
});
$("#detail").addEventListener("click", async (e) => {
  if (e.target.closest("[data-close]")) return closeDetail();
  const b = e.target.closest("[data-act]"); if (!b) return;
  const i = state.incidents.find((x) => x.id === state.selected); if (!i) return;
  const act = b.dataset.act;
  if (act === "revert" && state.confirm !== i.id) { state.confirm = i.id; return renderDetail(i); }  // two-step confirm
  b.disabled = true;
  try {
    if (act === "exempt") {
      await api("/api/exempt", { method: "POST", body: JSON.stringify({ physical_id: i.physical_id, hours: 24, reason: "maintenance window" }) });
      toast(`Exempted ${i.physical_id} for 24h`);
    } else {
      await api(`/api/incidents/${encodeURIComponent(i.id)}/${act}`, { method: "POST", body: "{}" });
      toast(act === "revert" ? "Revert sent. Watch it verify." : "Accepted. Now codify it in Git.");
    }
    state.confirm = null;
    await refresh();
  } catch (err) { toast(err.message, true); b.disabled = false; }
});
$("#mode").addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b || b.classList.contains("on")) return;
  try { await api("/api/mode", { method: "POST", body: JSON.stringify({ mode: b.dataset.m }) }); toast(`Mode: ${b.dataset.m}`); refresh(); }
  catch (err) { toast(err.message, true); }
});
$("#scan").addEventListener("click", async () => {
  try { await api("/api/sweep", { method: "POST", body: "{}" }); toast("Full scan started. Results arrive as incidents."); }
  catch (err) { toast(err.message, true); }
});
$("#simulate").addEventListener("click", async () => {
  const r = await api("/api/simulate", { method: "POST", body: JSON.stringify({ scenario: "public-bucket" }) });
  await refresh(); openDetail(r.id);
});

setInterval(() => {
  const s = (Date.now() - state.lastOk) / 1000;
  $("#ago").textContent = state.lastOk ? (s < 6 ? "live" : `updated ${Math.round(s)}s ago`) : "connecting";
  document.querySelector(".live").classList.toggle("stale", s > 12);
}, 1000);
setInterval(refresh, 4000);
// Deep link (#/incident/<id>), used by the SNS email.
refresh().then(() => { const m = location.hash.match(/^#\/incident\/(.+)$/); if (m) openDetail(decodeURIComponent(m[1])); });
