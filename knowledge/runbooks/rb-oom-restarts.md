# Containers restarting with OOMKilled (rb-oom-restarts)

## Symptoms
- `OOMKilled` restarts, memory usage grows steadily between restarts (saw-tooth).
- Short error bursts during each restart.

## Diagnose
1. Check memory trend with `get_metrics <service> mem_pct` — linear growth means a leak.
2. Find when growth started and compare with deploys (a leak usually ships with a release).

## Mitigate
1. Short term: raise memory limit or schedule rolling restarts to buy time.
2. Roll back the release that introduced the leak if impact grows.
3. Capture a heap dump before the next restart for the developers.
