# Stage 3 — Data, prompts and the first LLM integration (triage)

## What was built
- `generator/generate.py`: a deterministic generator of 15 incidents (7 failure types), each with a
  `ground_truth`. The model never sees the ground truth; only tests and evals read it.
- `knowledge/`: 8 runbooks and 4 past postmortems (used for RAG in the next stage).
- `app/triage.py`: triage in one `messages.parse()` call with the Pydantic schema `TriageResult`.
- `app/guardrails.py`: code checks *after* the model: do the `evidence` ids exist, is the severity no lower than
  the metrics require, no more than 4 next steps.
- `app/llm.py`: the single entry point for LLM calls: timeouts, retries, a `stop_reason` check, cost calculation,
  a trace record in `traces.jsonl`.

## Decisions and why
| Decision | Why |
|---|---|
| Generator without an LLM, fixed seed | evals must be reproducible: the same data on every run |
| The prompt gets all WARN/ERROR lines (≤ 40) plus the last 20 INFO lines | context engineering: 130 lines of "all good" waste tokens and distract the model; a test checks that the key evidence always makes it into the selection |
| Logs inside `<untrusted_log_data>`, `<` and `>` escaped | a log line cannot close the tag and pose as an instruction |
| Severity floor in code | even if the model gives in to an injection, code will not let the incident be downgraded |
| No `temperature` | Haiku 5.5 rejects it; the JSON schema provides the stability |

## Checks
- 11 tests (`pytest`), no API key and no cost: the generator is deterministic; ground truth is consistent; the
  evidence reaches the context; ground truth does not leak into the prompt; guardrails work; a model `refusal`
  is handled; the **real SDK** builds the right HTTP request (checked through a stubbed transport, which is how
  we found that SDK 2.x uses `httpx2`).
- Triage prompt size: ~2,000 tokens, about $0.0002 per call on Haiku 5.5.

## What changed later
The eval stage grew the set to 18 incidents (adding prompt-injection and hard cases) and added category
definitions to the prompt, which raised correct diagnoses from 87% to 100% ([05-evals](05-evals.md)).
