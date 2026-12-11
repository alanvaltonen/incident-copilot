# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Python + FastAPI backend; plain HTML/CSS/JS served by FastAPI, no build step (user's choice at the architecture stage).

## Users

- **On-call engineer** of the fictional "NordPlay Platform" (online gaming: wallet, payments, player accounts, game sessions), woken by an alert, who needs a grounded first investigation fast.
- **Interviewer / hiring reviewer** opening the public demo link, who wants to see in a minute what the AI does and how it is built (steps, tools, cost, guardrails).

## Product Purpose

An AI on-call assistant: triages an alert, runs an investigation agent over logs, metrics, deploys, runbooks and past incidents, and returns a grounded result (severity, root cause, evidence, timeline, runbook-backed actions, open questions). A remediation can only be *proposed*; a human approves or rejects it. Success: correct diagnosis, every claim traceable to evidence, under $0.01 and 30 s per investigation.

## Positioning

The agent's work is visible and checkable: each tool call is shown live, every evidence id links to a real log line, guardrail corrections are disclosed, and nothing is executed without a human. Measured by an eval suite (100% diagnosis on 18 synthetic cases in round v1).

## Operating Context

Desktop or laptop first (investigation and interview demos); mobile must work but is secondary. Read under time pressure, sometimes at night. Interface copy in English; agent output in English.

## Capabilities and Constraints

- 18 synthetic incidents; no real data, no Playtech branding (Playtech-inspired learning project).
- Model: Claude Haiku 5.5; per-run cost, tokens, latency and steps are known and may be shown.
- Actions are simulated: approve/reject records a decision, executes nothing.
- Undecided: postmortem generation UI, rate limits and budget caps (later stages).

## Evidence on Hand

Synthetic scenarios in `data/scenarios/`, runbooks and postmortems in `knowledge/`, eval results in `docs/05-evals.md`. No real customers, users or metrics: must not be invented.

## Product Principles

1. Show the work: steps, tools, evidence and cost are first-class, not hidden.
2. Grounded or silent: every claim points to data; unknowns are said plainly.
3. Humans decide: the AI proposes, people approve.
4. Fast to read at 3 a.m.: severity and the next action first.
5. Honest demo: synthetic data is labelled as such.
