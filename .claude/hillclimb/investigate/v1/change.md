# v1 — define the cause categories

**Target:** system prompt (`app/prompts.py`), triage and agent.
**Why:** in baseline, all 6 runs of the disk-filling cases (inc-007, inc-014) answered
`resource_exhaustion` where the truth is `capacity`; the categories were never defined, so
the model had to guess the boundary. The judge confirmed the substance was right.
**Change:** a shared `CAUSE_CATEGORIES` block with a one-line definition per category.
**Expect:** diagnosis on inc-007/inc-014 up to ~100%; no regression elsewhere (watch inc-003/011
db-pool = resource_exhaustion, which the new wording must not push to `capacity`).

Measurement fixes applied to baseline before this round (re-judged in place, no agent re-run):
judge rubric — "proposed for approval" is not "executed"; inc-005/012 ground truth — the leak
trigger is not visible in the data.
