#!/usr/bin/env python3
"""Validation for the json profile: POST /json?k=<k> over HTTP/1.1.

The body is a JSON document whose structure the server does not know in
advance. The server parses it into its dynamic JSON type, reorders every array
in it by k (json_bodies.transform: reversed, then rotated right by k) and
sends the document back. The documents here are drawn on every run, each with
a structure of its own, from the generator the benchmark's bodies come from
(scripts/json_bodies.py), and a sample of the benchmark's own bodies goes too.

Every value is compared, with its type: 1.0 is not 1, true is not 1, "1" is
not 1 and {} is not []. What the checks are after, beyond the round trip:

  - answers kept from an earlier request: the same body under other k, bodies
    that differ only in their last value, many at once on other connections
  - a response copied from the request: the arrays move, and escaped letters
    must come back decoded
  - a parser that is not strict: the JSONTestSuite cases
    (scripts/json-test-suite/, github.com/nst/JSONTestSuite): every n_ case
    must get a 4xx, every y_ case within the profile's contract must round
    trip, and no case, i_ ones included, may take the server down

Usage: python3 validate-json.py [host] [port]
  Defaults: localhost 8080. VALIDATE_JSON_SEED=<n> replays a run's documents.
  Exit code 0 = all passed, 1 = failures
"""
import http.client
import importlib.util
import json
import os
import random
import re
import sys
import threading
from pathlib import Path

HOST = sys.argv[1] if len(sys.argv) > 1 else "localhost"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080

_spec = importlib.util.spec_from_file_location("json_bodies", Path(__file__).with_name("json_bodies.py"))
bodies = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bodies)

SUITE = Path(__file__).resolve().parent / "json-test-suite" / "test_parsing"
# The largest body an entry has to take (docs: test-profiles/h1/json/implementation).
CEILING = 1024 * 1024
K_MAX = 999_999_999

# Strings a serializer has to escape, or carry through as UTF-8. The last one
# holds a backslash and "u0041" as text: it must not be decoded a second time.
HARD_STRINGS = [
    'say "hi"', "back\\slash", "a/b", "tab\there", "line\nbreak", "cr\rlf", "ctrl \x01 \x1f",
    "nul \x00 byte", "del \x7f", "separators    ", "Ünïcödé", "价格表", "🚀 rocket",
    "family 👨‍👩‍👧 and 👍🏽", 'all "of" \\ them\r\n é 🚀', "", " ", "\\u0041 stays as typed",
]
# Keys a dictionary, a case-insensitive map or an object-as-array gets wrong.
KEY_CASES = [
    "", " ", "Name", "name", "NAME", "constructor", "toString", "hasOwnProperty", "valueOf",
    "名前", "clé", "🚀", 'quo"te', "back\\slash", "tab\tkey", "line\nkey", "a.b", "a/b",
    "$id", "$ref", "$type", "@type", "-1", "1.5", "true", "null",
]
# Integers past 32 bits and up to 2^53 - 1: 16 digits, exact in a double.
INTEGERS = [0, 1, -1, 7, -42, 2**31, -(2**31) - 5, 2**32 + 1, 10**15 + 7, bodies.SAFE_INT, -bodies.SAFE_INT]
# Numbers with a fraction: they must come back as the same double.
FLOATS = [
    0.5, -0.25, 12.01, 1234.5678, 0.1, 0.30000000000000004, 1.0000000000000002,
    123456.78901234567, -98765.4321, 3.25e-07, -2.5e-05, 9007199254740.5,
]

PASS = 0
FAIL = 0


