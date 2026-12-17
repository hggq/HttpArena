---
title: Implementation Guidelines
seo_title: "Held-Connection Benchmark (CON-1M): Implementation Guide"
description: "What to implement, what the listener must allow, how the step ramp to a million connections is run, what is measured, and how CON-1M is scored."
---
{{< type-rules standard="Nothing new to implement - the profile drives `GET /baseline11`, which the baseline profile already specifies and validates. What it asks of you is a server that holds as many connections as it can, up to a million, since the score counts how far it gets: it must listen on every loopback address (0.0.0.0 or [::], not 127.0.0.1 or localhost), should not cap connections below the million, and must not close an idle keep-alive connection in under five seconds. Raising the framework's default connection cap or idle timeout to meet this is allowed in Standard mode. Memory per connection is a quarter of the score, so buffers and any other state kept per connection count directly against it." tuned="The implementation is Standard's. May size buffers, pools and accept loops for the fleet, raise connection caps and idle timeouts, and set the runtime's heap and GC options. All of it is charged: memory is read from the container, which is capped at 96 GiB." engine="Nothing new to implement - the profile drives `GET /baseline11`. Listen on every loopback address (0.0.0.0 or [::]) and keep an idle keep-alive connection for at least five seconds; buffers, pools, caps and timeouts are free, and every byte they hold is charged. An engine with a fixed-size connection table, or one that preallocates a full read buffer per connection, finds out here." >}}


