# muro-http

[muro-http](https://github.com/murolang/muro-http) is an HTTP/1.1 and HTTP/2
library written in [muro](https://github.com/murolang/muro). The books
(checked state machines) decide request framing, admission, keep-alive, HPACK
and HTTP/2 flow control; a C host owns the sockets and calls one handler per
request.

The endpoint handlers are in `src/` in this folder:

- `src/arena.c` is the handler. It routes every benchmark endpoint
  (`/baseline11`, `/baseline2`, `/pipeline`, `/echo`, `/spec`,
  `/spec/headers`, `/json/{count}` and `/static/<name>`) and starts the four
  listeners and their worker processes.
- `src/json_arena.c` and `src/json_arena.h` answer `/json` and
  `/json/{count}?m=`.
- `src/static_serve.c`, `src/static_http.c`, `src/static_cache.c` and their
  headers answer `/static/<name>`.
- `src/LICENSE` is the MIT license of those files.

These files are copied unchanged from muro-http at the commit pinned by
`MURO_HTTP_REF` in the Dockerfile (`examples/arena/arena.c`,
`examples/json/json_arena.{c,h}` and the static handler under
`examples/static/`), apart from a note at the top of each and a `#line 1`
directive that keeps the compiler's line numbers as in the originals. The
Dockerfile copies them over the copies in the checkout, so `make c/muro-arena`
builds them with the library's own rules and flags.

The Dockerfile fetches only the muro-http library at that pinned commit: the
books, the emitted C in `c/generated` and the C host that owns the sockets.
The generated C is committed in that repository, so the image needs a C
compiler and OpenSSL, not the muro compiler.

| Port | Protocol |
| --- | --- |
| 8080 | HTTP/1.1, gzip on |
| 8081 | HTTP/1.1 over TLS (ALPN `http/1.1`), gzip off |
| 8082 | HTTP/2 cleartext with prior knowledge only, gzip on |
| 8443 | HTTP/2 over TLS (ALPN `h2`, falls back to `http/1.1`), gzip on |

What the entry does:

- Every listener runs one worker process per CPU in the container's affinity
  mask (`MURO_HTTP_WORKERS` or `--workers` override). The library's default is
  one process, which is why the entry declares `"mode": "tuned"`.
- `src/arena.c` registers every benchmark route on the library's router
  (`/baseline11`, `/baseline2`, `/pipeline`, `/echo`, `/spec`,
  `/spec/headers`, `/json/:count` and `/static/*`), and the router book
  matches method and path. It reads the JSON count with `muro_http_param`
  and `a`, `b` and `m` with `muro_http_query_get`. The library also has a
  middleware pipeline (`muro_http_use`, `muro_http_route_use`), which this
  entry does not install. POST bodies are read through the library's
  request body accessors: `/baseline11` and `/baseline2` use
  `muro_http_body_copy` for a short body and `muro_http_body_take` when the
  body is streamed or does not fit that buffer, `/echo` uses
  `muro_http_body_take`, and `/spec/headers` uses `muro_http_body_discard`.
- `/json/{count}` is answered by `src/json_arena.c` and gzipped
  with libdeflate (level 1, bodies of 256 bytes and up).
- `/static/<name>` is served by the static handler in `src/` (`static_serve.c`,
  `static_http.c`, `static_cache.c`): files and their
  `.br` and `.gz` siblings are cached in the process, the cache follows the
  directory (inotify, with a stat on lookup otherwise), and a replaced file
  changes the next response.
- `/delay/{ms}` is registered on the router and answers 200 with `ms` as
  `text/plain` after `ms` milliseconds. The wait is the host's per-connection
  timer (`MuroHttpResponse.delay_ms`), so other connections keep being served.
  `ms` is 1 to 9 decimal digits and at most 600000; anything else is 400, and
  any other method is 405 with `Allow: GET`.
- Absolute-form request targets (`GET http://host/path HTTP/1.1`) are accepted on
  HTTP/1.1 and HTTP/1.0, as RFC 9112 §3.2.2 requires.

Not implemented by muro-http today: HTTP/3, gRPC, WebSocket on the HTTP port in
this entry, a Postgres client. The entry does not subscribe to the profiles
that need them.