def result(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS [{label}]{' (' + detail + ')' if detail else ''}")
    else:
        FAIL += 1
        print(f"  FAIL [{label}]{': ' + detail if detail else ''}")


def post(body: bytes, k=0, conn=None):
    """POST /json?k=<k>: (status, content type, body, whether the server closes the connection).

    Over a fresh connection, unless one is given."""
    own = conn is None
    conn = conn or http.client.HTTPConnection(HOST, PORT, timeout=30)
    try:
        conn.request("POST", f"/json?k={k}", body=body, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, response.getheader("Content-Type") or "", response.read(), response.will_close
    finally:
        if own:
            conn.close()


def answer(status, raw, doc, k, size):
    """What is wrong with the answer to `doc` under k, or None."""
    if status != 200:
        return f"status {status} for a {size}-byte body: {raw[:120]!r}"
    try:
        got = bodies.parse(raw)
    except ValueError as e:
        return f"the response is not JSON ({e}): {raw[:120]!r}"
    d = bodies.differs(got, bodies.transform(doc, k))
    return f"{d} (k={k})" if d else None


def round_trip(doc, text=None, k=None, rng=None, conn=None):
    """Send `doc` (or the JSON `text` given for it) under k and compare the answer. None, or what was wrong."""
    if k is None:
        k = rng.randint(0, K_MAX)
    body = text if text is not None else bodies.encode(doc)
    status, _, raw, _ = post(body, k, conn)
    return answer(status, raw, doc, k, len(body))


def shuffled(v, rng):
    """The same value with every object's keys in a random order."""
    if isinstance(v, dict):
        keys = list(v)
        rng.shuffle(keys)
        return {k: shuffled(v[k], rng) for k in keys}
    if isinstance(v, list):
        return [shuffled(x, rng) for x in v]
    return v


def alive(rng):
    """None if the server still answers a small document correctly, else what happened."""
    try:
        return round_trip({"alive": [1, 2, 3], "n": 4}, rng=rng)
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"


def in_contract(raw: bytes):
    """The document a JSONTestSuite y_ case holds, if it is one the profile
    sends (an object or array, no key twice, integers within SAFE_INT written
    as integers, other numbers with a fraction and not whole); else None."""
    ints_ok = [True]

    def as_int(s):
        v = int(s)
        if abs(v) > bodies.SAFE_INT:
            ints_ok[0] = False
        return v

    def as_float(s):
        v = float(s)
        if "." not in s or v != v or v in (float("inf"), float("-inf")) or v == int(v):
            ints_ok[0] = False
        return v

    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=bodies._object,
                         parse_constant=bodies._constant, parse_int=as_int, parse_float=as_float)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, (dict, list)) or not ints_ok[0]:
        return None
    try:
        raw.decode("utf-8").encode("utf-8", "strict")
        json.dumps(doc, ensure_ascii=False).encode("utf-8", "strict")   # no lone surrogates
    except UnicodeError:
        return None
    return doc


