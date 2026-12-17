---
title: meta.json
seo_title: "meta.json Reference"
description: "Every field in a framework's meta.json: display name, language, type, mode, engine, maintainers, and the tests the entry subscribes to."
rules: all
rules_index: true
---

Create a `meta.json` file in your framework directory:

```json
{
  "display_name": "your-framework",
  "language": "Go",
  "engine": "net/http",
  "type": "flagship",
  "mode": "standard",
  "completeness": { "routing": true, "middleware": true, "request": true, "response": true },
  "description": "Short description of the framework and its key features.",
  "repo": "https://github.com/org/repo",
  "enabled": true,
  "tests": ["baseline", "limited-conn", "async", "connections-1m", "latency-10k", "latency-1m", "json", "json-comp", "json-tls", "8gbit"],
  "maintainers": ["your-github-username"]
}
```

## Fields

| Field | Description |
|-------|-------------|
| `display_name` | Name shown on the leaderboard |
| `language` | Programming language (e.g., `Go`, `Rust`, `C#`, `Java`) |
| `engine` | HTTP server engine (e.g., `Kestrel`, `Tomcat`, `hyper`) |
| `type` | `flagship`, `emerging` or `experimental` for frameworks - servers that route requests, parse them and build responses for the application, tiered by how production-proven they are; `engine` for servers that leave that work to the application (raw sockets, WSGI/ASGI hosts, a runtime's built-in server); `infrastructure` for reverse proxies / static-file servers. See [Implementation Rules](implementation-rules/) |
| `mode` | Frameworks only: `standard` (default - idiomatic, production-style usage) or `tuned` (the same implementation, with the framework configured and built beyond production defaults) |
| `completeness` | Frameworks only: which of `routing`, `middleware`, `request` and `response` the framework does for you. Each one set to `false` takes 2.5% off the composite; an axis you leave out reads as done, and omitting the field scores a full ×1.00. Omit it entirely on an entry that runs only WebSocket or gRPC profiles - the factor never applies on those boards. See [Completeness](/docs/scoring/completeness/) |
| `description` | Shown in the framework detail popup on the leaderboard |
| `repo` | Link to the framework's source repository |
| `website` | Optional link to the framework's official website |
| `enabled` | Set to `false` to skip this framework during benchmark runs |
| `tests` | Array of test profiles this framework participates in |
| `spec` | Optional. The protocol-compliance suites to run with `/spec -f <entry>`: any of `h1`, `h2`, `h3` and `ws`, as a list like `tests`. `h1` and `h2` need the [`/spec` route](/docs/test-profiles/compliance/implementation/). Nothing is measured; the scores show beside the results |
| `tls_check` | Optional. Set to `true` to opt into the [TLS hardening checks](/docs/test-profiles/h1/tls/validation/) - certificate rotation, SNI, resumption and a vulnerability scan on a dedicated TLS listener on port 9000. Nothing is measured; passing earns the gold TLS badge |
| `resilience` | Optional. Set to `true` to opt into the [resilience suite](/docs/test-profiles/resilience/) - slow-drip, Slowloris, oversized-chunk and HTTP/2 CONTINUATION attacks run against the entry in a capped 4 GiB / 2-CPU box to see whether it survives, sheds load, hangs or is OOM-killed. Runs only on its own, on the bench host, with `/resilience -f <entry>`: a benchmark run never runs it. Off by default because the attacks are destructive and need the whole machine |
| `maintainers` | Array of GitHub usernames to notify when a PR modifies this framework |

Directories that share a `display_name` are one entry on the board, so they declare the same `type`, `mode` and `completeness`.

## Available test profiles

| Profile | Protocol | Required endpoints |
|---------|----------|--------------------|
| `baseline` | HTTP/1.1 | `/baseline11` |
| `limited-conn` | HTTP/1.1 | `/baseline11` |
| `uneven-con` | HTTP/1.1 | `/baseline11` (the baseline GET; measured again with the connections of all but two of the server's CPUs quiet) |
| `async` | HTTP/1.1 | `/delay/{ms}` |
| `latency-1m` | HTTP/1.1 | `/baseline11` (fixed 1M req/s) |
| `latency-10k` | HTTP/1.1 | `/baseline11` (fixed 10K req/s) |
| `connections-1m` | HTTP/1.1 | `/baseline11` (CON-1M: connections held on a ramp from 1,024 to 1M, one request per connection every 4 s, scored on how many it holds with p99 within 1 s; needs a listener on `0.0.0.0` or `[::]` and an idle timeout of 5 s or more) |
| `json` | HTTP/1.1 | `POST /json?k=<k>` (parse a JSON document of any structure, reorder its arrays by `k` and send it back; bodies up to 1 MiB) |
| `json-comp` | HTTP/1.1 | `/json/{count}?m=N` (must honor `Accept-Encoding: gzip, br`) |
| `json-tls` | HTTP/1.1 + TLS | `/json/{count}?m=N` (port 8081, ALPN `http/1.1`) |
| `8gbit` | HTTP/1.1 + TLS | `POST /echo` on port 8081 (10 KB echoed verbatim) |
| `static-tls` | HTTP/1.1 + TLS | `/static/*` (port 8081) |
| `async-db` | HTTP/1.1 | `/async-db?min=X&max=Y&limit=N` (requires `DATABASE_URL`) |
| `fortunes` | HTTP/1.1 | `/fortunes` (requires `DATABASE_URL`, renders HTML with a template engine) |
| `baseline-h2` | HTTP/2 | `/baseline2` (TLS, port 8443) |
| `static-h2` | HTTP/2 | `/static/*` (TLS, port 8443) |
| `baseline-h2c` | HTTP/2 cleartext | `/baseline2` (port 8082, prior-knowledge) |
| `json-h2c` | HTTP/2 cleartext | `/json/{count}?m=N` (port 8082, prior-knowledge) |
| `baseline-h3` | HTTP/3 | `/baseline2` (QUIC, port 8443) |
| `static-h3` | HTTP/3 | `/static/*` (QUIC, port 8443) |
| `gateway-64` | HTTP/2 | Compose stack serving `/static/*`, `/json/{count}`, `/async-db`, `/baseline2` (TLS, port 8443) |
| `gateway-h3` | HTTP/3 | Compose stack serving `/static/*`, `/json/{count}`, `/async-db`, `/baseline2` (QUIC, port 8443) |
| `production-stack` | HTTP/2 | Compose stack: edge + JWT auth sidecar + Redis + server (TLS, port 8443) |
| `unary-grpc` | gRPC | `BenchmarkService/GetSum` (h2c, port 8080) |
| `unary-grpc-tls` | gRPC | `BenchmarkService/GetSum` (TLS, port 8443) |
| `echo-ws` | WebSocket | `/ws` echo (port 8080) |
| `echo-ws-pipeline` | WebSocket | `/ws` echo (port 8080), 16 messages in flight |
| `echo-ws-limited` | WebSocket | `/ws` echo (port 8080), new connection every 10 messages |

A new framework entry subscribes to every scored profile of each family it enters ([Coverage](/docs/add-framework/implementation-rules/frameworks/#coverage)), counted over every directory that shares its `display_name`; engine and infrastructure entries list the profiles they support. An entry missing a profile doesn't appear in that profile's leaderboard.

Per-profile endpoint contracts, request/response shapes, and validation rules live under the [Test Profiles](/docs/test-profiles/) section - link to the specific profile's Implementation page from your PR description when adding a new framework.
