# Postmortem: player-account DB pool exhaustion, 2026-08-21 (SEV2)

**Impact:** 22% of logins failed for 27 minutes.
**Root cause:** a reporting query without an index ran on the primary database and held connections; the pool (50) was exhausted.
**What went well:** DBA killed the query quickly once identified.
**What went wrong:** service was restarted repeatedly; the pool kept filling up again.
**Lesson:** look for `slow query` warnings before pool errors; kill the query, add the index.
