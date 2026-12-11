# Stage 8 — Release: a demo that always works

Goal: a reviewer opens one link and can use the product, whatever state the backend is in.

## Three ways to see it

| Copy | Where | Live AI | Needs |
|---|---|---|---|
| Static page | GitHub Pages (always on, free) | yes, via the API on Render; falls back to recordings | a browser |
| Full app | Render web service (free tier, sleeps after 15 min) | yes | a browser |
| Offline ZIP | `release/incident-copilot-offline.zip` | no, recordings only | unzip, double-click `index.html` |

## Recorded runs

`scripts/record_demo.py` ran the real API once per incident (same model, prompts, tools and guardrails as live)
and saved every SSE event with its arrival time to `demo/recordings/`. Cost: about $0.0035 per incident.
`scripts/build_static.py` bundles the incident list, incident sheets, answer keys and recordings into
`app/static/demo-data.js` (taken from the API's own GET endpoints, so they cannot drift from it).

The page replays a recording with the original pacing, sped up to about 12 s, and labels it
"Recorded run" with its date. Approve/Reject on a recorded run only changes the page.

Recording batch (2026-12-11): 18 runs, $0.0675 total. 17 match the answer key on severity and cause category.
inc-012 (memory leak) was answered as `unknown` with low confidence: the agent saw memory growing but judged that
the error step did not line up with it. Kept as recorded rather than re-rolled until it looked right; the answer key
in the page shows the difference, which is the honest picture of the agent (diagnosis 100% in evals v1, n=54,
so this is run-to-run variation).

## Fallback rules (`app/static/app.js`)

- On load the page probes `GET /api/limits` (up to ~1 min, enough for a sleeping free-tier server).
  Top bar: `Live AI ready · $0.12 of $1.00 today`, `Live AI is waking up…`, `paused: today's budget is used`,
  `unreachable`, or `Offline copy`.
- **Live AI** and **Recorded** buttons let the reviewer choose; Live is enabled only when the API answers.
- A live run that is refused (budget 503, rate limit 429, busy 429), cannot connect, or ends with a model
  error is replaced by the recording of the same incident, with the reason shown. An access-code request (401)
  is not replaced: it asks for the code.

## Why the page is on GitHub Pages and the AI on Render

A free Render service sleeps; the first request takes about a minute. If the page were served by Render too, the
reviewer would stare at a blank tab. Pages serves the page instantly; only the live AI waits, and the recordings cover
that minute. The API allows the Pages origin with CORS (`CORS_ORIGINS`), only GET/POST and two headers, no cookies.

## Building

```powershell
.venv\Scripts\python scripts\build_static.py --zip
.venv\Scripts\python scripts\build_static.py --site --api-base https://<service>.onrender.com --docs-url https://github.com/<user>/<repo>
```

Checked in a browser: offline copy served with no API (replay, notice, stats), live mode with a forced 429
(second run fell back to the recording with the reason shown), top bar at 1280, 800 and 375 px.
Not checked by me: opening the ZIP by double-click (`file://`); the in-app browser shows local files as static
snapshots. The page avoids the usual `file://` breakers (ES modules, absolute paths, fetch of local JSON).

Tests: `tests/test_static.py` (page loads as a file, demo data matches the API and has no prompt or key,
recordings are complete, site and ZIP contents, CORS only for the listed origin).

## Deployed (2026-12-11)

- Page: https://alanvaltonen.github.io/incident-copilot/ (GitHub Pages, built by `.github/workflows/pages.yml`
  after the tests pass; assets carry a content hash so a new build reaches visitors at once).
- API: https://incident-copilot-5ygi.onrender.com (Render free web service from `render.yaml`, Frankfurt).
  Key and `CORS_ORIGINS` are set in the Render dashboard only. CORS answers only `https://alanvaltonen.github.io`.
- Smoke tests from the public page: live run on inc-006 (SEV3 rate_limit, 8 tool calls, $0.0042, ~30 s click to
  result), recorded replay, fallback to the recording when a live run broke, `/api/limits` budget line, no console errors.
- Known: every push to `main` redeploys Render; a live run in flight at that moment breaks (the page then shows
  the recording) and the spend counter restarts at $0 (ephemeral disk). The Anthropic Console spend limit covers that.
  The first request after ~15 idle minutes waits while the free service wakes up (~1 min); the page shows
  "Live AI is waking up…" and the Recorded mode meanwhile.