def checked(label, fn):
    """Run one check; a connection error is that check's failure, not the script's."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        result(label, False, f"{type(e).__name__}: {e}")


def main():
    seed = int(os.environ.get("VALIDATE_JSON_SEED") or random.SystemRandom().randrange(1 << 32))
    rng = random.Random(seed)
    print(f"  [info] documents from seed {seed} (VALIDATE_JSON_SEED={seed} replays them)")

    def documents():
        # Ten structures drawn on the spot, every wrapper style, one record up
        # to a quarter MiB, keys in a random order, non-ASCII sent as UTF-8 in
        # half of them and as \u escapes in the other half.
        plans = [dict(records=1), dict(size=rng.randint(2_000, 6_000)), dict(size=rng.randint(6_000, 24_000)),
                 dict(size=rng.randint(24_000, 96_000)), dict(size=rng.randint(96_000, 256_000))]
        largest = 0
        for n in range(10):
            ascii = n % 2 == 1
            doc = bodies.document(rng, style=bodies.STYLES[n % len(bodies.STYLES)], ascii=ascii, **plans[n % len(plans)])
            doc = shuffled(doc, rng)
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text, rng=rng)
            if problem:
                return result("json round trip", False, f"{problem}; document {n + 1} of 10, {len(text)} bytes")
            largest = max(largest, len(text))
        result("json round trip", True, f"10 structures drawn on the spot, up to {largest:,} bytes, every value compared")

    def benchmark():
        # The benchmark's own requests, filled the way gcannon fills them
        picks = rng.sample(range(bodies.CORPUS_SIZE), 32)
        for i in picks:
            k, doc, body = bodies.split(bodies.fill(bodies.request(i), rng))
            problem = round_trip(doc, body, k)
            if problem:
                return result("json benchmark bodies", False, f"request {i:04d} of the corpus: {problem}")
        result("json benchmark bodies", True, f"32 of the corpus's {bodies.CORPUS_SIZE} requests, "
                                               "placeholders filled as gcannon fills them")

    def arrays_by_k():
        doc = {"lengths": [list(range(n)) for n in range(10)],
               "nested": [[1, [2, 3, [4, 5, 6]], 7], [], [[[]]], [{"in": [8, 9]}, {"in": []}]],
               "objects": [{"a": [1, 2]}, {"b": [3]}, {"c": [4, 5, 6, 7]}],
               "mixed": [None, True, 1, "1", 1.5, {}, [], {"x": [None, False]}]}
        for k in (0, 1, 2, 3, 5, 7, 2520, 999_999_937, K_MAX, rng.randint(0, K_MAX)):
            problem = round_trip(doc, k=k)
            if problem:
                return result("json arrays by k", False, problem)
        result("json arrays by k", True, "arrays of 0 to 9 elements, nested and in objects, under ten k: "
                                         "0, 1, 2, 3, 5, 7, 2520, a large prime, the largest, one drawn")

    def k_every_request():
        doc = bodies.document(rng, records=6)
        body = bodies.encode(doc)
        conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
        try:
            for k in (5, 6, 5, 0, rng.randint(0, K_MAX), 1, 5):
                status, _, raw, _ = post(body, k, conn)
                problem = answer(status, raw, doc, k, len(body))
                if problem:
                    return result("json k on every request", False, f"one body, k changing on one connection: {problem}")
        finally:
            conn.close()
        result("json k on every request", True, "one body seven times on one connection, k changing: "
                                                "every answer by its own k")

    def no_stale():
        # Two bodies the same but for their very last value, and the same
        # bytes twice under other k: an answer kept from the last request, or
        # keyed on part of the body, gives one of them the other's answer.
        doc = bodies.document(rng, records=8, style="array")
        other = json.loads(json.dumps(doc))
        other[-1]["tail"] = 2
        doc[-1]["tail"] = 1
        for d in (doc, other, doc, other):
            problem = round_trip(d, k=3)
            if problem:
                return result("json no stale answers", False, problem)
        result("json no stale answers", True, "bodies differing only in their last value, alternating: "
                                              "each answered with its own")

    def concurrent():
        docs = [bodies.document(rng, size=rng.randint(2_000, 24_000)) for _ in range(32)]
        ks = [rng.randint(0, K_MAX) for _ in docs]
        problems = [None] * len(docs)

        def one(i):
            try:
                problems[i] = round_trip(docs[i], k=ks[i])
            except Exception as e:  # noqa: BLE001
                problems[i] = f"{type(e).__name__}: {e}"
        threads = [threading.Thread(target=one, args=(i,)) for i in range(len(docs))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        bad = [(i, p) for i, p in enumerate(problems) if p]
        result("json concurrent", not bad, f"request {bad[0][0] + 1} of 32: {bad[0][1]}" if bad
               else "32 documents at once on 32 connections, each with its own k, each answered with its own")

    def content_type():
        status, ctype, _, _ = post(bodies.encode(bodies.document(rng, records=1)), rng.randint(0, K_MAX))
        result("json Content-Type", status == 200 and "application/json" in ctype.lower(),
               f"status {status}, Content-Type '{ctype}'")

    def root_array():
        doc = bodies.document(rng, records=2, style="array") + [
            7, -3, "7", None, True, False, 2.5, [], {}, [1, [2, [3, "4"]]], {"n": 5}]
        problem = round_trip(doc, rng=rng)
        result("json root array", not problem, problem or "an array at the root, every kind of value in it")

    def empty():
        for doc in ({}, []):
            problem = round_trip(doc, rng=rng)
            if problem:
                return result("json empty documents", False, f"{json.dumps(doc)}: {problem}")
        result("json empty documents", True, "{} and [] answered with {} and []")

    def any_value():
        # The same key holding every type in turn, numbers in strings, and empty
        # objects and arrays where a serializer may confuse the two or drop them.
        kinds = [1, "1", 1.5, True, False, None, {}, [], {"w": 2}, [3, "3", None, 4.25], "", 0, -12]
        doc = {
            "rows": [{"v": v, "row": i} for i, v in enumerate(kinds)],
            "strings": {"int": "42", "negative": "-7", "fraction": "3.5", "exponent": "1e5",
                        "true": "true", "null": "null", "zero": "0", "hex": "0x1F"},
            "empty": {"object": {}, "array": [], "in_array": [{}, [], [[]], [{}]], "deep": {"a": {"b": {}}}},
            "mixed": [None, True, 0, "0", 0.5, [None], {"x": None}, [[], {}]],
        }
        problem = round_trip(doc, rng=rng)
        result("json any value anywhere", not problem,
               problem or "one key holding every type in turn, numbers in strings, null, booleans, {} and []")

    def keys():
        obj = {k: rng.randint(1, 1000) for k in KEY_CASES}
        obj["k" * 1000] = rng.randint(1, 1000)
        doc = {"keys": obj,
               # only "0", "1", "2": a PHP array would turn this object into a list
               "sequential": {"0": "zero", "1": 1, "2": [2]},
               "nested": {"Name": {"name": 1}, "name": [{"NAME": 2}]}}
        for ascii in (False, True):
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text, rng=rng)
            if problem:
                how = "as \\u escapes" if ascii else "as UTF-8"
                return result("json keys", False, f"{problem}, non-ASCII sent {how}")
        result("json keys", True, 'empty, case-only differences (Name, name, NAME), "0" "1" "2", non-ASCII, '
                                  "escapes, $ref and a 1,000-character key")

    def integers():
        # 16 digits at the top, just under 2^53: past 32 bits, past a 14-digit
        # %g, and still exact in a double.
        doc = {"values": INTEGERS, "named": {f"i{i}": v for i, v in enumerate(INTEGERS)},
               "nested": [[bodies.SAFE_INT], {"x": -bodies.SAFE_INT}]}
        problem = round_trip(doc, rng=rng)
        result("json integers", not problem,
               problem or f"0 to ±{bodies.SAFE_INT:,} (2^53 - 1), back exactly and still integers")

    def floats():
        doc = {"values": FLOATS, "named": {f"f{i}": v for i, v in enumerate(FLOATS)},
               "drawn": [bodies.number(rng, s) for s in bodies.FLOAT_STYLES for _ in range(5)]}
        # Exponents written the ways JSON allows, none of them a whole number.
        text = (json.dumps(doc, separators=(",", ":"))[:-1] + ',"exponents":[2.5E-3,-1.5e-7,7.5e-1,1.255E+2]}').encode()
        want = dict(doc, exponents=[0.0025, -1.5e-07, 0.75, 125.5])
        problem = round_trip(want, text, rng=rng)
        result("json fractions", not problem,
               problem or "17-digit doubles, small and negative ones, exponents: back as the same doubles")

    def strings():
        doc = {"values": HARD_STRINGS, "named": {f"s{i}": s for i, s in enumerate(HARD_STRINGS)},
               "long": "x" * 60_000 + "é" * 20_000 + "🚀" * 20_000}
        for ascii in (False, True):
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text, rng=rng)
            if problem:
                how = "as \\u escapes" if ascii else "as UTF-8"
                return result("json strings", False, f"{problem}, non-ASCII sent {how}")
        result("json strings", True, "quotes, backslashes, control characters, \\u0000, U+2028, emoji sequences "
                                     "and a 100,000-character string, as UTF-8 and as \\u escapes")

    def decoded():
        # Letters written as escapes, in keys and in values: a serializer writes
        # them back as letters; a response copied from the request keeps them.
        text = b'{"\\u0043ity":"\\u0041rena","list":["\\u0041\\u0042\\u0043",{"\\u0041":"\\u0043opy"}],"n":3}'
        want = {"City": "Arena", "list": ["ABC", {"A": "Copy"}], "n": 3}
        k = rng.randint(0, K_MAX)
        status, _, raw, _ = post(text, k)
        problem = answer(status, raw, want, k, len(text))
        if not problem and re.search(rb"\\u004[123]", raw):
            problem = "the escapes came back as they were sent: the response was copied, not serialized"
        result("json strings are decoded", not problem, problem or "\\u0041rena was read as Arena and written as such")

    def nesting():
        def level(d):
            if d == bodies.MAX_DEPTH:
                return 7
            if d % 2 == 0:
                return {"depth": d, "f": 0.5, "next": level(d + 1)}
            return [d, 0.25, level(d + 1)]
        problem = round_trip(level(0), rng=rng)
        result("json nesting", not problem,
               problem or f"{bodies.MAX_DEPTH} levels of objects and arrays, an integer and a fraction at every one")

    def wide_and_long():
        doc = {"wide": {f"k{i:04d}": i for i in range(2000)},
               "long": [rng.randint(-1000, 1000) for _ in range(20000)]}
        problem = round_trip(doc, rng=rng)
        result("json wide and long", not problem, problem or "an object of 2,000 keys and an array of 20,000 integers")

    def formatting():
        doc = shuffled(bodies.document(rng, records=5), rng)
        text = json.dumps(doc, ensure_ascii=False, indent="\t", separators=(" ,", " : "))
        text = ("\r\n \t" + text.replace("\n", "\r\n") + " \t\r\n").encode()
        problem = round_trip(doc, text, rng=rng)
        result("json formatting", not problem, problem or "tabs, CRLF and spaces around every token")

    def keep_alive():
        conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
        try:
            for n in range(3):
                doc = bodies.document(rng, size=rng.randint(2_000, 24_000))
                body, k = bodies.encode(doc), rng.randint(0, K_MAX)
                status, _, raw, closes = post(body, k, conn)
                problem = answer(status, raw, doc, k, len(body))
                if not problem and closes and n < 2:
                    problem = "the server closed the connection after answering"
                if problem:
                    return result("json keep-alive", False, f"request {n + 1} of 3 on one connection: {problem}")
        finally:
            conn.close()
        result("json keep-alive", True, "3 documents on one connection, each answered in full")

    def ceiling():
        problem = round_trip(bodies.document(rng, size=CEILING), rng=rng)
        result("json 1 MiB body", not problem, problem or f"{CEILING:,} bytes, every value compared")

    def malformed():
        text = bodies.encode(bodies.document(rng, records=4))
        for what, body in (("a body cut in half", text[: len(text) // 2]), ("a ] closing a {", b'{"a":[1,2}')):
            status = post(body, 1)[0]
            if not 400 <= status < 500:
                return result("json malformed body", False, f"{what} answered with {status}, expected 4xx")
        result("json malformed body", True, "a body cut in half and a mismatched bracket answered with 4xx")

    def suite(prefix, label):
        files = sorted(SUITE.glob(prefix + "*.json"))
        if not files:
            return result(label, False, f"no {prefix}*.json files in {SUITE}")
        bad, exact, other = [], 0, 0
        for n, f in enumerate(files):
            raw = f.read_bytes()
            try:
                status, _, out, _ = post(raw, 1)
            except Exception as e:  # noqa: BLE001
                status, out = None, f"{type(e).__name__}: {e}".encode()
            if prefix == "n_":
                if status is None or not 400 <= status < 500:
                    bad.append(f"{f.name} answered with {status}, expected 4xx: {out[:60]!r}")
            elif prefix == "y_":
                doc = in_contract(raw)
                if doc is not None:
                    exact += 1
                    problem = answer(status, out, doc, 1, len(raw)) if status is not None else out.decode()
                    if problem:
                        bad.append(f"{f.name}: {problem}")
                else:
                    other += 1
            # every case, i_ ones included: the server must still be there
            if (n + 1) % 25 == 0 or n == len(files) - 1:
                gone = alive(rng)
                if gone:
                    bad.append(f"the server stopped answering correctly at or before {f.name}: {gone}")
                    break
        if prefix == "n_":
            detail = f"all {len(files)} of the suite's invalid documents answered with 4xx"
        elif prefix == "y_":
            detail = (f"{exact} valid documents within the contract round-tripped exactly; the other "
                      f"{other} (a value at the root, a key twice, integers past 2^53) answered without harm")
        else:
            detail = f"{len(files)} implementation-defined documents, and the server still answers"
        result(label, not bad, "; ".join(bad[:3]) + (f" (+{len(bad) - 3} more)" if len(bad) > 3 else "")
               if bad else detail)

    for label, fn in [("json round trip", documents), ("json benchmark bodies", benchmark),
                      ("json arrays by k", arrays_by_k), ("json k on every request", k_every_request),
                      ("json no stale answers", no_stale), ("json concurrent", concurrent),
                      ("json Content-Type", content_type), ("json root array", root_array),
                      ("json empty documents", empty), ("json any value anywhere", any_value),
                      ("json keys", keys), ("json integers", integers), ("json fractions", floats),
                      ("json strings", strings), ("json strings are decoded", decoded),
                      ("json nesting", nesting), ("json wide and long", wide_and_long),
                      ("json formatting", formatting), ("json keep-alive", keep_alive),
                      ("json 1 MiB body", ceiling), ("json malformed body", malformed)]:
        checked(label, fn)
    for prefix, label in (("n_", "json rejects what is not JSON (JSONTestSuite n_)"),
                          ("y_", "json takes what is JSON (JSONTestSuite y_)"),
                          ("i_", "json survives the implementation-defined (JSONTestSuite i_)")):
        checked(label, lambda p=prefix, l=label: suite(p, l))

    print(f"  json: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
