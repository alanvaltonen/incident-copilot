# Disk usage high (rb-disk-capacity)

## Symptoms
- `DiskUsageHigh` alert, volume above 85%. Usually no user impact yet.

## Diagnose
1. Check which directory grows (logs are the usual suspect).
2. Look for `logrotate` errors — a broken rotation config lets logs grow forever.

## Mitigate
1. Fix the logrotate config and run rotation manually.
2. Delete or archive old rotated logs.
3. Create a ticket (SEV4) — no paging needed unless usage passes 95%.
