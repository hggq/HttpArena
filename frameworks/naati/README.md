# naati

**[naati](https://github.com/malotho/naati)** is a faster, more secure drop-in replacement for NGINX, running existing `nginx.conf` configurations, CLI flags, and signals directly with a memory-safe core, built-in `brotli_static`, and full HTTP/1.1, HTTP/2, HTTP/3 (QUIC), TLS 1.3 (OpenSSL + kTLS), and gRPC support ([Documentation](https://malotho.github.io/naati/)).

## Build & Configuration

- **Version:** `naati v0.1.8` (pinned via `ARG NAATI_REF=v0.1.8`)
- **Build:** Debian Trixie, compiled with Clang two-stage PGO (`make pgo`) and ThinLTO (`-O3 -march=native`)
- **Configuration:** Standard `nginx.conf`-compatible config (`naati.conf`) with `worker_processes $(nproc)`, `reuseport`, `ssl_conf_command Options KTLS`, `open_file_cache`, `brotli_static on`, and `gzip_static on`
- **Verification Tracks:** Opted into `h1`, `h2`, and `h3` protocol spec suites, `resilience`, and `tls_check` (live certificate rotation on `:9000` via `ssl_certificate_cache`)

## Listeners

| Port | Protocols | Profiles |
|---|---|---|
| `8080` | HTTP/1.1, `h2c`, WebSocket | `baseline`, `pipelined`, `limited-conn`, `latency-10k`, `latency-1m`, `connections-1m`, `async`, `json-comp`, `unary-grpc`, `echo-ws*`, `h1` spec |
| `8081` | HTTP/1.1 + TLS 1.3 | `json-tls`, `static-tls`, `8gbit`, `connections-1m-tls` |
| `8082` | HTTP/2 cleartext (`h2c`) | `baseline-h2c`, `json-h2c`, `h2` spec |
| `8443` | HTTP/2 (TCP) + HTTP/3 (QUIC/UDP) over TLS 1.3 | `baseline-h2`, `static-h2`, `baseline-h3`, `static-h3`, `unary-grpc-tls`, `h2`/`h3` spec |
| `9000` | HTTP/1.1 + TLS 1.3 (live cert reload) | `tls_check` (SNI, resumption, rotation, hardening scan) |

## Endpoints

| Endpoint | Method | Handler |
|---|---|---|
| `/pipeline` | `GET` | Compiled-in HttpArena handler module (`ok`, `text/plain`) |
| `/static/{filename}` | `GET` | Native `naati` static file handler (`brotli_static on` + `gzip_static on`) |
| `/baseline11` | `GET`, `POST` | Compiled-in HttpArena handler module (sums query parameters and request body) |
| `/baseline2` | `GET` | Compiled-in HttpArena handler module (sums query parameters over H2/h2c/H3) |
| `/json/{count}?m={multiplier}` | `GET` | Compiled-in HttpArena handler module (live per-request JSON serialization via Goose `stdlib/json.goose`; `gzip` via `naati`) |
| `/echo` | `POST` | Compiled-in HttpArena handler module (echoes request body) |
| `/delay/{ms}` | `GET` | Compiled-in HttpArena handler module (non-blocking timer delay) |
| `/ws` | `GET` | Compiled-in HttpArena handler module (RFC 6455 WebSocket echo) |
| `/spec`, `/spec/headers` | `GET`, `POST` | Compiled-in HttpArena handler module (protocol spec compliance probes) |
| `/benchmark.BenchmarkService/GetSum` | `POST` | Compiled-in HttpArena handler module (unary gRPC with `grpc-status` HTTP/2 trailer) |

## Links

- **Repository:** [github.com/malotho/naati](https://github.com/malotho/naati)
- **Documentation:** [malotho.github.io/naati](https://malotho.github.io/naati/)
- **Live Results:** [http-arena.com/frameworks/naati](https://http-arena.com/frameworks/naati/)
