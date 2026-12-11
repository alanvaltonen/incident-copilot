"""Settings, read from environment variables (and a local .env file)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

MODEL = os.getenv("MODEL", "claude-haiku-5-5")
# Haiku 5.5 thinks adaptively; effort controls how much. Default is "medium".
# We set it explicitly and will compare levels in evals.
EFFORT = os.getenv("EFFORT", "medium")

# USD per 1M tokens for claude-haiku-5-5 (prompts <= 100K tokens / longer prompts).
# Source: claude-api skill, Nov 2026. Check the live pricing page before budgeting.
PRICE_PER_MTOK = {"input": 0.10, "output": 0.50}
PRICE_PER_MTOK_LONG = {"input": 0.50, "output": 2.50}
LONG_PROMPT_TOKENS = 100_000
# Other models we call (the eval judge). Same source as above.
OTHER_MODEL_PRICES = {"claude-sonnet-5-5": {"input": 2.00, "output": 10.00}}

REQUEST_TIMEOUT_S = 60
MAX_RETRIES = 2

DATA_DIR = ROOT / "data" / "scenarios"
KNOWLEDGE_DIR = ROOT / "knowledge"
TRACE_PATH = Path(os.getenv("TRACE_PATH", ROOT / "traces.jsonl"))

# How much log data triage sees (context engineering: small, relevant context).
TRIAGE_MAX_WARN_ERROR_LINES = 40
TRIAGE_MAX_INFO_LINES = 20

# --- Public demo protection (see app/limits.py) ---
DAILY_BUDGET_USD = float(os.getenv("DAILY_BUDGET_USD", "1.00"))
RUN_RESERVE_USD = float(os.getenv("RUN_RESERVE_USD", "0.02"))      # worst-case cost of one more run
RATE_LIMIT_RUNS = int(os.getenv("RATE_LIMIT_RUNS", "5"))           # per client IP ...
RATE_LIMIT_WINDOW_S = int(os.getenv("RATE_LIMIT_WINDOW_S", "600"))  # ... per 10 minutes
MAX_CONCURRENT_RUNS = int(os.getenv("MAX_CONCURRENT_RUNS", "2"))
# Behind a hosting proxy (Render, Fly) the client IP is in X-Forwarded-For. Only trust it there.
TRUST_PROXY = os.getenv("TRUST_PROXY", "0") == "1"
# Optional: if set, starting an investigation needs this code (share it with interviewers).
DEMO_ACCESS_CODE = os.getenv("DEMO_ACCESS_CODE", "")
SPEND_PATH = Path(os.getenv("SPEND_PATH", ROOT / "runtime" / "spend.json"))
# Other sites allowed to call this API from the browser, comma-separated
# (e.g. the GitHub Pages copy of the page: https://<user>.github.io). Empty = same origin only.
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
METRICS_PATH = Path(os.getenv("METRICS_PATH", ROOT / "runtime" / "metrics.json"))
