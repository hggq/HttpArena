# tinystruct

[tinystruct](https://github.com/tinystruct/tinystruct) served by its Netty module,
[tinystruct-netty-http-server](https://github.com/tinystruct/tinystruct-netty-http-server), on the native
epoll transport.

The endpoints are `@Action` methods in `httparena.Benchmark`; the framework injects the `Request` and
`Response`. `default.url_rewrite=enabled` in `application.properties` turns on clean URLs, so `/baseline11`
routes the same way as `/?q=baseline11`.

| Endpoint | Port | Profile |
|---|---|---|
| `GET/POST /baseline11` | `8080` | baseline, limited-conn, latency-1m, latency-10k, connections-1m |
| `GET /baseline11` | `8081` (TLS) | connections-1m-tls |
| `GET /pipeline` | `8080` | pipelined |
| `GET /delay/{ms}` | `8080` | async |
| `GET /json/{count}?m=N` | `8081` (TLS) | json-tls |

`entrypoint.sh` starts a single dual-port JVM serving plaintext HTTP/1.1 on port `8080` and, when
`/certs/server.crt` and `/certs/server.key` are mounted, TLS on port `8081` (`--ssl-port 8081`).
`delay` uses `@Action(isAsync = true)` with `server.virtual_threads=true` so sleeping handlers are
offloaded from Netty's event loop onto Java virtual threads.

Profiles not subscribed under `tinystruct-netty-http-server` 1.1.16:
- `async-db`, `fortunes`: tinystruct's built-in DB layer is synchronous JDBC and there is no PostgreSQL database service in this benchmark profile for sync-only pooling without R2DBC/async drivers.
- `json-comp`: `NettyHttpServer` does not wire `HttpContentCompressor` into its pipeline.
- `8gbit`, `static-tls`, `spec`, and H2/H3/WS/gRPC: not supported by the current Netty module pipeline (`RequestBuilder` decodes bodies as UTF-8 strings, `HttpRequestHandler` short-circuits `OPTIONS` for CORS, and only HTTP/1.1 listeners are provided).

The server is started the way tinystruct's `bin/dispatcher` starts it:

```
java -cp target/classes:lib/* org.tinystruct.system.Dispatcher start \
     --import org.tinystruct.system.NettyHttpServer --import httparena.Benchmark --server-port 8080
```
