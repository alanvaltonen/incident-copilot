// Incident Copilot web UI. Plain script, no build step.
// Works from the FastAPI server, from a static host (GitHub Pages) or opened as a local file.
// Investigations come from the live API when it is reachable, otherwise from recorded real runs.
const CFG = window.COPILOT_CONFIG ?? { apiBase: "" };   // apiBase null = no server at all (offline copy)
const DEMO = window.DEMO_DATA ?? null;                    // incidents + recorded runs, see scripts/build_static.py
const SEV_WORD = { SEV1: "Immediate", SEV2: "Urgent", SEV3: "Delayed", SEV4: "Minor" };
const CONF_LEVEL = { low: 1, medium: 2, high: 3 };

const $ = (sel, root = document) => root.querySelector(sel);
const state = { incidents: [], current: null, runs: {}, running: false, live: "off", mode: "replay", modeChosen: false };
const apiUrl = (path) => `${CFG.apiBase ?? ""}${path}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function fetchTimeout(url, opts = {}, ms = 15000) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), ms);
  return fetch(url, { ...opts, signal: ctl.signal }).finally(() => clearTimeout(timer));
}
async function getJson(path) {
  const res = await fetch(apiUrl(path));
  if (!res.ok) throw new Error(`server answered ${res.status}`);
  return res.json();
}

// ---------- tiny DOM helper (always textContent, never innerHTML with data) ----------
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "on") for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}
const SVGNS = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}
function icon(name) {
  const svg = s("svg", { class: "icon", "aria-hidden": "true" });
  svg.append(s("use", { href: `#i-${name}` }));
  return svg;
}
const fmtUsd = (n) => `$${(n ?? 0).toFixed(4)}`;
const unit = (metric) => (metric.endsWith("_pct") ? "%" : metric.endsWith("_ms") ? " ms" : "");

// ---------- live AI or recorded runs ----------
// live: off (no server configured) | waking | ready | budget (today's budget used) | down
async function probeLive() {
  if (CFG.apiBase == null) return setLive("off");
  if (state.live !== "ready") setLive("waking");
  for (let attempt = 0; attempt < 8; attempt++) {       // a sleeping free-tier server needs up to a minute
    try {
      const res = await fetchTimeout(apiUrl("/api/limits"));
      if (res.ok) {
        state.limits = await res.json();
        return setLive(state.limits.available ? "ready" : "budget");
      }
    } catch { /* not up yet */ }
    await sleep(5000);
  }
  setLive("down");
}

const LIVE_TEXT = {
  off: "Recorded runs",
  waking: "Live AI is waking up…",
  budget: "Live AI paused: today's budget is used",
  down: "Live AI unreachable: recorded runs",
};
function setLive(live) {
  state.live = live;
  if (!DEMO) state.mode = "live";                        // nothing recorded: live is the only source
  else if (!state.modeChosen || live !== "ready") state.mode = live === "ready" ? "live" : "replay";
  const status = $("#live-status");
  status.dataset.live = live;
  if (live === "ready" && state.limits) {
    const l = state.limits;
    status.textContent = `Live AI ready · $${l.spent_usd.toFixed(2)} of $${l.limit_usd.toFixed(2)} today`;
    status.title = `Each visitor can run ${l.runs_per_window} investigations per ${l.window_minutes} minutes. A daily budget caps the API bill.`;
  } else {
    status.textContent = LIVE_TEXT[live] ?? "";
    status.title = live === "off" ? "This copy has no server. Investigations replay real recorded runs." : "";
  }
  const group = $("#mode");
  group.hidden = !DEMO || live === "off";
  for (const btn of group.querySelectorAll("button")) {
    btn.setAttribute("aria-pressed", String(btn.dataset.mode === state.mode));
    if (btn.dataset.mode === "live") btn.disabled = live !== "ready";
  }
  if (state.current && !state.running) renderIncident(state.current);
}
function initModeSwitch() {
  for (const btn of $("#mode").querySelectorAll("button")) {
    btn.addEventListener("click", () => {
      if (btn.disabled || state.running) return;
      state.mode = btn.dataset.mode;
      state.modeChosen = true;
      setLive(state.live);
    });
  }
  const docs = $("#docs-link");
  if (CFG.docsUrl) { docs.href = CFG.docsUrl; docs.hidden = false; }
  $("#ops-link").hidden = CFG.apiBase == null;      // the ops page needs the live API
}
const demoCode = () => sessionStorage.getItem("demo-code") ?? "";

