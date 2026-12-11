# Postmortem: wallet-service bad release, 2026-06-02 (SEV1)

**Impact:** 40% of bets failed for 18 minutes.
**Root cause:** release v2.9.0 introduced a NullPointerException in the bonus wallet resolution path.
**What went well:** alert fired within 2 minutes of the deploy.
**What went wrong:** team spent 12 minutes debugging forward before rolling back.
**Lesson:** errors starting right after a deploy → roll back first, debug later.