A fleet of keep-alive connections is held against the server, and `GET /baseline11?a=1&b=2` is paced across it: **one request per connection every four seconds**. At that rate the work per request is small, so what the profile measures is what holding the fleet costs: the memory each connection keeps, the CPU a request carries while the rest of the fleet waits, and how long a request takes. It also measures how many connections the server holds at all: [the fleet grows a step at a time](#the-step-ramp), from 1,024 connections up to a million, and the run stops at the first step the server cannot hold, or holds with a p99 over 1 s.

| | CON-1M |
|---|---|
| Profile | `connections-1m` |
| Connections | 1,024 to 1,000,000, 100,000 more a step |
| Rate | one request per connection every 4s: 250,000 req/s at the million |
| Server addresses | 127.0.0.1-.32, port 8080 |
| Load generator | [gcannon, step ramp](#the-step-ramp) |
| Window | 10s a step, once its connections are up |
| Memory cap | 96 GiB |
| Scored | yes, on the connections held |

**Endpoint:** `GET /baseline11?a=1&b=2` · **CPU:** cpuset `0-31,64-95`

## What your server must allow

The request is the baseline one, so there is no code to write. What decides whether an entry can run here is how its server is set up:

- **Listen on every address.** One client address can hold about 64.5K connections to one server address and port, so the fleet is spread over loopback addresses, 31,250 connections on each: `127.0.0.1`-`127.0.0.32` for the million. A listener on `0.0.0.0` or `[::]` accepts on all of them; one bound to `127.0.0.1` or `localhost` accepts on one. [Validation](../validation) checks this, and the run checks it again before it starts.
- **No connection cap below the fleet.** Raise any per-worker or global connection limit above it: a cap is where the ramp stops, and the score with it.
- **An idle timeout of at least five seconds.** A connection is idle for four seconds between requests, and for up to four seconds between connecting and its first request. The five-second keep-alive defaults of Node, uvicorn and actix are enough; anything shorter closes connections between requests, which shows up as reconnects and errors.
- **File descriptors.** The container is started with `--ulimit nofile` at 2,097,152, capped at the host's `fs.nr_open`. A server that lowers its own limit, or spends more than one descriptor per connection, has to leave room for the fleet.

## How the load is run

Every connection has its own schedule: one request every four seconds, with the fleet's connections spread evenly over that interval so they never fire in waves. Latency counts from each request's scheduled time, which corrects for coordinated omission: a stall is charged to every request scheduled during it, not only to those already sent.

Around each run, the harness:

- probes the listener on the second and last address of the range, and refuses to start if either does not answer, instead of reporting millions of connect errors;
- refuses a run the host cannot hold: the client's and the kernel's memory per connection, plus what the server may still grow into, must fit in `MemAvailable`;
- raises `fs.nr_open`, `vm.max_map_count` and the conntrack table, for this profile only (`system_tune_held_connections`);
- gives every run a fresh server, and connects only once the host's TCP socket count (`alloc` in `/proc/net/sockstat`) is back within 50,000 of what it was before the first profile. After the window the server stays up while the client closes the fleet, so it closes its own side.

### The step ramp

One [gcannon](/docs/load-generators/h1/gcannon/) process (0.12.0 or later) grows the fleet a step at a time, under [`scripts/conn_hold.py`](https://github.com/MDA2AV/HttpArena/blob/main/scripts/conn_hold.py):

| gcannon option | CON-1M |
|---|---|
| URL | `http://127.0.0.1:8080/baseline11?a=1&b=2` |
| `-c` / `-t` | 1,000,000 (the last step) / 64 |
| `--ramp` / `--ramp-step` | 1,024 / +100,000 |
| `--ramp-p99` | 1s |
| `--ramp-tries` | 3 |
| `--rate` | 250,000 (the rate at the million) |
| `--addr-span` | 32 |
| `--connect-limit` (per thread) | 64 |
| `--warmup-max` (per step) | 60s |
| `--settle` (per step) | 5s |
| `-d` (per step) | 10s |

The ramp runs 1,024 connections, then 101,024, 201,024 and so on to 901,024, and last 1,000,000: 11 steps. Each step opens its new connections and waits up to `--warmup-max` for them, runs `--settle` more seconds, then **measures 10 seconds**. Every connection keeps one request every four seconds throughout, so a step offers a quarter of a request per second for each connection it holds: 25,256 req/s at 101,024, 250,000 at the million. A connection's send time within the four seconds comes from its index with the bits mirrored, so whatever the step, its connections are spread evenly over the interval rather than firing in waves.

**A step fails**, and the ramp stops, when:

- its p99 went over 1 s;
- not every connection of the step was up within `--warmup-max`;
- the server closed connections (gcannon reopens them, and counts each);
- there were connect or read errors;
- a request waited the whole window without an answer;
- responses had a status other than 2xx, or there were none.

The threshold only stops a server that stalls: the score's [p99 term](#scoring) is already zero by about 120 ms (three decades above the field's best p99, about 0.12 ms at the million), so everything below 1 s is charged there instead, and a garbage-collected runtime's pauses don't end its ramp. **A failing step is measured again**, straight away, up to three windows in all (`--ramp-tries 3`), and passes if one of them does: a server that has just taken a step's connections may still be settling. **The million always takes all three windows**, whether or not the first passes.

The result is the **best window (the lowest p99) of the last step that passed**: how many connections that step held is the "Held" column and multiplies the score, and the window gives the rate, the latency and, read by `conn_hold.py` at its edges, the server's CPU (cgroup `cpu.stat`) and memory (`memory.current` less the inactive file cache, as `docker stats` reports it). A ramp is one run: its windows are measured already, up to three of each step.

## What is measured

| field | meaning |
|---|---|
| `connections_reached` | the connections of the last step that passed ("Held" on the board), which multiplies the score |
| `ramp_stopped` | why the next step failed (`p99`, `setup`, `dropped`, `errors`, `silent`, `status`, `responses`), or `ceiling` when every step passed |
| `connections_open` | connections still open when the window closed |
| `memory` | the container's memory at the last step that passed, scored per connection held. A quarter of the score |
| `cpu_usec` | server CPU microseconds over the window only (the last step's), read from cgroup v2 `cpu.stat` |
| `cpu_per_req_us` | the same divided by requests served in the window |
| `p50_latency`, `p99_latency` | the median and the 99th percentile over the window, coordinated-omission-corrected: both are in the score |
| `avg_latency`, `p99_9_latency` | the same correction and window, shown but not scored |
| `rate_ratio` | achieved over offered in the window. A connection that never opened sends nothing, so a fleet only partly held lands here too |
| `window_connect_errors` | connect failures inside the window: connections the server dropped and refused again |

## Parameters

| Parameter | Value |
|-----------|-------|
| Endpoint | `GET /baseline11?a=1&b=2` (GET only, no body) |
| Connections | 1,024, then 100,000 more a step, up to 1,000,000 over 127.0.0.1-127.0.0.32; 31,250 per address at the full fleet |
| Offered rate | one request per connection every 4s: 250,000 req/s at a million (a quarter of a request per second for each connection a step holds) |
| CPU | cpuset `0-31,64-95` (32 cores, both threads) |
| Memory cap | 96 GiB (`CONN1M_MEM_LIMIT`); a server above it is OOM-killed |
| Connect phase | at most 64 connects in flight per thread; up to 60s a step, then 5s |
| Window | 10s a step, failing over a p99 of 1 s (`CONN_RAMP_P99`); up to three for a failing step, and always three at the million (`CONN_RAMP_TRIES`) |
| Runs | one ramp (`CONN_RAMP_RUNS`) |
| Load generator | [gcannon](/docs/load-generators/h1/gcannon/) under `scripts/conn_hold.py`, 0.12.0 or later |

## Scoring

What holding the fleet costs, against the best in the field, times the share of the rate delivered and the share of the million held:

```
reach      = connections held / 1,000,000
rateFactor = min(1, achieved_rps / (full_rate x reach))
quality    = 0.25 x cpuScore + 0.25 x memScore + 0.25 x p50Score + 0.25 x p99Score
score      = 100 x reach x rateFactor x quality
```

| term | measured as | scale |
|---|---|---|
| cpuScore | CPU microseconds per request, over the window | best / yours |
| memScore | the server's memory per connection held, at the last step that passed | best / yours |
| p50Score | median latency | 1 - log10(yours / best) / 3: ten times the best costs a third of the term |
| p99Score | 99th-percentile latency | the same three-decade scale |

Every term is taken from the best window of the last step the server held, and the bests come from the entries that held the whole million (from every entry when none did): a server that stopped at 300,000, with a lighter load, does not set the field's latency, and memory is per connection, so holding fewer is not cheaper. Memory and CPU spread over a few times across the field, so they are plain ratios; latency spans orders of magnitude, where a ratio would leave everyone but the leader near zero, so both percentiles get the three-decade scale [Latency-1M](../latency-1m/implementation/#scoring) uses for its p99. The rate earns full credit at 95% of what is offered: 237,500 req/s at the million (and a share of it at a smaller step). Computed by [`scripts/latency_score.py`](https://github.com/MDA2AV/HttpArena/blob/main/scripts/latency_score.py); the board computes the same.

**CON-1M is scored.** It is normalised to 1,000 for the field's leader like the other fixed-rate profiles, for frameworks and engines (not infrastructure), and weighs 1 in the HTTP/1.1 composite ([weights](/docs/scoring/composite-score/#weights)), so it adds up to 1,000.

Subscribe by adding `connections-1m` to `tests` in your `meta.json`.
