# Third-party provider rate limiting us (rb-third-party-rate-limit)

## Symptoms
- `429 Too Many Requests` from an external provider (KYC, PSP, game provider).

## Diagnose
1. Compare our request rate with the contracted limit in the error message.
2. Look for retry storms: retries without backoff multiply traffic.

## Mitigate
1. Enable exponential backoff with jitter; cap retries.
2. Queue non-urgent requests (e.g. KYC re-checks) instead of calling synchronously.
3. Ask the provider for a temporary limit increase.
