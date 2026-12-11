# Database connection pool exhausted (rb-db-pool-exhaustion)

## Symptoms
- `could not acquire DB connection from pool` errors, `active=N/N` with many waiting requests.
- Latency p95 rises sharply before errors appear.

## Diagnose
1. Look for `slow query` warnings shortly before the pool filled up — a slow query holding connections is the usual root cause.
2. Check whether the slow query is new (recent deploy) or caused by data growth / missing index.

## Mitigate
1. Kill the long-running queries on the database (DBA on call).
2. Temporarily raise pool size only if the database has spare capacity.
3. Add the missing index or disable the feature that runs the query.

## Do not
- Do not restart the service in a loop: connections are released, then exhausted again.
