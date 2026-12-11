# Postmortem: LuckyForge certificate expiry, 2026-10-05 (SEV2)

**Impact:** all LuckyForge games failed to launch for 55 minutes (~17% of game launches).
**Root cause:** our client TLS certificate for the LuckyForge integration expired; it was not in expiry monitoring.
**What went well:** error message contained the exact `notAfter` time, so diagnosis took 5 minutes.
**What went wrong:** renewed certificate was stored in the wrong vault path; deployment took 40 minutes.
**Lesson:** add every integration certificate to expiry monitoring; document vault paths.
