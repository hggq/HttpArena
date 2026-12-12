# Bootgly

A dependency-free PHP 8.4+ framework with its own non-blocking HTTP server (HTTP Server CLI),
router, middlewares and async PostgreSQL driver — all in pure PHP, no extensions required.

https://github.com/bootgly/bootgly
https://bootgly.com

## Stack

- **Language:** PHP 8.4
- **Engine:** Bootgly HTTP Server CLI (one worker per core)
- **Image:** the official `bootgly/bootgly.kit` image, with this entry's project baked into `projects/`

## Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/pipeline` | GET | Returns `ok` (plain text) |
| `/baseline2` | GET | Sums the query parameter values (HTTP/2 on :8443 and h2c on :8082) |
| `/baseline11` | GET | Sums the query parameter values |
| `/baseline11` | POST | Sums the query parameters + the request body (Content-Length or chunked) |
| `/json/{count}?m=N` | GET | First `count` dataset items with `total = price × quantity × m`; gzip through the `Compression` middleware when asked |
| `/async-db?min=X&max=Y&limit=N` | GET | Price-range query on PostgreSQL through the async `Database` response resource |
| `/fortunes` | GET | Reads all `fortune` rows from PostgreSQL, appends the runtime row, sorts ordinally by message and renders `views/fortunes.template.php` through `Response->View` |
| `/echo` | POST | Returns the request body verbatim (`application/octet-stream`) |
| `/static/{file}` | GET, HEAD | Files from the mounted `/data/static`, read from disk per request by the Web platform's `Statics` handler (404 when missing) |
| `/ws` | GET (upgrade) | WebSocket echo on :8080: each text or binary message comes back as it arrived |
| `/spec` | GET, HEAD, POST, OPTIONS | Compliance route on :8080, :8443 and :8082: `spec ok` (plain text), the POST body verbatim, `Allow` on OPTIONS |
| `/spec/headers` | GET, POST | Every request header as the server stored it, one `Name: Value` line per value |

The project lives in `projects/HttpArena/`: `HttpArena.Project.php` boots the servers,
`router/HttpArena.SAPI.php` holds the routes and `configs/database/` maps `DATABASE_URL` and
`DATABASE_MAX_CONN` (split across the workers' pools). The same router serves four listeners: the
plain one on :8080 (HTTP/1.1, and HTTP/2 with prior knowledge) launches the others as daemons —
:8082 (h2c) always, and, when `/certs` is mounted, :8081 (HTTPS, HTTP/1.1 only) and :8443 (HTTPS,
ALPN `h2`, `http/1.1`) — and starts only once each of them answers a request, exiting with an
error when one does not. `static` is a link to `/data/static`, the folder the `Statics` handler
is jailed to. `/ws` upgrades the connection on the HTTP server's own port to a WebSocket session
of an `Upgrade` endpoint (the framework's own handshake, session engine and frame codec, with its
default limits); the endpoint is built at the top of the router file, before the workers fork.
