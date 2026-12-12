"""The json profile: its corpus (scripts/json_bodies.py), the contract it
shares with validation and the load-time check (transform, fill, split), the
check itself (scripts/json_checker.py), and how the gcannon adapter
(scripts/lib/tools/gcannon.sh) runs and reads it."""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "scripts/lib/tools/gcannon.sh"
CHECKER = ROOT / "scripts/json_checker.py"

_spec = importlib.util.spec_from_file_location("json_bodies", ROOT / "scripts/json_bodies.py")
bodies = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bodies)


def adapter(script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(ADAPTER)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


class RngTests(unittest.TestCase):
    def test_the_same_numbers_everywhere(self):
        # pinned: a change here changes every corpus made from it
        r = bodies.Rng(42)
        self.assertEqual([r.randint(0, 10**6) for _ in range(5)], [777587, 167678, 292134, 360910, 39877])
        self.assertEqual(r.random(), 0.8682280765465323)

    def test_same_seed_same_stream(self):
        a, b = bodies.Rng(7), bodies.Rng(7)
        self.assertEqual([a.getrandbits(100) for _ in range(20)], [b.getrandbits(100) for _ in range(20)])


class CorpusTests(unittest.TestCase):
    def test_the_first_requests_are_the_corpus_measured(self):
        # the whole corpus is checked against CORPUS_FINGERPRINT when it is
        # written; its first 64 requests here, which take a second
        self.assertEqual(bodies.fingerprint(bodies.request(i) for i in range(64)),
                         "cdbfca8d5f2951c4e0cabea6020bbc360385dab7ecd56897193861e045735788")

    def test_a_request(self):
        for i in (0, 1, 22, 23, 100):
            t = bodies.request(i)
            head, _, body = t.partition(b"\r\n\r\n")
            self.assertTrue(head.startswith(b"POST /json?k={RAND:100000000:999999999} HTTP/1.1\r\n"))
            # the placeholders are filled with numbers as wide as the ones they
            # stood for in the document, so Content-Length is the filled body's
            k, doc, filled = bodies.split(bodies.fill(t, bodies.Rng(i)))
            self.assertIn(b"Content-Length: %d" % len(filled), head)
            self.assertEqual(len(filled), bodies.SIZES[i % len(bodies.SIZES)] * 1024)
            self.assertTrue(100000000 <= k <= 999999999)
            self.assertLessEqual(bodies.depth(doc), bodies.MAX_DEPTH)
            self.assertIsInstance(doc, (dict, list))

    def test_no_two_fills_are_the_same_bytes(self):
        t = bodies.request(5)
        self.assertNotEqual(bodies.fill(t, bodies.Rng(1)), bodies.fill(t, bodies.Rng(2)))

    def test_a_corpus_is_checked_byte_for_byte_and_alone(self):
        # corpus_ok hashes the files themselves, and wants nothing else there
        # that gcannon's --raw-dir would send; a stand-in fingerprint over two
        # requests keeps this fast
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d)
            first = [bodies.request(0), bodies.request(1)]
            old = (bodies.CORPUS_SIZE, bodies.CORPUS_FINGERPRINT)
            try:
                bodies.CORPUS_SIZE, bodies.CORPUS_FINGERPRINT = 2, bodies.fingerprint(first)
                self.assertFalse(bodies.corpus_ok(out))
                (out / "stray.txt").write_text("sent too")
                self.assertEqual(bodies.write_corpus(out), bodies.CORPUS_FINGERPRINT)
                self.assertEqual(sorted(p.name for p in out.iterdir()), ["0000.raw", "0001.raw"])
                self.assertTrue(bodies.corpus_ok(out))
                (out / ".hidden").write_text("gcannon skips it")
                (out / "sub").mkdir()
                self.assertTrue(bodies.corpus_ok(out))
                (out / "extra.raw").write_bytes(first[0])
                self.assertFalse(bodies.corpus_ok(out))
                (out / "extra.raw").unlink()
                (out / "0001.raw").write_bytes(first[1].replace(b"Host", b"host"))
                self.assertFalse(bodies.corpus_ok(out))
            finally:
                bodies.CORPUS_SIZE, bodies.CORPUS_FINGERPRINT = old