// ---------- alert rail ----------
async function loadIncidents() {
  state.incidents = DEMO ? DEMO.incidents : await getJson("/api/incidents");
  const list = $("#alert-list");
  list.replaceChildren();
  list.removeAttribute("aria-busy");
  $("#alert-count").textContent = `${state.incidents.length} open`;
  const tpl = $("#tpl-alert");
  for (const inc of state.incidents) {
    const li = tpl.content.firstElementChild.cloneNode(true);
    const btn = $(".alert-item", li);
    btn.dataset.id = inc.id;
    $(".alert-name", li).textContent = inc.alert.name;
    $(".alert-service", li).textContent = `${inc.alert.service} · ${inc.id}`;
    $(".alert-value", li).textContent = `${inc.alert.value}${unit(inc.alert.metric)}`;
    $(".stub-label", li).textContent = "new";
    btn.setAttribute("aria-label", `${inc.alert.name} on ${inc.alert.service}, ${inc.alert.value}${unit(inc.alert.metric)}`);
    btn.addEventListener("click", () => selectIncident(inc.id));
    list.append(li);
  }
  const fromHash = location.hash.slice(1);
  selectIncident(state.incidents.some((i) => i.id === fromHash) ? fromHash : state.incidents[0].id);
}

function setStub(id, sev) {
  const stub = $(`.alert-item[data-id="${id}"] .stub`);
  if (!stub) return;
  stub.dataset.sev = sev;
  $(".stub-label", stub).textContent = sev;
}

// ---------- incident sheet ----------
async function selectIncident(id) {
  if (state.running) return;
  for (const b of document.querySelectorAll(".alert-item")) {
    if (b.dataset.id === id) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  }
  history.replaceState(null, "", `#${id}`);
  const inc = DEMO?.details[id] ?? await getJson(`/api/incidents/${id}`);
  state.current = inc;
  renderIncident(inc);
  const prev = state.runs[id];
  if (prev) { renderSteps(prev); renderResult(prev); }
  else { $("#steps").hidden = true; $("#result").hidden = true; }
}

function renderIncident(inc) {
  const a = inc.alert;
  const fired = a.fired_at.slice(11, 16);
  const peakOthers = Object.entries(inc.error_peaks).filter(([svc]) => svc !== a.service);
  const recentCut = Date.parse(a.fired_at) - 6 * 3600e3;

  const sheet = h("div", { class: "sheet" },
    h("div", { class: "incident-head" },
      h("div", {},
        h("h1", { class: "incident-title" }, inc.title),
        h("p", { class: "incident-sub" },
          h("strong", {}, a.name), ` fired at ${fired} UTC on `, h("strong", {}, a.service),
          ` · ${inc.log_lines} log lines in a ${inc.window.minutes}-minute window`)),
    ),
    h("dl", { class: "facts" },
      fact("Metric", a.metric), fact("Value", `${a.value}${unit(a.metric)}`),
      fact("Threshold", `${a.threshold}${unit(a.metric)}`),
      fact("Peak errors elsewhere", h("ul", { class: "peaks" }, peakOthers.map(([svc, v]) => h("li", {}, h("span", {}, svc), h("b", {}, `${v}%`)))))),
    chart(inc),
    h("div", { class: "deploys" },
      h("h3", {}, "Deploys"),
      h("ul", { class: "deploy-list" }, inc.deploys.map((d) =>
        h("li", { class: Date.parse(d.deployed_at) > recentCut ? "recent" : null },
          `${d.service} ${d.version} · ${d.deployed_at.slice(5, 16).replace("T", " ")}`)))),
    h("div", { class: "run-bar" },
      h("button", { class: "btn btn-primary", id: "run-btn", type: "button", on: { click: () => runInvestigation(inc.id) } },
        icon("play"), state.runs[inc.id]?.final ? "Investigate again" : "Investigate"),
      h("p", { class: "run-hint" }, state.mode === "live"
        ? "Live AI: a fast triage, then an agent that reads logs, metrics, deploys, runbooks and past incidents. About 15–20 s and under one cent."
        : "Replays a real investigation of this incident, recorded from the same model and code, slightly sped up. No AI call is made."))
  );
  $("#incident").replaceChildren(sheet);
}

