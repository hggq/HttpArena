"""Build-only training traffic. Use generated data; never bake answers into the server."""
import gzip
import http.client
import json
import os
import socket
import ssl
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import brotli


if sys.argv[1:] == ["--fixture"]:
    rows = [dict(id=i, name=f"Widget model {i}", category=f"category-{i % 8}",
                 price=100 + 7*i, quantity=i % 20 + 1, active=bool(i % 3),
                 tags=[f"tag-{(i+j) % 10}" for j in range(i % 3 + 1)],
                 rating=dict(score=i % 50 + 1, count=i + 20)) for i in range(1, 51)]
    Path("/data/dataset.json").write_text(json.dumps(rows))
    sys.exit(0)

port = int(os.environ["PORT"])
context = ssl.create_default_context(cafile="/certs/server.crt")

# The CLI waits on HTTP. TLS has its own listener and may not be ready yet.
for _ in range(100):
    try:
        with socket.create_connection(("127.0.0.1", 8081), timeout=1):
            break
    except ConnectionRefusedError:
        time.sleep(.1)
else:
    raise TimeoutError("training server did not listen on TLS port 8081")


def plain():
    return http.client.HTTPConnection("127.0.0.1", port, timeout=10)


def secure():
    return http.client.HTTPSConnection("127.0.0.1", 8081, timeout=10, context=context)


def request(conn, method, path, body=None, headers=None):
    conn.putrequest(method, path, skip_accept_encoding=True)
    for name, value in (headers or {}).items():
        conn.putheader(name, value)
    chunked = body is not None and not isinstance(body, bytes)
    if chunked:
        conn.putheader("Transfer-Encoding", "chunked")
    elif body is not None:
        conn.putheader("Content-Length", str(len(body)))
    conn.endheaders(body, encode_chunked=chunked)
    r = conn.getresponse()
    data = r.read()
    if r.status != 200:
        raise ValueError((method, path, r.status))
    return data, r.getheader("Content-Encoding")


def baseline(conn, i):
    a, b = i % 43, 13 + i % 7
    path = f"/baseline11?a={a}&b={b}"
    kind = i % 3
    if kind == 0:
        data, _ = request(conn, "GET", path)
    elif kind == 1:
        data, _ = request(conn, "POST", path, b"20")
    else:
        data, _ = request(conn, "POST", path, iter([b"20"]))
    assert int(data) == a + b + (20 if kind else 0)


conn = plain()
for i in range(300):
    baseline(conn, i)
conn.close()
for group in range(30):  # limited-conn retires the connection after ten requests
    conn = plain()
    for i in range(10):
        baseline(conn, group*10 + i)
    conn.close()

with socket.create_connection(("127.0.0.1", port), timeout=10) as s, s.makefile("rb") as f:
    for _ in range(16):
        s.sendall(b"GET /pipeline HTTP/1.1\r\nHost: localhost\r\n\r\n" * 16)
        for _ in range(16):
            assert f.readline().split()[1] == b"200"
            headers = http.client.parse_headers(f)
            assert int(headers["Content-Length"]) == 2 and f.read(2) == b"ok"


def delays(_):
    conn = plain()
    for _ in range(12):
        assert request(conn, "GET", "/delay/10")[0] == b"10"
    conn.close()


with ThreadPoolExecutor(max_workers=12) as pool:
    list(pool.map(delays, range(12)))

pairs = [(1, 3), (5, 7), (10, 2), (15, 5), (25, 4), (40, 8), (50, 6)]
for connection, compress in [(plain, False), (plain, True), (secure, False)]:
    conn = connection()
    for _ in range(18):
        for n, m in pairs[-3:] if compress else pairs:
            data, encoding = request(conn, "GET", f"/json/{n}?m={m}",
                                     headers={"Accept-Encoding": "gzip, br"} if compress else {})
            if compress:
                data = {"gzip": gzip.decompress, "br": brotli.decompress}[encoding](data)
            obj = json.loads(data)
            assert obj["count"] == len(obj["items"]) == n
            item = obj["items"][-1]
            assert item["total"] == item["price"] * item["quantity"] * m
    conn.close()

conn = secure()
for i in range(96):
    body = bytes([(i+j) % 256 for j in range(256)]) * 40
    assert request(conn, "POST", "/echo", body, {"Content-Type": "application/octet-stream"})[0] == body
conn.close()
