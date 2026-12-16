# scripts/lib/hosts/gpu51.sh — host profile for the ComputeImmortal GPU box
# (gpu51): AMD Ryzen 7 7800X3D, 8 cores / 16 threads, 61 GiB, shared with an
# LLM inference engine that holds ~50 GiB and idles near 0% CPU.
# HOST_PROFILE=gpu51; results go to results-hosts/gpu51/.
#
# The server gets physical cores 0-3 with both SMT threads (0-3 and 8-11),
# the load generators physical cores 4-7 (4-7 and 12-15): the bench host's
# "a core plus its SMT siblings" split at this size. cpu0's siblings are
# 0,8 — verified from thread_siblings_list. The generators run 8 threads,
# one per logical CPU they hold.
#
# The profile set is cut to what means something on 8 cores and a shared
# memory budget:
#   - connections-1m wants the fleet host's million-connection tuning and
#     ~11 GiB of generator and kernel memory next to the engine's 50 GiB.
#   - latency-1m and 8gbit pin offered rates far above what 4 physical cores
#     serve, so they would measure the generator (rate_ratio far below 1).
#     latency-10k stays: 10K req/s is a real load here.
#   - uneven-con is reference-only and wants 64,000 ephemeral ports, the
#     whole local range on this host.
#   - async keeps the held-connection shape at 16384: the bench host's 32000
#     ramps on 64 generator threads; 8 threads carry 16384 here.
#   - async-db shares the generators cores with Postgres (DB_THREADS=8): no
#     third split fits on 8 cores. Both sides of a comparison run the same
#     shape, so the contention is common-mode.
#   - gateway / production-stack / fortunes are not subscribed by these
#     entries; json is not subscribed either.

LOADGEN_DOCKER=true

SERVER_CPUS="0-3,8-11"
GCANNON_CPUS="4-7,12-15"
export GCANNON_CPUS

THREADS=8
ASYNC_THREADS=8
H2THREADS=8
H3THREADS=8

DB_SERVER_CPUS="$SERVER_CPUS"
DB_LOADGEN_CPUS="4-7,12-15"
DB_POSTGRES_CPUS="4-7,12-15"
DB_THREADS=8

# ── Profiles ─────────────────────────────────────────────────────────────────
# Entries are overridden one by one: profiles this host skips stay defined so
# a meta.json subscribing to them still validates; PROFILE_ORDER decides what
# runs. Connection counts stay at the bench host's where 8 cores can carry
# them; async is the one scaled.
PROFILES[baseline]="1|0|$SERVER_CPUS|4096|"
PROFILES[limited-conn]="1|10|$SERVER_CPUS|4096|"
PROFILES[json-comp]="1|0|$SERVER_CPUS|4096,16384|json-compressed"
PROFILES[json-tls]="1|0|$SERVER_CPUS|4096|json-tls"
PROFILES[static-tls]="1|200|$SERVER_CPUS|1024|static-tls"
PROFILES[async-db]="1|0|$DB_SERVER_CPUS|1024|async-db"
PROFILES[latency-10k]="1|0|$SERVER_CPUS|1024|latency-10k"
PROFILES[async]="1|0|$SERVER_CPUS|16384|async"
PROFILES[baseline-h2]="1|0|$SERVER_CPUS|256,1024|h2"
PROFILES[static-h2]="1|0|$SERVER_CPUS|256,1024|static-h2"
PROFILES[baseline-h2c]="1|0|$SERVER_CPUS|256,1024,4096|h2c"
PROFILES[json-h2c]="1|0|$SERVER_CPUS|1024,4096|json-h2c"
PROFILES[baseline-h3]="1|0|$SERVER_CPUS|64|h3"
PROFILES[static-h3]="1|0|$SERVER_CPUS|64|static-h3"
PROFILES[unary-grpc]="1|0|$SERVER_CPUS|256,1024|grpc"
PROFILES[unary-grpc-tls]="1|0|$SERVER_CPUS|256,1024|grpc-tls"
PROFILES[echo-ws]="1|0|$SERVER_CPUS|512,4096,16384|ws-echo"
PROFILES[echo-ws-pipeline]="16|0|$SERVER_CPUS|512,4096,16384|ws-echo"
PROFILES[echo-ws-limited]="1|10|$SERVER_CPUS|512,4096|ws-echo"
# uneven-con, connections-1m, latency-1m and 8gbit keep their bench-host
# definitions but are not in PROFILE_ORDER, so they never run here.

PROFILE_ORDER=(
    baseline limited-conn
    json-comp json-tls
    static-tls async-db
    latency-10k async
    baseline-h2 static-h2
    baseline-h2c json-h2c
    baseline-h3 static-h3
    unary-grpc unary-grpc-tls
    echo-ws echo-ws-pipeline echo-ws-limited
)