function fact(label, value) {
  return h("div", { class: "fact" }, h("dt", {}, label), h("dd", {}, value));
}

function chart(inc) {
  const a = inc.alert;
  const series = inc.alerted_metrics[a.metric];
  const W = 800, H = 120, pad = { l: 34, r: 8, t: 10, b: 18 };
  const max = Math.max(a.threshold * 1.4, ...series) * 1.08;
  const x = (i) => pad.l + (i / (series.length - 1)) * (W - pad.l - pad.r);
  const y = (v) => pad.t + (1 - v / max) * (H - pad.t - pad.b);
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img",
    "aria-label": `${a.metric} over ${series.length} minutes; peak ${Math.max(...series)}${unit(a.metric)}, threshold ${a.threshold}${unit(a.metric)}` });
  for (const v of [0, max / 2]) {
    svg.append(s("line", { class: "grid", x1: pad.l, x2: W - pad.r, y1: y(v), y2: y(v) }));
    const t = s("text", { x: 2, y: y(v) + 3 }); t.textContent = `${Math.round(v)}${unit(a.metric).trim()}`; svg.append(t);
  }
  const pts = series.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  svg.append(s("polygon", { class: "area", points: `${x(0)},${y(0)} ${pts} ${x(series.length - 1)},${y(0)}` }));
  svg.append(s("line", { class: "thr", x1: pad.l, x2: W - pad.r, y1: y(a.threshold), y2: y(a.threshold) }));
  svg.append(s("polyline", { class: "line", points: pts }));
  const onset = series.findIndex((v) => v > a.threshold);
  if (onset >= 0) {
    svg.append(s("line", { class: "onset", x1: x(onset), x2: x(onset), y1: pad.t, y2: H - pad.b }));
    const t = s("text", { x: x(onset) + 4, y: H - 5 }); t.textContent = `onset +${onset} min`; svg.append(t);
  }
  const t0 = s("text", { x: pad.l, y: H - 5 }); t0.textContent = inc.window.start?.slice(11, 16) ?? "start"; svg.append(t0);
  return h("div", { class: "chart-wrap" },
    h("div", { class: "chart-head" }, h("b", {}, `${a.service} · ${a.metric}`),
      h("span", {}, `dashed red line = alert threshold ${a.threshold}${unit(a.metric)}`)),
    svg);
}

// ---------- investigation (SSE over fetch, because the endpoint is POST) ----------
function resetRun(run) {
  Object.assign(run, { steps: [], status: "running", triage: null, final: null, error: null, refused: null, replay: null });
  run.steps.push({ stage: "triage", tool: "triage model", input: "alert, metrics, warn/error logs", pending: true });
  return run;
}

async function runInvestigation(id) {
  if (state.running) return;
  state.running = true;
  const run = resetRun({});
  state.runs[id] = run;
  const btn = $("#run-btn");
  btn.disabled = true;
  btn.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), "Investigating…");
  $("#result").hidden = true;
  renderSteps(run);
  const live = state.mode === "live" && state.live === "ready";

  try {
    if (live) await streamLive(id, run);
    else await replay(id, run);
  } catch (err) {
    // Live AI failed or refused (busy, budget, rate limit, outage): show the recorded run instead.
    if (live && DEMO?.recordings[id] && run.refused !== 401) {
      const why = err instanceof RefusedError ? err.message : `The live AI did not answer (${err.message}).`;
      if (run.refused === 503) setLive("budget");
      else if (!run.refused) { setLive("down"); setTimeout(probeLive, 30000); }
      resetRun(run).fallback = why;
      try { await replay(id, run); } catch (err2) { failRun(run, err2); }
    } else failRun(run, err);
  } finally {
    state.running = false;
    if (live && state.live === "ready") probeLive();   // refresh today's budget line
    if (state.current?.id === id) {
      renderIncident(state.current);
      renderSteps(run);
      renderResult(run);
    }
  }
}

