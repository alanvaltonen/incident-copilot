# Payment provider (PSP) timeouts (rb-psp-timeouts)

## Symptoms
- `upstream timeout psp=<name>` errors in payments-gateway, latency p95 near the 5000 ms timeout.
- Circuit breaker for the PSP opens; deposits stay pending in wallet-service.

## Diagnose
1. Check whether errors are limited to one PSP (`search_logs payments-gateway "psp="`).
2. Check recent deploys of payments-gateway. No deploy in the last hour points to the provider.
3. Check the PSP health check / status endpoint (503 = provider-side outage).

## Mitigate
1. Switch traffic for affected payment methods to the backup PSP (feature flag `psp_failover`).
2. Post a status update to operators if deposits are affected for > 10 minutes.
3. Open a ticket with the PSP and attach failing transaction ids.

## Do not
- Do not restart payments-gateway: it does not help with a provider outage and drops in-flight payments.
