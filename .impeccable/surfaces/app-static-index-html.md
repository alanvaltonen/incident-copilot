---
version: 1
slug: "app-static-index-html"
primary_target: "app/static/index.html"
related_targets: []
---

Scope: the single working screen of Incident Copilot (app/static/). Mode: Operate.
Audience: on-call engineer at night; interviewer opening the demo link. Task: pick an alert, run the investigation, read severity and next action first, check evidence, approve or reject the one proposed action. Constraints: English copy, desktop first, synthetic data labelled, standard web controls, system font stack (no font downloads).

## Direction contract

THESIS: The incident read as a field triage tag: severity is a perforated, colour-coded tear-off strip that is read before anything else. Refuses the dark neon ops dashboard of KPI tiles and glowing charts.
OWN-WORLD: White tag card stock on a cool grey bench, near-black bold grotesk print, dashed perforation rules, a punched grommet on the result tag. Triage colours do the jobs: SEV1 red, SEV2 yellow, SEV3 green, SEV4 slate; each always paired with its word (IMMEDIATE, URGENT, DELAYED, MINOR), never colour alone. Ink-black primary buttons.
STORY: The visitor sees which alerts are open, runs one, watches each agent step land in a step log, and gets one tag: severity, cause, evidence they can open, actions with runbook refs, and a pending action only a human can approve.
FIRST VIEWPORT: Top bar (name, "synthetic demo data", model). Left rail: 18 alerts, each with a severity stub (hollow dashed until triaged). Main: alert title, facts, error-rate chart with onset marked, deploys, primary "Investigate" button; below, step log then the result tag.
FORM: pick (my top grounded candidate, triage tag), seed:06ce137982dbc0d1. Raises: one fixed row grid for every step (botanical folio); state by word and shape, not hue alone (emission-line rail); few type sizes, rank by weight and case (timetable rack).
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
