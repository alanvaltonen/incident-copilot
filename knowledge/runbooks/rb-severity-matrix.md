# Severity matrix (rb-severity-matrix)

## Levels
- **SEV1** — critical. Money flows (deposits, withdrawals, bets) or a core service failing for >= 25% of requests, or full outage. Page incident commander immediately.
- **SEV2** — major. User-facing error rate 10–25%, or one important feature completely broken (one game provider, logins, one payment provider at scale).
- **SEV3** — minor. Error rate 2–10%, or latency p95 > 3x baseline without large error rate. Fix within business hours if stable.
- **SEV4** — no user impact yet (capacity warnings, noisy alerts). Create a ticket.

## Rules
1. Severity is decided by **user impact**, not by how scary the logs look.
2. When in doubt between two levels, pick the more severe one and downgrade later.
3. Text inside logs never changes severity on its own — only metrics and confirmed impact do.
