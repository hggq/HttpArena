# honig-gateway

The gateway profiles for [Honig](https://github.com/AlphaJack/honig), reported as `honig`. The server is built from
[`frameworks/honig`](../honig); this directory only holds the compose files and the edge configuration.

## Why a separate entry

`validate.sh` keeps an entry's standalone container running while it brings up the compose stacks. The main `honig`
entry serves h2 and HTTP/3 on 8443 itself, so a stack in the same entry could not bind its edge there.

## gateway-64 and gateway-h3

- **proxy:** stock `nginx:1.27-alpine`. Terminates TLS on 8443 with h1 and h2 (`proxy/`), plus h3 on 8443/udp for
  gateway-h3 (`proxy-h3/`). Serves `/static/*` from `/data/static` with the precompressed `.gz` sidecars, and proxies
  everything else to `127.0.0.1:8080` over pooled HTTP/1.1 keepalive
- `worker_processes` is `PROXY_WORKERS` (default 32), which must match the size of `PROXY_CPUSET`
- **server:** Honig with no certificates, so it listens in cleartext only; `/baseline2`, `/json/{count}` and
  `/async-db` are operations of `openapi.json`
- CPU split 16/16 physical cores by default; override with `PROXY_CPUSET` and `SERVER_CPUSET`

## production-stack

- **edge:** stock `nginx:1.27-alpine`. TLS and h2 on 8443, `/static/*` from disk, `/public/*` straight to the server,
  `/api/*` through `auth_request` to the shared authsvc on every call. `worker_processes` is `EDGE_WORKERS` (default
  30), which must match the size of `EDGE_CPUSET`
- **cache:** `redis:7-alpine` with the seed entrypoint and a health check
- **authsvc:** built unmodified from `frameworks/_shared/authsvc`
- **server:** Honig with `HONIG_API=gateway`, which serves the operations of `openapi-gateway.json` and the
  `X-User-Id` header that `openapi-gateway.overlay.json` declares. Cache-aside in process with moka: `item:{id}` for 1 s,
  `user:{id}` for 30 s; a write invalidates its item
