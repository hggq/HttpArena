#!/usr/bin/env python3
"""Validation for the json profile: POST /json over HTTP/1.1.

The body is a JSON document whose structure the server does not know in
advance. The server parses it into its dynamic JSON type and sends the same
document back. The documents here are drawn on every run, each with a
structure of its own, from the generator the benchmark's bodies come from
(scripts/json_bodies.py); one check also sends the benchmark's own bodies, as
gcannon does.

Every value is compared, with its type: 1.0 is not 1, true is not 1, "1" is
not 1 and {} is not []. A response copied from the request instead of
serialized is caught by the escaped letters of "strings are decoded".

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
from pathlib import Path

HOST = sys.argv[1] if len(sys.argv) > 1 else "localhost"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080

_spec = importlib.util.spec_from_file_location("json_bodies", Path(__file__).with_name("json_bodies.py"))
bodies = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bodies)

# The benchmark's premade requests.
REQUESTS = Path(__file__).resolve().parent.parent / "requests" / "json"
# The largest body an entry has to take (docs: test-profiles/h1/json/implementation).
CEILING = 1024 * 1024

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


def post(body: bytes, conn=None):
    """POST /json: (status, content type, body, whether the server closes the connection).

    Over a fresh connection, unless one is given.
    """
    own = conn is None
    conn = conn or http.client.HTTPConnection(HOST, PORT, timeout=30)
    try:
        conn.request("POST", "/json", body=body, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, response.getheader("Content-Type") or "", response.read(), response.will_close
    finally:
        if own:
            conn.close()


def _object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key!r} is in one object twice")
        out[key] = value
    return out


def _constant(name):
    raise ValueError(f"{name} is not JSON")


def parse(raw: bytes):
    """The response as JSON, strictly: no NaN or Infinity, and no object with a key twice."""
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_constant)


def kind(v):
    if isinstance(v, dict):
        return "an object"
    if isinstance(v, list):
        return "an array"
    if isinstance(v, str):
        return "a string"
    if isinstance(v, bool):
        return "a boolean"
    if v is None:
        return "null"
    return "an integer" if isinstance(v, int) else "a fraction"


def differs(got, want, path="$"):
    """Where `got` stops being the JSON value `want`, or None. Types count: 1.0 is not 1, true is not 1."""
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return f"{path} is {kind(got)}, expected an object"
        if set(got) != set(want):
            missing, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
            parts = ([f"missing {missing}"[:200]] if missing else []) + ([f"unexpected {extra}"[:200]] if extra else [])
            return f"{path}: " + ", ".join(parts)
        for key in want:
            d = differs(got[key], want[key], f"{path}[{json.dumps(key, ensure_ascii=False)[:40]}]")
            if d:
                return d
        return None
    if isinstance(want, list):
        if not isinstance(got, list):
            return f"{path} is {kind(got)}, expected an array"
        if len(got) != len(want):
            return f"{path} has {len(got)} elements, expected {len(want)}"
        for i, (g, w) in enumerate(zip(got, want)):
            d = differs(g, w, f"{path}[{i}]")
            if d:
                return d
        return None
    if type(got) is not type(want) or got != want:
        return (f"{path} is {json.dumps(got, ensure_ascii=False)[:80]} ({kind(got)}), "
                f"expected {json.dumps(want, ensure_ascii=False)[:80]} ({kind(want)})")
    return None


def answer(status, raw, doc, size):
    """What is wrong with the answer to `doc`, or None."""
    if status != 200:
        return f"status {status} for a {size}-byte body: {raw[:120]!r}"
    try:
        got = parse(raw)
    except ValueError as e:
        return f"the response is not JSON ({e}): {raw[:120]!r}"
    return differs(got, doc)


def round_trip(doc, text=None):
    """Send `doc` (or the JSON `text` given for it) and compare the answer. None, or what was wrong."""
    body = text if text is not None else bodies.encode(doc)
    status, _, raw, _ = post(body)
    return answer(status, raw, doc, len(body))


def shuffled(v, rng):
    """The same value with every object's keys in a random order."""
    if isinstance(v, dict):
        keys = list(v)
        rng.shuffle(keys)
        return {k: shuffled(v[k], rng) for k in keys}
    if isinstance(v, list):
        return [shuffled(x, rng) for x in v]
    return v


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
            problem = round_trip(doc, text)
            if problem:
                return result("json round trip", False, f"{problem}; document {n + 1} of 10, {len(text)} bytes")
            largest = max(largest, len(text))
        result("json round trip", True, f"10 structures drawn on the spot, up to {largest:,} bytes, every value compared")

    def benchmark():
        files = sorted(REQUESTS.glob("*.raw"))
        if not files:
            return result("json benchmark bodies", False, f"no *.raw files in {REQUESTS}")
        for f in files:
            _, _, body = f.read_bytes().partition(b"\r\n\r\n")
            body = body.replace(bodies.ID_PLACEHOLDER.encode(), str(rng.randint(100000000, 999999999)).encode())
            problem = round_trip(json.loads(body), body)
            if problem:
                return result("json benchmark bodies", False, f"requests/json/{f.name}: {problem}")
        result("json benchmark bodies", True, f"the {len(files)} bodies in requests/json/, as gcannon sends them")

    def content_type():
        status, ctype, _, _ = post(bodies.encode(bodies.document(rng, records=1)))
        result("json Content-Type", status == 200 and "application/json" in ctype.lower(),
               f"status {status}, Content-Type '{ctype}'")

    def root_array():
        doc = bodies.document(rng, records=2, style="array") + [
            7, -3, "7", None, True, False, 2.5, [], {}, [1, [2, [3, "4"]]], {"n": 5}]
        problem = round_trip(doc)
        result("json root array", not problem, problem or "an array at the root, every kind of value in it")

    def empty():
        for doc in ({}, []):
            problem = round_trip(doc)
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
        problem = round_trip(doc)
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
            problem = round_trip(doc, text)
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
        problem = round_trip(doc)
        result("json integers", not problem,
               problem or f"0 to ±{bodies.SAFE_INT:,} (2^53 - 1), back exactly and still integers")

    def floats():
        doc = {"values": FLOATS, "named": {f"f{i}": v for i, v in enumerate(FLOATS)},
               "drawn": [bodies.number(rng, s) for s in bodies.FLOAT_STYLES for _ in range(5)]}
        # Exponents written the ways JSON allows, none of them a whole number.
        text = (json.dumps(doc, separators=(",", ":"))[:-1] + ',"exponents":[2.5E-3,-1.5e-7,7.5e-1,1.255E+2]}').encode()
        want = dict(doc, exponents=[0.0025, -1.5e-07, 0.75, 125.5])
        problem = round_trip(want, text)
        result("json fractions", not problem,
               problem or "17-digit doubles, small and negative ones, exponents: back as the same doubles")

    def strings():
        doc = {"values": HARD_STRINGS, "named": {f"s{i}": s for i, s in enumerate(HARD_STRINGS)},
               "long": "x" * 60_000 + "é" * 20_000 + "🚀" * 20_000}
        for ascii in (False, True):
            text = json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()
            problem = round_trip(doc, text)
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
        status, _, raw, _ = post(text)
        problem = answer(status, raw, want, len(text))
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
        problem = round_trip(level(0))
        result("json nesting", not problem,
               problem or f"{bodies.MAX_DEPTH} levels of objects and arrays, an integer and a fraction at every one")

    def wide_and_long():
        doc = {"wide": {f"k{i:04d}": i for i in range(2000)},
               "long": [rng.randint(-1000, 1000) for _ in range(20000)]}
        problem = round_trip(doc)
        result("json wide and long", not problem, problem or "an object of 2,000 keys and an array of 20,000 integers")

    def formatting():
        doc = shuffled(bodies.document(rng, records=5), rng)
        text = json.dumps(doc, ensure_ascii=False, indent="\t", separators=(" ,", " : "))
        text = ("\r\n \t" + text.replace("\n", "\r\n") + " \t\r\n").encode()
        problem = round_trip(doc, text)
        result("json formatting", not problem, problem or "tabs, CRLF and spaces around every token")

    def keep_alive():
        conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
        try:
            for n in range(3):
                doc = bodies.document(rng, size=rng.randint(2_000, 24_000))
                body = bodies.encode(doc)
                status, _, raw, closes = post(body, conn)
                problem = answer(status, raw, doc, len(body))
                if not problem and closes and n < 2:
                    problem = "the server closed the connection after answering"
                if problem:
                    return result("json keep-alive", False, f"request {n + 1} of 3 on one connection: {problem}")
        finally:
            conn.close()
        result("json keep-alive", True, "3 documents on one connection, each answered in full")

    def ceiling():
        problem = round_trip(bodies.document(rng, size=CEILING))
        result("json 1 MiB body", not problem, problem or f"{CEILING:,} bytes, every value compared")

    def malformed():
        text = bodies.encode(bodies.document(rng, records=4))
        for what, body in (("a body cut in half", text[: len(text) // 2]), ("a ] closing a {", b'{"a":[1,2}')):
            status = post(body)[0]
            if not 400 <= status < 500:
                return result("json malformed body", False, f"{what} answered with {status}, expected 4xx")
        result("json malformed body", True, "a body cut in half and a mismatched bracket answered with 4xx")

    for label, fn in [("json round trip", documents), ("json benchmark bodies", benchmark),
                      ("json Content-Type", content_type), ("json root array", root_array),
                      ("json empty documents", empty), ("json any value anywhere", any_value),
                      ("json keys", keys), ("json integers", integers), ("json fractions", floats),
                      ("json strings", strings), ("json strings are decoded", decoded),
                      ("json nesting", nesting), ("json wide and long", wide_and_long),
                      ("json formatting", formatting), ("json keep-alive", keep_alive),
                      ("json 1 MiB body", ceiling), ("json malformed body", malformed)]:
        checked(label, fn)

    print(f"  json: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
