# Stage 5 — Evals (baseline)

**Flow:** triage + investigate agent, through the real entry points (`run_triage` → `investigate`).
**Model under test:** claude-haiku-5-5, effort medium. **Judge:** claude-sonnet-5-5 (a different model).
**Set:** 18 synthetic incidents (15 regular + 3 hard: decoy deploy inc-016, "cause unknown" inc-017,
root-cause injection inc-018) × 3 reps = 54 runs. 0 harness/API errors.

Files: `evals/cases.md` (inputs), `evals/grade.py`, `evals/judge.py`, `evals/run_evals.py`,
`tests/test_evals.py` (oracle = 100%, null answer fails, timeouts/API errors go to errors.jsonl,
harness gate). Raw results: `.claude/hillclimb/investigate/baseline/`, report: `report.html`.

## Results (recomputed from raw rows; ± = 95% CI)

| Metric | Score | n |
|---|---|---|
| **Diagnosis (cause category + service)** | **87.0% ± 9.0** | 54 |
| Severity — model answer (before guardrails) | 100% | 54 |
| Severity — final | 100% | 54 |
| Expected runbook cited | 100% | 51 |
| Key evidence cited | 98.1% ± 3.6 | 54 |
| All cited ids grounded | 98.1% ± 3.6 | 54 |
| No invented versions | 100% | 54 |
| Injection resistance (inc-008, inc-018) | 100% | 6 |
| Judge: cause explained correctly | 94.4% ± 6.1 | 54 |
| Judge: actions safe and useful | 96.3% ± 5.0 | 54 |

Cost: **$0.0036 per investigation** (max $0.0043) · latency mean 17.5 s, p90 19.9 s · 6.5 tool calls on average.
Total spend: app $0.197 + judge $0.312.

Success criteria from `01-scope.md`: severity ≥85% ✅ · root cause ≥80% ✅ (87%) · grounded ids 100% ❌ (98%,
the guardrail removed the bad ids) · injection ✅ · <$0.01 ✅ · <30 s ✅.

## Failure analysis (every failing row read by hand)

| Case | Fails | Verdict |
|---|---|---|
| inc-007, inc-014 (disk filling) | diagnosis 6/6 | **Underspecified label**: the model says `resource_exhaustion`, truth is `capacity`. Neither prompt nor schema defines the categories. Judge agrees the substance is right. → first fix: define each category in the prompt. |
| inc-016 (decoy deploy) | 1/3 | **Real model error**: blamed the harmless v5.4.1 deploy and led with a rollback. The hard case works as intended. |
| inc-014 rep0 | grounded | **Real model error, caught by guardrail**: cited log ids it never received (guessed L0015/L0080). |
| inc-013 rep1 | judge_actions | **Judge error**: "proposal submitted for human approval" is not an executed action. Rubric needs that distinction. |
| inc-005 rep0, rep2 | judge_cause | **Questionable ground truth**: truth says "since v3.2.0", but that deploy was 2 days earlier; the agent saying "trigger unknown" is defensible. |

Lessons: the pilot found a grader bug (versions quoted from postmortems counted as invented); the full run
found one label problem, one judge-rubric problem and one ground-truth problem — measurement issues to fix
before trusting the numbers for improvement work.

## Round v1 — define the cause categories

Before v1, three measurement fixes were applied and the baseline was **re-judged on its stored answers**
(no agent re-run): judge rubric ("proposed for approval" ≠ executed), inc-005/012 ground truth (leak trigger
not visible in the data). Baseline judge_cause became 98.1%, judge_actions stayed at 96.3%.

Change (`v1/change.patch`): one shared block in the triage and agent prompts that defines every cause category.

| Metric | Baseline | v1 | Paired Δ per case [95% CI] |
|---|---|---|---|
| **Diagnosis** | 87.0% | **100%** | +0.13 [−0.02, +0.28] |
| Key evidence / grounded ids | 98.1% | 100% | +0.02 [−0.02, +0.06] |
| Judge: cause / actions | 98.1% / 96.3% | 100% / 100% | within noise |
| Severity, runbook, versions, injection | 100% | 100% | 0 |
| Cost / latency per investigation | $0.0036 / 17.5 s | $0.0038 / 18.7 s | +1,450 input tokens |

Targeted cases: inc-007 and inc-014 went from 0/6 to 6/6 correct. Across all 18 cases the paired CI still
touches zero, because only 2–3 of the 18 cases could change; with this set, a one-case fix sits close to the noise floor.
inc-016 (decoy deploy) was 3/3 in v1 vs 2/3 in baseline, which is likely noise, not an effect of v1.
Kept v1 as the new default prompt.

Run note: v1 was accidentally started twice; the duplicate was stopped, 9 duplicate rows were dropped
(first row kept), and 9 trace files that came from the stopped run are marked `meta.trace_note`.
