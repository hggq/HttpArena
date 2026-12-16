# fib (WebSocket)

WebSocket echo on [fib](https://github.com/lesismal/fib)'s `websocket` package, the WebSocket
side of the [`fib`](../fib) entry.

## Stack

- **Language:** Go 1.27.3 (fib's own `go.mod` requires it)
- **Framework:** fib `websocket` package, no dependencies beyond the standard library
- **Build:** `golang:1.27.3-alpine`, static binary on `scratch`

## Endpoint

| Endpoint | Description |
|----------|-------------|
| `/ws` on 8080 | Echoes every text and binary message back with its opcode |

## Notes

- **Configuration**: `fib.DefaultConfig()` and `websocket.NewHandler`, served from this one
  process: `run` binds `:8080` on an engine sized to the container's CPUs, and SIGINT and
  SIGTERM cancel the context that stops it.
- The entry opts into HttpArena's `/resilience` suite (`"resilience": true` in `meta.json`);
  its four WebSocket attacks run against `/ws`. The parser-differential attacks post to
  `/parse`, which this entry does not serve, but its connection handler answers a
  non-handshake request with 400 rather than 404, so the suite cannot tell the path is
  absent and those six read survived rather than no-endpoint. For the suite's 4 GiB box a
  message is capped at 64 KiB, handshake headers at 16 KiB, a connection's send queue at
  64 KiB and the engine's pending total at 256 MiB.
- fib's `websocket.ServerHandler` is a connection handler of its own rather than a route on
  the HTTP handler: it answers the upgrade on the engine's connections and then parses frames
  from the buffer the event loop read into. A message is echoed with `WriteMessage` on the
  loop that read it, with no goroutine per connection. A request to `/ws` that is not an upgrade
  gets 400, and any other path gets 404.
- The handler sets no `Open` callback and no `CheckOrigin`, so fib validates the handshake
  without building an `*http.Request` for it.
