# tinystruct

[tinystruct](https://github.com/tinystruct/tinystruct) served by its Netty module,
[tinystruct-netty-http-server](https://github.com/tinystruct/tinystruct-netty-http-server), on the native
epoll transport.

The endpoints are `@Action` methods in `httparena.Benchmark`; the framework injects the `Request` and
`Response`. `default.url_rewrite=enabled` in `application.properties` turns on clean URLs, so `/baseline11`
routes the same way as `/?q=baseline11`.

| Endpoint | Port | Profile |
|---|---|---|
| `GET/POST /baseline11` | `8080` | baseline, limited-conn, latency-1m, latency-10k, connections-1m, uneven-con |
| `GET /delay/{ms}` | `8080` | async |
| `POST /json?k=N` | `8080` | json |
| `GET /json/{count}?m=N` | `8080` | json-comp |
| `GET /json/{count}?m=N` | `8081` (TLS) | json-tls |
| `POST /echo` | `8081` (TLS) | 8gbit |
| `GET /static/{name}` | `8081` (TLS) | static-tls |

`entrypoint.sh` starts a single dual-port JVM serving plaintext HTTP/1.1 on port `8080` and, when
`/certs/server.crt` and `/certs/server.key` are mounted, TLS on port `8081` (`--ssl-port 8081`).

- `delay` schedules its reply on the channel's Netty event loop (`ResponseBuilder.executor()`) and returns
  a `CompletableFuture`, so no thread waits while the timer runs.
- `json` (`GET /json/{count}?m=N`) returns the plain JSON string. The Netty module's response compression
  (`server.compression.enabled=true`, level 6) gzips it when the request's `Accept-Encoding` allows it.
- `jsonPost` (`POST /json?k=N`) validates the body against RFC 8259, parses it into tinystruct's
  `Builder`/`Builders`, reorders every array in place (reverse, then rotate right by `k mod n`), and
  serializes it back.
- `echo` reads the body through `Request.stream()` and returns the bytes unchanged (no UTF-8 decoding).
- `static` serves files from `/data/static` directly from disk on every request (no in-memory cache), choosing pre-compressed `.gz` or `.br` twins (preferring `.gz`) when present and accepted by `Accept-Encoding`.

These need `tinystruct-netty-http-server` 1.1.17 or later (`ResponseBuilder.executor()`,
`Request.stream()` on Netty, `HttpResponseCompressor`). `Benchmark` also calls
`setSharedInstance(true)`, so every request runs on the one application instance instead of a
per-session clone; that needs tinystruct 1.8.2 or later.

Profiles not subscribed:
- `async-db`, `fortunes`: tinystruct's built-in DB layer is synchronous JDBC and there is no PostgreSQL database service in this benchmark profile for sync-only pooling without R2DBC/async drivers.
- `spec` and H2/H3/WS/gRPC: not supported by the current Netty module pipeline (`HttpRequestHandler` short-circuits `OPTIONS` for CORS, and only HTTP/1.1 listeners are provided).

The server is started the way tinystruct's `bin/dispatcher` starts it:

```
java -cp target/classes:lib/* org.tinystruct.system.Dispatcher start \
     --import org.tinystruct.system.NettyHttpServer --import httparena.Benchmark --server-port 8080
```
