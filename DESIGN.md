# Design — Incident Copilot

World: a field **triage tag**. White tag stock on a cool grey bench, near-black bold print,
dashed perforation rules, triage colours that always travel with their word.
Mode: Operate (a working tool). Source of truth for tokens: `app/static/styles.css` `:root`.

## Colour

| Token | Value | Job |
|---|---|---|
| `--bench` / `--bench-2` | #e4e6e3 / #d8dbd7 | page ground / alert rail |
| `--card` | #fbfbf8 | tag stock: every sheet |
| `--ink`, `--ink-2`, `--ink-3` | #16181b, #474c52, #62686f | print; secondary 8.6:1, tertiary 5.6:1 on card |
| `--rule`, `--perf` | #c9cdc8, #9aa09a | solid rules, dashed perforations |
| `--sev1` … `--sev4` | #d3262f, #f2c230, #2f8a4e, #59626b | severity only, always with the word Immediate / Urgent / Delayed / Minor |
| `--focus` | #1f5fd1 | keyboard focus ring |

Top bar is solid ink. No other accent colour; primary buttons are ink.

## Type

System UI stack (Segoe UI Variable on Windows), tabular numerals everywhere.
Sizes: 12 / 13 / 15 / 20 / 28 px. Rank by weight and uppercase tracking, not by size.
Monospace only for real data: tool names, tool inputs, log ids, runbook refs.

## Components

- **Severity stub** (alert rail): 44 px tear-off cell, hollow with dashed edge and "new" until triaged, then filled with the severity colour and its code.
- **Result tag**: full-width severity strip with a punched grommet and a dashed perforation, then cause, proposed action, recommended actions, evidence, timeline; side column for runbooks, past incidents, run stats, answer key.
- **Step log**: one fixed row grid (#, step, result) with tool name, stage and input; new rows flash once.
- **Proposal**: ink-bordered box, status as word + dot (pending / approved / rejected), Approve (green) and Reject (outline).
- Buttons: 40 px high, 4 px radius, ink border.

## Motion

160 ms state transitions; one signature moment: the severity colour tears in (clip-path) when triage lands, on the stub and on the result strip. Respects `prefers-reduced-motion`.

## Responsive

≤1240 px: result tag becomes one column. ≤900 px: rail stacks above the work area. ≤560 px: facts one per row, model name hidden.
