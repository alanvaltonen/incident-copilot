# Errors after a deploy (rb-bad-deploy-rollback)

## Symptoms
- Error rate jumps within minutes after `starting <service> version=<v>`.
- New exception types that did not exist before the deploy, often mentioning the new build.

## Diagnose
1. Compare the error start time with `get_recent_deploys` for the service.
2. Confirm errors mention code paths changed in the release (stack traces with the new build id).

## Mitigate
1. **Roll back** to the previous version (requires human approval). Rollback is the default action — do not debug forward during a SEV1/SEV2.
2. Watch error rate for 5 minutes after rollback.
3. Freeze further deploys of the service until the fix is reviewed.
