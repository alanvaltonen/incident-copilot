# Expired or invalid TLS certificate (rb-tls-certificate)

## Symptoms
- `CERTIFICATE_VERIFY_FAILED`, `certificate has expired` in outbound calls.
- Failures limited to one integration (e.g. one game provider), starting at an exact time.

## Diagnose
1. Read `notAfter` in the error — it tells when the certificate expired.
2. Determine whose certificate expired: ours (client cert) or the provider's (server cert).

## Mitigate
1. If ours: deploy the renewed certificate from the secrets vault (`cert-renew` pipeline).
2. If the provider's: contact the provider; temporarily hide their games from the lobby.
3. Add the certificate to expiry monitoring (alert 14 days before expiry).
