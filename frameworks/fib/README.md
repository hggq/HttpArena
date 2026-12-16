# fib

[fib](https://github.com/lesismal/fib) (Fast In Balance), a Go networking library: one
edge-triggered event loop (epoll on Linux) per CPU, each owning the connections it was handed,
and a logical worker pool that HTTP/1 connections hand their rounds to, where each connection
owns an ordered event queue and any idle worker may run it, with no fixed connection-to-thread
binding.

## Stack

- **Language:** Go 1.27.3 (fib's own `go.mod` requires it)
- **Framework:** fib v1.13.0: `http` (with its `Router`), `http3`, `grpc`, `tls` and `middleware/compress`
  packages, no dependencies beyond the standard library. `pgx` for `/async-db`, and
  `google.golang.org/protobuf` for the gRPC messages
- **Build:** `golang:1.27.3-alpine`, static binary on `scratch`

## Listeners

| Port | Protocol | fib API |
|------|----------|---------|
| 8080 | HTTP/1.1, and gRPC over HTTP/2 cleartext (prior knowledge) | `fibhttp.NewHandler` |
| 8082 | HTTP/2 cleartext, prior knowledge | its own engine, capped at the h2c profiles' 4096 connections, running the same handler; fib tells HTTP/2 from HTTP/1.1 by the connection preface |
| 8081 | HTTP/1.1 over TLS, ALPN `http/1.1` | `fibtls.NewServer` in front of an HTTP handler with `DisableHTTP2` |
| 8443/tcp | HTTP/2 over TLS (ALPN `h2`), gRPC included, HTTP/1.1 otherwise | `fibtls.NewServer(fibhttp.ConfigureTLS(...))` |
| 8443/udp | HTTP/3 over fib's own QUIC | a UDP binding with `http3.NewHandler` |
| 9000 | HTTP/1.1 over TLS, the opt-in TLS hardening section (`tls_check`) | as 8081, with the certificate from `/certs-tls` picked per handshake |

Each listener is a `fib.Binding` of one engine, made with `fib.New`, so every protocol shares
the process's event loop, task pool and buffer pool. All of them run the same `fibhttp.Router`,
whose handlers take a `*fibhttp.Context`, with the `*http.Request` at `Context.Request`, to
respond through, whatever the protocol.

## Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/pipeline` | GET | Returns `ok` (plain text) |
| `/baseline11`, `/baseline2` | GET, POST | `a + b` from the query, plus the body on POST |
| `/json/{count}?m=N` | GET | First `count` dataset items with `total = price * quantity * m`, gzipped when asked for |
| `/echo` | POST | Returns the request body verbatim |
| `/parse` | POST | Parses a JSON, form or multipart body with Go's standard facilities (and a gzip/deflate `Content-Encoding` body), for HttpArena's resilience suite; a body over 4 MiB answers 413 |
| `/delay/{ms}` | GET | Answers `ms` after waiting that long |
| `/static/{file}` | GET | Serves `/data/static`, pre-compressed twin where the client takes one |
| `/async-db` | GET | Items in a price range from Postgres (`min`, `max`, `limit`) |
| `/benchmark.BenchmarkService/GetSum` | POST (gRPC) | `a + b`, over h2c on 8080 and h2 over TLS on 8443 |

## Notes

- **Single process.** `main` serves through this one process: `run` binds every listener on one
  engine sized to the container's CPUs, and SIGINT and SIGTERM cancel the context that stops
  it. fib's `prefork` package still starts a child per two CPUs with a heap of its own for
  entries that want one (`fib-tuned` uses it); this entry leaves the engine to one process and
  one heap.
- **Resilience.** `meta.json` opts into HttpArena's `/resilience` suite (`"resilience": true`).
  Its parser-differential attacks need a body-parsing endpoint: `POST /parse` parses JSON, form
  and multipart bodies with Go's standard `encoding/json`, `url.ParseQuery` and `mime/multipart`,
  decompresses a gzip or deflate `Content-Encoding` body, and answers 200. The buffered body
  and the decoded body are each capped at 4 MiB; a larger one answers 413. At most 32 `/parse`
  requests parse at once; more answer 503. For the suite's 4 GiB box the entry also caps request
  headers at 4 KiB, streams a body past 8 KiB, times a response out at 2 s, keeps HTTP/2's
  reset and control-frame budgets at 8/8 and 16/16 and its continuation frames at 8, and bounds
  the server's pending and per-connection send queues at 256 MiB and 1 MiB. The engine reads
  with 4 KiB buffers (2 KiB starts), a quarter of fib's default per-connection floor, and a
  plaintext HTTP/1 `/echo` connection carries a 32 KiB send-queue cap and an 8 KiB socket send
  buffer.
- **Configuration.** The engine is built from `fib.DefaultConfig()` with the 4 KiB read buffers
  above, and every HTTP handler from fib's defaults with fit's request-body streaming (see
  **Large bodies**), and `DisableHTTP2` on 8081 and 9000, which serve HTTP/1.1 alone. fib's
  defaults serve every binding on the engine's event loop, with its rounds on the worker pool.
- Requests are routed by fib's `Router`, whose API is chi's with fib's handlers; path
  parameters come from `Context.Param`, and a path served for other methods is answered 405.
  The JSON routes are registered through `Router.With(compress.New(...))` and answer through
  `Context.JSON`, which encodes as `json.Marshal` does into a buffer it recycles once HTTP/1
  has copied the body out. Query parameters are read with `Context.Query`, which finds one
  without building `URL.Query`'s map. A request body of up to 64 KiB arrives read whole
  (Content-Length or chunked) before the handler runs, so `Context.Body` hands it over without
  the copy `io.ReadAll` would make; see **Large bodies** for the rest.
- **gRPC.** `BenchmarkService` is generated by `protoc-gen-go` and `protoc-gen-go-grpc`, the
  latter's imports pointed at fib's `grpc` package, which has the names generated code uses,
  and its messages are `google.golang.org/protobuf`'s, through a codec the entry registers.
  The router hands the service's paths to fib's `grpc.Server`, whose `ServeHTTP` serves the
  calls that fib's HTTP/2 brings it, so gRPC shares 8080 and 8443 with the HTTP profiles. fib's
  defaults stream every gRPC call from its header; each config sets
  `SetStreamRequestBodyAtHeader(server.StreamsAtHeader)`, so only a bidirectional call starts
  from its header and a unary call's body arrives whole and is served on the task that read
  it. fib's defaults recycle each request's `*http.Request`, `Header`, `URL` and `Context` once
  its response is finished; no handler keeps them past that.
- **`tls_check`.** The 9000 listener chooses its certificate through
  `tls.Config.GetCertificate`, which reloads the pair when either file changes, so a renewed
  certificate is served without a restart; a pair caught halfway through being replaced does
  not load, and the last good one keeps being served. fib's TLS layer sends close_notify and
  crypto/tls issues session tickets, so every check in the section passes.
- `/async-db` sizes its `pgx` pool from `DATABASE_MAX_CONN`, as the profile's standard rule
  asks, rather than from `pgxpool`'s CPU-count default. A failed query answers 500.
- **Nothing blocks a fib worker**, as in fit, fib's own gateway: blocking work is handed off
  through `Context.Async`, which retains the request and returns a func that runs the work and
  releases it. `/delay` hands its answer to a `time.AfterFunc` timer, so a waiting request holds
  no worker. (Waiting in the handler instead, on a worker pool that grows for handlers that
  block, served 1.63M requests a second on 64 CPUs against 1.40M through the timer, when that
  was measured on an earlier fib.) `/async-db` hands its query to a `taskpool` of as many
  workers as the process's `pgx` pool has connections, so a query never waits on a goroutine of
  its own for a connection and the requests past them wait in the pool's queue; one that finds
  the queue full runs on a goroutine. The query runs under `Context.Context()`, which is
  cancelled once the client has gone.
- **Large bodies** are taken as fit takes them: `StreamRequestBody`, with an 8 KiB threshold
  and an 8 KiB `StreamRequestBodyBuffer` (fib's default is 256 KiB), on HTTP/1, HTTP/2 and
  HTTP/3, and a streamed body bounded by `MaxStreamedBodyBytes` as one read whole is by
  `MaxBodyBytes` (16 MiB). `/echo` answers a streamed body as it arrives: `Context.OnBody`
  hands it over piece by piece and each piece goes back out with `WriteNoWait`, so the body is
  never held whole and nothing waits for either side. When more than the response's limit is
  queued for a client that is behind, the request body is held with `HoldBody`, which stops
  reading the client once the buffer is full, until `OnWritable` says the client has caught
  up, each wait bounded by a 10-second write deadline. A plaintext HTTP/1 echo connection's
  send queue is capped at 32 KiB; the 8gbit profile's 100 KB bodies, over TLS, take this path
  with the engine's 1 MiB cap. gRPC calls stream past the threshold too, but not from their
  headers as fit's proxy has them, since `BenchmarkService`'s calls are unary.
- `/static` goes through fib's `http.FileCache`, which serves the files from memory and follows
  the disk: an inotify watch on the directory tells it of a replaced file, its `.br`/`.gz`
  twins included, at once, and it reads the file again for the next request, so no request
  touches the disk. The twin already on disk is chosen off `Accept-Encoding`; nothing is
  compressed at runtime. The exception is a plaintext HTTP/1 GET of a file larger than
  32 KiB with no `Accept-Encoding`, `Range` or condition: it opens the file, queues it by
  sendfile, and resets the connection 100 ms later, so the resilience slow-read attack's
  32k sockets cannot park the 300 KiB `vendor.js` in their sockets. HTTP/2, HTTP/3, TLS,
  ranges and compressed twins keep the memory path. The process keeps its own. Opening the
  file on every request instead served static-tls at 0.74M requests a second on 64 CPUs,
  against 1.17M, and static-h2 at 0.53M against 1.04M.
- **Compression** is fib's own middleware: `/json` and `/async-db` are registered through
  `Router.With(compress.New(compress.Config{Level: compress.LevelDefault, MinLength: 200}))`,
  the settings fiber's `compress.New()` runs with on fasthttp: the default level (gzip 6 in
  both) and fasthttp's 200-byte floor in place of fib's own kilobyte. It gzips a JSON body per
  request when `Accept-Encoding` takes it, and sends it as it is when the client asks for
  nothing (`json-tls`, `json-h2c`). fib's middleware codes gzip and deflate only, so where
  fiber answers `json-comp`'s `gzip, br` with brotli (quality 4), this entry answers it with
  gzip. `/static` stays outside it: the compressed
  variants of the static files are already on disk.
- **No gRPC.** fib's HTTP/2 serves plain requests, it has no gRPC layer.
- **No `fortunes`.** fib has no template engine, and the profile asks entries without one to
  leave it out.
- **`experimental`.** fib's first commit is from September 2026: very new work that has not
  proved itself in production yet, which is what that tier is for.
- **Completeness.** No router, so no routing and no path parameters from the framework.
  `middleware.Chain` composes ordered middleware that run before and after the handler, can
  answer in its place, and wrap the whole app or a single handler, so `middleware` is done
  (and used, for compression). The request arrives made (`*http.Request` with query, headers and a
  body buffered or streamed), so `request` is declared done. `Respond`/`WriteResponse` take
  status, headers and body in one call, but nothing serializes JSON, so `response` is not.
- WebSocket is a separate connection handler in fib, not a route on the HTTP handler, so the
  echo profiles are in [`fib-websocket`](../fib-websocket), as other entries do.
- [`fib-tuned`](../fib-tuned) is this entry with a compression middleware of its own that also
  codes brotli and zstd, which the standard rules would not allow here.
