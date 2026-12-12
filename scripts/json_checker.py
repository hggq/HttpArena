#!/usr/bin/env python3
"""Check the json profile's answers while the benchmark runs.

    json_checker.py --corpus DIR --port PORT -- <gcannon command...>

Validation checks a server at rest. This checks it under the benchmark's own
load, with requests it cannot tell from gcannon's: the same templates from the
corpus (DIR, scripts/json_bodies.py), the same request line and headers, the
placeholders filled the same way (fixed-width random numbers), 25 requests on
a connection and then a new one, as gcannon's -r 25 does. Every answer is
read strictly and compared, value by value and with its type, to the document
the request carried, transformed by its k (json_bodies.transform). A server
that answers correctly when validated and differently under load is caught
here: a cached answer, a skipped parse, a load-generator check.

gcannon runs as a child; its stdout and stderr pass through. The checks start
a second after gcannon and stop when it exits, at most RATE a second, so they
add nothing a server would notice. The last line on stdout is the verdict:

    JSONCHECK {"checked": N, "wrong": W, "errors": E, "first_wrong": "...", ...}

The exit status is gcannon's.
"""
import argparse
import importlib.util
import json
import os
import random
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

_spec = importlib.util.spec_from_file_location("json_bodies", Path(__file__).with_name("json_bodies.py"))
bodies = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bodies)

PER_CONNECTION = 25      # gcannon's -r for the profile
TIMEOUT = 10.0           # one answer under full load


class Closed(Exception):
    """The server closed the connection before a whole answer."""


def read_answer(sock, buf: bytearray):
    """One HTTP/1.1 response from sock: (status, headers, body). buf carries
    what was read past the previous response."""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(65536)
        if not chunk:
            raise Closed("closed before the headers")
        buf += chunk
    head, _, rest = bytes(buf).partition(b"\r\n\r\n")
    del buf[:]
    buf += rest
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    if "chunked" in headers.get("transfer-encoding", "").lower():
        body = bytearray()
        while True:
            while b"\r\n" not in buf:
                chunk = sock.recv(65536)
                if not chunk:
                    raise Closed("closed inside a chunked body")
                buf += chunk
            size_line, _, rest = bytes(buf).partition(b"\r\n")
            size = int(size_line.split(b";")[0], 16)
            del buf[:]
            buf += rest
            while len(buf) < size + 2:
                chunk = sock.recv(65536)
                if not chunk:
                    raise Closed("closed inside a chunk")
                buf += chunk
            body += buf[:size]
            del buf[:size + 2]
            if size == 0:
                return status, headers, bytes(body)
    length = int(headers.get("content-length", "0"))
    while len(buf) < length:
        chunk = sock.recv(65536)
        if not chunk:
            raise Closed("closed inside the body")
        buf += chunk
    body = bytes(buf[:length])
    del buf[:length]
    return status, headers, body


class Checker:
    def __init__(self, corpus: Path, host: str, port: int, rate: float):
        self.templates = [p.read_bytes() for p in sorted(corpus.glob("*.raw"))]
        if not self.templates:
            raise SystemExit(f"json_checker: no *.raw requests in {corpus}")
        self.host, self.port, self.gap = host, port, 1.0 / rate
        self.rng = random.Random(int.from_bytes(os.urandom(8), "big"))
        self.checked = self.wrong = self.errors = 0
        self.first_wrong = self.first_error = None
        self.stop = threading.Event()

    def one(self, sock, buf, raw: bytes, index: int):
        k, doc, _ = bodies.split(raw)
        sock.sendall(raw)
        status, headers, body = read_answer(sock, buf)
        problem = None
        if status != 200:
            problem = f"status {status}: {body[:120]!r}"
        elif "application/json" not in headers.get("content-type", "").lower():
            problem = f"Content-Type {headers.get('content-type')!r}"
        else:
            try:
                problem = bodies.differs(bodies.parse(body), bodies.transform(doc, k))
            except ValueError as e:
                problem = f"the answer is not JSON ({e}): {body[:120]!r}"
        self.checked += 1
        if problem:
            self.wrong += 1
            if self.first_wrong is None:
                self.first_wrong = f"request {index:04d}.raw with k={k}: {problem}"
        return "close" not in headers.get("connection", "").lower()

    def run(self):
        while not self.stop.is_set():
            try:
                with socket.create_connection((self.host, self.port), timeout=TIMEOUT) as sock:
                    sock.settimeout(TIMEOUT)
                    buf = bytearray()
                    for _ in range(PER_CONNECTION):
                        if self.stop.is_set():
                            return
                        index = self.rng.randrange(len(self.templates))
                        raw = bodies.fill(self.templates[index], self.rng)
                        started = time.monotonic()
                        if not self.one(sock, buf, raw, index):
                            break
                        self.stop.wait(max(0.0, self.gap - (time.monotonic() - started)))
            except (OSError, Closed, ValueError) as e:
                self.errors += 1
                if self.first_error is None:
                    self.first_error = f"{type(e).__name__}: {e}"
                self.stop.wait(0.2)

    def verdict(self) -> dict:
        return {"checked": self.checked, "wrong": self.wrong, "errors": self.errors,
                "first_wrong": self.first_wrong, "first_error": self.first_error}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True, type=Path)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--rate", type=float, default=40.0, help="checks a second, at most")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds after gcannon starts")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("give the gcannon command after --")

    checker = Checker(a.corpus, a.host, a.port, a.rate)
    gcannon = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    out = []
    reader = threading.Thread(target=lambda: out.append(gcannon.stdout.read()), daemon=True)
    reader.start()
    if gcannon.poll() is None and not checker.stop.wait(a.delay):
        worker = threading.Thread(target=checker.run, daemon=True)
        worker.start()
        gcannon.wait()
        checker.stop.set()
        worker.join(TIMEOUT + 1)
    code = gcannon.wait()
    reader.join()
    sys.stdout.buffer.write(out[0] if out else b"")
    sys.stdout.write("\nJSONCHECK " + json.dumps(checker.verdict()) + "\n")
    sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
