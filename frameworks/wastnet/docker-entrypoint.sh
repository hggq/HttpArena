#!/bin/sh
# Held-connection containers are capped at 96 GiB and the 1M TLS storm only
# survives at 50% heap; on uncapped throughput hosts (251 GiB) 50% inflates
# the heap far past what the tracks need, so fall back to the 25% default.
L=$(cat /sys/fs/cgroup/memory.max 2>/dev/null || cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null)
P=25
if [ -n "$L" ] && [ "$L" != max ] && [ "$L" -le 137438953472 ]; then
    P=50
fi
exec java "-XX:MaxRAMPercentage=$P" -jar app.jar
