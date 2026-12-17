---
title: Implementation Guidelines
seo_title: "Short-lived Connection Benchmark: Implementation Guide"
description: "Endpoint contract, request and response shapes, and the anti-cheat constraints a framework must satisfy for the short-lived connection benchmark."
---
{{< type-rules standard="Must use the framework's default connection handling. Sizing the accept path to the machine - acceptor threads, the listen backlog, a process per core on SO_REUSEPORT where the runtime needs it - is allowed, as in [Standard](/docs/add-framework/implementation-rules/frameworks/standard/); other socket options are not." tuned="The implementation is Standard's. May tune the accept path and the sockets: TCP fast-open, deferred accept and any other socket option." engine="No specific rules. Ranked separately from frameworks." infrastructure="Configuration is free - worker counts, buffer sizes, event-loop and socket tuning are all allowed. Every connection must complete a real accept and close - reuseport and accept-queue tuning are allowed, carrying connections across the 10-request window is not." >}}


Same workload as baseline, but each connection is closed and re-established after 10 requests: the load generator closes it itself after its tenth response, and opens a new one. This forces frequent TCP handshakes.

**Connections:** 4,096

## Expected request/response

Same as baseline - sum of query parameters:

```
GET /baseline11?a=13&b=42 HTTP/1.1
```

```
HTTP/1.1 200 OK
Content-Type: text/plain

55
```

## What it measures

- Socket creation and teardown overhead
- Connection accept rate
- Per-connection memory allocation/deallocation
- Any connection pooling or caching strategies

## Real-world relevance

Many clients (mobile, IoT, load balancers without keepalive) do not maintain long-lived connections. This profile captures how well a framework handles the constant churn of short-lived connections - a common pattern in production environments.
