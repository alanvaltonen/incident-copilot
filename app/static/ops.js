// Ops page: today's monitoring from GET /api/stats. Plain script, textContent only.
const OPS_CFG = window.COPILOT_CONFIG ?? { apiBase: "" };
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) k === "class" ? (n.className = v) : n.setAttribute(k, v);
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) n.append(k instanceof Node ? k : String(k));
  return n;
};
const usd = (n, d = 4) => (n == null ? "–" : `$${n.toFixed(d)}`);
const pct = (n) => (n == null ? "–" : `${Math.round(n * 100)}%`);
const sec = (n) => (n == null ? "–" : `${n.toFixed(1)} s`);
const sum = (o) => Object.values(o ?? {}).reduce((a, b) => a + b, 0);

function tile(label, value, sub) {
  return el("div", { class: "ops-tile" }, el("dt", {}, label), el("dd", {}, el("b", {}, value), sub ? el("span", {}, sub) : null));
}

// Horizontal bar list; the bar length is the share of the largest value.
function bars(title, counts, order) {
  const entries = (order ?? Object.keys(counts ?? {})).filter((k) => counts?.[k]).map((k) => [k, counts[k]]);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  const list = el("ul", { class: "ops-bars" }, entries.length ? entries.map(([k, v]) => {
    const bar = el("i", { "aria-hidden": "true" });
    bar.style.width = `${(v / max) * 100}%`;
    if (/^SEV\d$/.test(k)) bar.dataset.sev = k;
    return el("li", {}, el("span", {}, k.replace(/_/g, " ")), el("span", { class: "ops-bar" }, bar), el("b", {}, v));
  }) : el("li", { class: "ops-empty" }, "none yet"));
  return el("section", { class: "block" }, el("h3", {}, title), list);
}

function render(s) {
  const runs = s.runs ?? {};
  const finished = (runs.completed ?? 0) + (runs.model_error ?? 0);
  const b = s.budget ?? {};
  const body = el("div", {},
    s.alerts?.length ? el("div", { class: "notice notice-err", role: "alert" },
      el("div", {}, el("strong", {}, "Alerts today: "), s.alerts.map((a) => `${a.rule.replace("_", " ")} (${a.detail})`).join(" · "))) : null,
    el("dl", { class: "ops-tiles sheet" },
      tile("Runs", runs.started ?? 0, `${runs.completed ?? 0} completed · ${runs.model_error ?? 0} failed · ${runs.aborted ?? 0} left early`),
      tile("Success rate", finished ? pct((runs.completed ?? 0) / finished) : "–", "of runs that reached an end"),
      tile("Latency", sec(s.latency_s?.p50), `p50 · p95 ${sec(s.latency_s?.p95)}`),
      tile("Spend today", usd(s.cost_usd, 3), `of $${(b.limit_usd ?? 0).toFixed(2)} budget · ${usd(s.cost_per_run_usd)} per run`),
      tile("Refused", sum(s.refused), Object.entries(s.refused ?? {}).map(([k, v]) => `${k.replace("_", " ")} ${v}`).join(" · ") || "none"),
      tile("Useful votes", pct(s.feedback?.helpful_share), `${s.feedback?.helpful ?? 0} useful · ${s.feedback?.not_helpful ?? 0} not`),
      tile("Low confidence", pct(s.low_confidence_share), "answers that admit uncertainty"),
      tile("Proposals", s.proposals?.made ?? 0, `${s.proposals?.approved ?? 0} approved · ${s.proposals?.rejected ?? 0} rejected`)),
    el("div", { class: "ops-grid" },
      bars("Severity", s.severity, ["SEV1", "SEV2", "SEV3", "SEV4"]),
      bars("Cause category", s.category),
      bars("Guardrails triggered", s.guardrails),
      el("section", { class: "block" }, el("h3", {}, "Prompt injection"),
        el("p", {}, `${s.suspicious_content ?? 0} run(s) flagged suspicious log content and ignored it.`))),
    el("section", { class: "sheet ops-recent" }, el("div", { class: "section-head" }, el("h2", {}, "Recent runs"),
      el("span", { class: "section-note" }, `last ${s.recent?.length ?? 0}`)),
      s.recent?.length ? el("table", { class: "ops-table" },
        el("thead", {}, el("tr", {}, ["Time (UTC)", "Incident", "Outcome", "Result", "Latency", "Cost"].map((t) => el("th", { scope: "col" }, t)))),
        el("tbody", {}, s.recent.map((r) => el("tr", {},
          el("td", {}, r.ts.slice(11, 19)), el("td", {}, el("a", { href: `../#${r.incident}` }, r.incident)),
          el("td", {}, r.outcome.replace("_", " ")),
          el("td", {}, r.severity ? `${r.severity} · ${r.category?.replace(/_/g, " ")} · ${r.confidence}` : "–"),
          el("td", {}, sec(r.latency_s)), el("td", {}, usd(r.cost_usd))))))
        : el("p", { class: "ops-empty" }, "No runs yet today. Run an investigation in the demo and come back.")));
  document.getElementById("ops-body").replaceChildren(body);
}

async function load() {
  const status = document.getElementById("ops-status");
  if (OPS_CFG.apiBase == null) {
    status.textContent = "No live API in this copy";
    document.getElementById("ops-body").replaceChildren(el("p", { class: "ops-empty" }, "The offline copy has no server to monitor."));
    return;
  }
  try {
    const res = await fetch(`${OPS_CFG.apiBase}/api/stats`, { cache: "no-store" });
    if (!res.ok) throw new Error(`server answered ${res.status}`);
    const s = await res.json();
    render(s);
    status.dataset.live = "ready";
    status.textContent = `Live · ${s.day} · updated ${new Date().toISOString().slice(11, 19)} UTC`;
  } catch (err) {
    status.dataset.live = "down";
    status.textContent = `API not reachable (${err.message}); a sleeping free server needs about a minute`;
  } finally {
    document.getElementById("ops").removeAttribute("aria-busy");
  }
}

load();
setInterval(load, 30000);