class TransformTests(unittest.TestCase):
    def test_reversed_then_rotated(self):
        abcd = ["a", "b", "c", "d"]
        self.assertEqual(bodies.transform(abcd, 0), ["d", "c", "b", "a"])
        self.assertEqual(bodies.transform(abcd, 1), ["a", "d", "c", "b"])
        self.assertEqual(bodies.transform(abcd, 2), ["b", "a", "d", "c"])
        self.assertEqual(bodies.transform(abcd, 5), bodies.transform(abcd, 1))
        self.assertEqual(bodies.transform([], 3), [])
        self.assertEqual(bodies.transform([9], 3), [9])

    def test_every_depth_objects_kept(self):
        doc = {"version": 4, "tags": ["a", "b", "c", "d"],
               "orders": [{"uid": 482913077, "lines": [1, 2, 3]}, {"uid": 731004512, "lines": []}]}
        self.assertEqual(bodies.transform(doc, 2),
                         {"version": 4, "tags": ["b", "a", "d", "c"],
                          "orders": [{"uid": 731004512, "lines": []}, {"uid": 482913077, "lines": [2, 1, 3]}]})

    def test_types_count(self):
        self.assertIsNone(bodies.differs([1, 2.5, "x", None, True], [1, 2.5, "x", None, True]))
        self.assertIsNotNone(bodies.differs([1.0], [1]))
        self.assertIsNotNone(bodies.differs([True], [1]))
        self.assertIsNotNone(bodies.differs({}, []))


class _Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    honest = True

    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        k = int(parse_qs(urlparse(self.path).query)["k"][0])
        out = json.dumps(bodies.transform(json.loads(raw), k if self.honest else 0)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class CheckerTests(unittest.TestCase):
    def run_checker(self, honest):
        handler = type("H", (_Server,), {"honest": honest})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as d:
            for i in range(4):
                pathlib.Path(d, f"{i:04d}.raw").write_bytes(bodies.request(i))
            r = subprocess.run([sys.executable, str(CHECKER), "--corpus", d, "--port", str(server.server_address[1]),
                                "--delay", "0.2", "--", sys.executable, "-c", "import time; print('gcannon'); time.sleep(1.5)"],
                               capture_output=True, text=True, check=False)
        server.shutdown()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("gcannon", r.stdout)
        line = [l for l in r.stdout.splitlines() if l.startswith("JSONCHECK ")][-1]
        return json.loads(line[len("JSONCHECK "):])

    def test_right_answers(self):
        v = self.run_checker(honest=True)
        self.assertGreater(v["checked"], 5)
        self.assertEqual((v["wrong"], v["errors"]), (0, 0))

    def test_wrong_answers_are_caught(self):
        v = self.run_checker(honest=False)
        self.assertGreater(v["wrong"], 5)
        self.assertIn("with k=", v["first_wrong"])


class AdapterTests(unittest.TestCase):
    def test_args(self):
        r = adapter('PORT=8080 THREADS=64 REQUESTS_DIR=/req gcannon_build_args json 4096 1 15s 25')
        self.assertEqual(r.returncode, 0, r.stderr)
        line = " ".join(r.stdout.split("\n"))
        for want in ("--raw-dir /req/json", "--seed 2026", "-c 4096", "-r 25", "-d 15s"):
            self.assertIn(want, line)
        self.assertNotIn("--raw ", line)

    def verdict(self, **v):
        out = "gcannon output\n2xx=1000\nJSONCHECK " + json.dumps({"checked": 0, "wrong": 0, "errors": 0, **v})
        return adapter('_gcannon_json_check "$OUT"', OUT=out)

    def test_a_run_with_every_answer_right_counts(self):
        r = self.verdict(checked=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("300 answers checked", r.stderr)

    def test_one_wrong_answer_and_the_run_does_not_count(self):
        r = self.verdict(checked=300, wrong=1, first_wrong="request 0042.raw with k=7: $[0] differs")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("1 of 300", r.stderr)

    def test_too_few_answers_and_the_run_does_not_count(self):
        r = self.verdict(checked=3)
        self.assertNotEqual(r.returncode, 0)

    def test_no_verdict_and_the_run_does_not_count(self):
        r = adapter('_gcannon_json_check "$OUT"', OUT="Usage: gcannon <url> -c <conns>")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