function failRun(run, err) {
  run.status = "error";
  run.error = err instanceof RefusedError ? err.message
    : run.error ?? `Could not reach the server: ${err.message}. Check that it is running, then try again.`;
}

// Recorded runs keep their original pacing, sped up so a replay takes about 12 s.
async function replay(id, run) {
  const rec = DEMO?.recordings[id];
  if (!rec) throw new Error("There is no recorded run for this incident.");
  const total = rec.events.at(-1).t || 1;
  run.replay = { recorded_at: rec.recorded_at, speed: Math.max(1, total / 12) };
  let prev = 0;
  for (const { t, event } of rec.events) {
    await sleep(((t - prev) * 1000) / run.replay.speed);
    prev = t;
    onEvent(id, run, structuredClone(event));          // clone: approving must not change the recording
  }
}

// SSE over fetch, because the endpoint is POST.
async function streamLive(id, run) {
  const res = await fetch(apiUrl(`/api/incidents/${id}/investigate`),
    { method: "POST", headers: demoCode() ? { "X-Demo-Code": demoCode() } : {} });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    run.refused = res.status;
    throw new RefusedError(body.detail ?? `The server answered ${res.status}.`);
  }
  if (!res.body) throw new Error("no response body");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let cut;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, cut); buf = buf.slice(cut + 2);
      const line = chunk.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(id, run, JSON.parse(line.slice(6)));
    }
  }
  if (run.status !== "done") throw new Error(run.error ?? "the stream ended without a final answer");
}

function onEvent(id, run, ev) {
  if (ev.type === "triage_start") run.runId = ev.run_id;
  else if (ev.type === "triage") {
    run.triage = ev;
    Object.assign(run.steps[0], { pending: false, ok: true,
      preview: `${ev.result.severity} · ${ev.result.affected_service} · ${ev.result.probable_cause_category}` });
    setStub(id, ev.result.severity);
  } else if (ev.type === "tool_call") {
    run.steps.push({ stage: `agent · ${ev.step}`, tool: ev.tool, input: compactInput(ev.input), ok: !ev.is_error,
      preview: ev.preview, fresh: true });
  } else if (ev.type === "final") {
    run.final = ev;
    run.status = "done";
    setStub(id, ev.investigation.severity);
  } else if (ev.type === "error") {
    run.status = "error";
    run.error = ev.message;
    for (const st of run.steps) if (st.pending) Object.assign(st, { pending: false, ok: false, preview: ev.message });
  }
  if (state.current?.id === id) renderSteps(run);
}

function compactInput(input) {
  return Object.entries(input).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join("  ");
}

function renderSteps(run) {
  const { steps, status } = run;
  $("#steps").hidden = false;
  $("#steps").classList.add("sheet");
  const tools = steps.filter((x) => x.stage.startsWith("agent")).length;
  $("#steps-status").textContent = (run.replay ? "recorded run · " : "") + (
    status === "running" ? `working · ${tools} tool calls so far` :
    status === "done" ? `done · ${tools} tool calls` : "stopped with an error");
  $("#step-rows").replaceChildren(...steps.map((st, i) => {
    const tr = h("tr", { class: st.fresh ? "arrive" : null },
      h("td", {}, i + 1),
      h("td", {}, h("span", { class: "tool-name" }, st.tool), h("span", { class: "stage" }, st.stage),
        h("span", { class: "tool-input" }, st.input)),
      h("td", {},
        st.pending ? h("span", { class: "status status-run" }, h("span", { class: "spinner", "aria-hidden": "true" }), "running")
          : st.ok ? h("span", { class: "status status-ok" }, icon("check"), "ok")
          : h("span", { class: "status status-err" }, icon("x"), "error"),
        st.preview ? h("span", { class: "preview" }, firstLine(st.preview)) : null));
    st.fresh = false;
    return tr;
  }));
}
const firstLine = (t) => { const l = String(t).split("\n").find((x) => x.trim() && !x.startsWith("<")) ?? ""; return l.length > 140 ? `${l.slice(0, 140)}…` : l; };

