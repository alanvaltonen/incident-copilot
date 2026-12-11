# Postmortem: PayFast outage, 2026-03-14 (SEV2)

**Impact:** 14% of deposits failed for 41 minutes.
**Root cause:** PayFast (external PSP) had a regional outage; their status endpoint returned 503.
**What went well:** failover flag `psp_failover` moved card deposits to SwiftPay in 6 minutes once used.
**What went wrong:** on-call restarted payments-gateway twice first, which dropped in-flight payments.
**Lesson:** for `upstream timeout psp=...` check the PSP health first; never restart the gateway for provider outages.
