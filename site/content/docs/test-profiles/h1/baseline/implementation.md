---
title: Implementation Guidelines
seo_title: "Baseline Throughput Benchmark: Implementation Guide"
description: "Endpoint contract, request and response shapes, and the anti-cheat constraints a framework must satisfy for the HTTP/1.1 baseline throughput benchmark."
---
{{< type-rules standard="The [Standard rules](/docs/add-framework/implementation-rules/frameworks/standard/) apply as they are: the framework's own server and APIs, and settings other than its defaults only where its production documentation recommends them. Workers, processes and acceptors, the listen backlog and a process per core on SO_REUSEPORT where the runtime needs it may be sized to the machine. No other socket tuning and no experimental flags." tuned="The implementation is Standard's. May tune worker counts, thread pools, TCP socket options, buffer sizes and the framework's performance flags." engine="No specific rules. Ranked separately from frameworks." infrastructure="Configuration is free - worker counts, buffer sizes, event-loop and socket tuning are all allowed. The endpoint must be answered by a module or handler loaded into the server itself, not proxied to an application process behind it - an upstream app makes it a gateway entry, not an infrastructure one." >}}


The primary throughput benchmark. Each connection sends one request at a time over persistent keep-alive connections.

**Connections:** 4,096
**CPU limit:** 64 threads (container pinned to cores 0-31, 64-95 via `--cpuset-cpus`)

## Workload

A mix of three request types, rotated across connections:

- `GET /baseline11?a=13&b=42` - query parameter parsing, response: sum of values
- `POST /baseline11?a=13&b=42` with Content-Length body - query params + body parsing
- `POST /baseline11?a=13&b=42` with chunked Transfer-Encoding body - chunked decoding

This exercises the full HTTP handling path: request line parsing, header parsing, query string extraction, body reading (both Content-Length and chunked), integer arithmetic, and response serialization.

## Expected request/response

GET - sum of query parameters:

```
GET /baseline11?a=13&b=42 HTTP/1.1
```

```
HTTP/1.1 200 OK
Content-Type: text/plain

55
```

POST with body - sum of query parameters + body:

```
POST /baseline11?a=13&b=42 HTTP/1.1
Content-Type: text/plain
Content-Length: 2

20
```

```
HTTP/1.1 200 OK
Content-Type: text/plain

75
```

## What it measures

- Raw request throughput under ideal conditions
- Full HTTP parsing pipeline performance
- Keep-alive connection handling efficiency
- Behaviour at a high connection count (4,096 concurrent keep-alive connections)