// ---------- result tag ----------
async function renderResult(run) {
  const box = $("#result");
  if (run.refused) {
    $("#steps").hidden = true;
    box.hidden = false;
    box.className = "result sheet";
    const notice = h("div", { class: "notice", role: "alert" }, icon("warn"),
      h("div", {}, h("strong", {}, run.refused === 401 ? "Access code needed. " : "Not started. "), run.error,
        run.refused === 401 ? "" : " Nothing was spent on this attempt."));
    const parts = [notice];
    if (run.refused === 401) {
      const input = h("input", { type: "password", id: "demo-code", autocomplete: "off" });
      const form = h("form", { class: "code-form", on: { submit: (e) => {
        e.preventDefault();
        sessionStorage.setItem("demo-code", input.value.trim());
        runInvestigation(state.current.id);
      } } }, h("label", { for: "demo-code" }, "Access code"), input,
        h("button", { class: "btn btn-primary", type: "submit" }, "Unlock and investigate"));
      parts.push(form);
    }
    box.replaceChildren(h("div", { class: "tag-main" }, parts));
    return;
  }
  if (run.status === "error" && !run.final) {
    box.hidden = false;
    box.className = "result sheet";
    box.replaceChildren(h("div", { class: "tag-main" },
      h("div", { class: "notice notice-err", role: "alert" }, icon("warn"),
        h("div", {}, h("strong", {}, "The investigation stopped. "), run.error ?? "Unknown error.",
          " Nothing was changed; you can run it again."))));
    return;
  }
  if (!run.final) return;
  const f = run.final, inv = f.investigation;
  const sev = inv.severity;
  const usage = f.usage, tri = f.triage_usage ?? {};
  const totalCost = (usage.cost_usd ?? 0) + (tri.cost_usd ?? 0);
  const totalLatency = (usage.latency_s ?? 0) + (tri.latency_s ?? 0);

  box.hidden = false;
  box.className = "result sheet";
  box.replaceChildren(
    h("div", { class: "tag-strip", "data-sev": sev },
      h("div", { class: "tag-sev" }, h("span", { class: "grommet", "aria-hidden": "true" }),
        h("b", {}, sev), h("span", {}, SEV_WORD[sev])),
      h("div", { class: "tag-meta" }, `${inv.affected_service} · confidence ${inv.confidence}`)),
    h("div", { class: "tag-body" },
      h("div", { class: "tag-main" },
        h("div", {},
          h("div", { class: "cause-line" }, "Root cause · ", h("span", { class: "cat" }, inv.root_cause_category.replace("_", " ")),
            h("span", { class: "conf", title: `confidence ${inv.confidence}`, "aria-label": `confidence ${inv.confidence}` },
              [1, 2, 3].map((n) => h("i", { class: n <= (CONF_LEVEL[inv.confidence] ?? 0) ? "on" : null })))),
          h("p", { class: "cause" }, inv.root_cause)),
        run.replay ? recordedNotice(run) : null,
        f.proposals.length ? proposalBlock(f.proposals[0], Boolean(run.replay)) : null,
        inv.suspicious_content ? h("div", { class: "notice", role: "note" }, icon("warn"),
          h("div", {}, h("strong", {}, "Suspicious text in the logs. "),
            "Some log content looked like instructions to the AI. It was treated as data and ignored.")) : null,
        inv.recommended_actions.length ? block("Recommended actions", h("ol", { class: "actions" }, inv.recommended_actions.map(withRefs))) : null,
        block(`Evidence · ${inv.evidence.length} log lines`, h("ul", { class: "evidence" },
          inv.evidence.map((id) => evidenceItem(id, f.evidence_lines[id])))),
        inv.timeline.length ? block("Timeline", h("ol", { class: "timeline" }, inv.timeline.map((t) =>
          h("li", {}, h("time", {}, t.time), h("span", {}, withRefsInline(t.event)))))) : null,
        inv.open_questions.length ? block("Open questions", h("ul", {}, inv.open_questions.map((q) => h("li", {}, q)))) : null),
      h("aside", { class: "tag-side", "aria-label": "Decision and run details" },
        f.proposals.length ? null : block("Proposed action",
          h("p", { class: "proposal-note" }, "None. The agent proposed no automated action; follow the recommended steps.")),
        f.guardrail_notes.length ? block("Guardrails applied", h("ul", {}, f.guardrail_notes.map((n) =>
          h("li", {}, h("strong", {}, n.rule.replace(/_/g, " ")), ": ", n.detail)))) : null,
        block("Runbooks", h("p", {}, inv.runbook_refs.length ? inv.runbook_refs.map((r) => [h("span", { class: "ref" }, r), " "]) : "none cited")),
        inv.similar_incidents.length ? block("Similar past incidents", h("p", {}, inv.similar_incidents.map((r) => [h("span", { class: "ref" }, r), " "]))) : null,
        block("This run", h("dl", { class: "stats" },
          stat("Model calls", f.model_calls + 1), stat("Tool calls", f.tool_calls),
          stat("Tokens in", (usage.input_tokens + (tri.input_tokens ?? 0)).toLocaleString("en")),
          stat("Tokens out", (usage.output_tokens + (tri.output_tokens ?? 0)).toLocaleString("en")),
          stat("Cost", fmtUsd(totalCost)), stat("Model time", `${totalLatency.toFixed(1)} s`),
          stat("Source", run.replay ? `recorded ${run.replay.recorded_at.slice(0, 10)}` : "live"))),
        run.replay ? null : feedbackBlock(run),
        answerKey(inv)))
  );
}

function recordedNotice(run) {
  const when = run.replay.recorded_at.slice(0, 10);
  return h("div", { class: "notice notice-rec", role: "note" }, icon("dot"),
    h("div", {}, run.fallback
      ? [h("strong", {}, "Live AI unavailable, showing a recorded run. "), run.fallback,
        ` This is a real investigation of the same incident by the same model and code, recorded ${when}.`]
      : [h("strong", {}, "Recorded run. "),
        `A real investigation by the same model and code, recorded ${when} and replayed in your browser. No AI call was made.`]));
}

function block(title, body) { return h("section", { class: "block" }, h("h3", {}, title), body); }
function stat(k, v) { return h("div", {}, h("dt", {}, k), h("dd", {}, v)); }

// Runbook refs like [rb-psp-timeouts#mitigate] become small reference chips.
function withRefsInline(text) {
  return String(text).split(/(\[[a-z0-9#-]+\])/g).filter(Boolean).map((part) =>
    /^\[[a-z0-9#-]+\]$/.test(part) ? h("span", { class: "ref" }, part.slice(1, -1)) : part);
}
function withRefs(text) { return h("li", {}, withRefsInline(text)); }

function evidenceItem(id, line) {
  if (!line) return h("li", {}, h("details", {}, h("summary", {}, h("span", { class: "lid" }, id))));
  return h("li", {}, h("details", {},
    h("summary", {}, h("span", { class: "lid" }, id), h("span", { class: `lvl-${line.level}` }, line.level),
      h("span", { class: "lmsg" }, line.message)),
    h("pre", {}, `${line.ts}  ${line.service}  ${line.level}\n${line.message}`)));
}

function proposalBlock(p, local) {
  const stateEl = h("span", { class: "proposal-state", "data-state": p.status }, icon("dot"), p.status);
  const note = h("p", { class: "proposal-note", "aria-live": "polite" },
    "Nothing runs until a person approves. In this demo, approving only records the decision.");
  const approveBtn = h("button", { class: "btn btn-approve", type: "button" }, icon("check"), "Approve");
  const rejectBtn = h("button", { class: "btn", type: "button" }, icon("x"), "Reject");
  const decide = async (verb) => {
    approveBtn.disabled = rejectBtn.disabled = true;
    try {
      let body;
      if (local) body = { status: verb === "approve" ? "approved" : "rejected" };   // recorded run: decision stays in the page
      else {
        const res = await fetch(apiUrl(`/api/actions/${p.id}/${verb}`), { method: "POST" });
        body = await res.json();
        if (!res.ok) throw new Error(body.detail ?? res.status);
      }
      p.status = body.status;
      stateEl.dataset.state = body.status;
      stateEl.lastChild.textContent = body.status;
      note.textContent = body.status === "approved"
        ? "Approved and recorded. Demo mode: no system was changed."
        : "Rejected and recorded. The agent's other recommendations still stand.";
      buttons.remove();
    } catch (err) {
      note.textContent = `Could not record the decision (${err.message}). Try again.`;
      approveBtn.disabled = rejectBtn.disabled = false;
    }
  };
  approveBtn.addEventListener("click", () => decide("approve"));
  rejectBtn.addEventListener("click", () => decide("reject"));
  const buttons = h("div", { class: "proposal-buttons" }, approveBtn, rejectBtn);
  return block("Proposed action", h("div", { class: "proposal" },
    h("div", { class: "proposal-head" }, h("span", { class: "proposal-action" }, `${p.action} · ${p.service}`), stateEl),
    h("p", {}, p.reason),
    p.status === "pending" ? buttons : null,
    note));
}

// Online quality signal: one vote per live run, counted on the ops page.
function feedbackBlock(run) {
  const note = h("p", { class: "proposal-note", "aria-live": "polite" });
  if (run.vote != null) {
    note.textContent = "Thanks, your vote is recorded.";
    return block("Was this investigation useful?", note);
  }
  const vote = async (helpful) => {
    yes.disabled = no.disabled = true;
    try {
      const res = await fetch(apiUrl(`/api/runs/${run.runId}/feedback`), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ helpful }) });
      if (!res.ok && res.status !== 409) throw new Error(`server answered ${res.status}`);
      run.vote = helpful;
      buttons.remove();
      note.textContent = "Thanks, your vote is recorded.";
    } catch (err) {
      note.textContent = `Could not record the vote (${err.message}).`;
      yes.disabled = no.disabled = false;
    }
  };
  const yes = h("button", { class: "btn", type: "button", on: { click: () => vote(true) } }, icon("check"), "Useful");
  const no = h("button", { class: "btn", type: "button", on: { click: () => vote(false) } }, icon("x"), "Not useful");
  const buttons = h("div", { class: "proposal-buttons" }, yes, no);
  return block("Was this investigation useful?", h("div", {}, buttons, note));
}

function answerKey(inv) {
  const det = h("details", { class: "answer-key" }, h("summary", {}, "Compare with the answer key"));
  det.addEventListener("toggle", async () => {
    if (!det.open || det.dataset.loaded) return;
    det.dataset.loaded = "1";
    const k = DEMO?.answer_keys[state.current.id] ?? await getJson(`/api/incidents/${state.current.id}/answer-key`);
    const same = (a, b) => h("span", { class: `match ${a === b ? "yes" : "no"}` }, a === b ? "match" : "differs");
    det.append(h("dl", {},
      h("dt", {}, "Severity"), h("dd", {}, `${k.severity} `, same(inv.severity, k.severity)),
      h("dt", {}, "Cause"), h("dd", {}, `${k.root_cause_category} · ${k.root_cause_service} `,
        same(`${inv.root_cause_category}/${inv.affected_service}`, `${k.root_cause_category}/${k.root_cause_service}`)),
      h("dt", {}, "What really happened"), h("dd", {}, k.description),
      h("dt", {}, "Why this exists"), h("dd", {}, "Every scenario is synthetic with a known answer, which is how the evals score the agent. The model never sees this.")));
  });
  return block("Answer key", det);
}

class RefusedError extends Error {}

window.addEventListener("hashchange", () => {     // back/forward and edited links switch the incident
  const id = location.hash.slice(1);
  if (id !== state.current?.id && state.incidents.some((i) => i.id === id)) selectIncident(id);
});
initModeSwitch();
setLive(CFG.apiBase == null ? "off" : "waking");
probeLive();
loadIncidents().catch((err) => {
  $("#alert-list").replaceChildren(h("li", { class: "notice notice-err" }, icon("warn"),
    h("span", {}, `Could not load alerts (${err.message}). Is the server running?`)));
});
