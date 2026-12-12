#!/usr/bin/env python3
"""The json profile's documents, and the script that writes its requests.

POST /json carries a JSON document whose structure is not known in advance.
The server parses it into its dynamic JSON type (a document model: no two
bodies share a structure, so no class of its own fits them) and sends the
same document back (site/content/docs/test-profiles/h1/json/).

This file is the one place documents are made:

  - Run it to write the premade requests the benchmark sends, one per size in
    SIZES, into requests/json/. Each body draws a structure of its own: its
    keys, the types they hold, how deep it goes and what wraps it. The profile
    sends every *.raw file there (scripts/lib/tools/gcannon.sh), so changing
    the workload is changing SIZES or the generator and running this again:

        python3 scripts/json_bodies.py

  - scripts/validate-json.py builds its documents with document(), so
    validation draws structures of its own on every run.

What every document keeps to, and so all an entry may rely on:
  - the root is an object or an array, nested at most MAX_DEPTH deep
  - an integer is written without a fraction or an exponent, and every other
    number has a fraction (it is never whole), so a parser that reads every
    number as a double writes each one back as the kind it came as
  - integers stay within SAFE_INT, where a double is exact
  - no object repeats a key

Deterministic: the same script writes the same files.
"""
import json
import random
import re
import sys
from pathlib import Path

# Body sizes in KiB, one premade request each: 23 bodies, 2 to 24 KiB.
SIZES = list(range(2, 25))
# The deepest nesting a document may have; validation sends exactly this.
MAX_DEPTH = 32
# No integer goes past this: 2^53 - 1, exact in a double.
SAFE_INT = 2**53 - 1

# gcannon replaces this with a random 9-digit number on every request. The
# first record's id holds the sentinel until the template is written; both
# are 9 digits, so Content-Length holds.
ID_PLACEHOLDER = "{RAND:100000000:999999999}"
ID_SENTINEL = 100000000

# What wraps the records: a bare array, an object holding the list, the list
# one level further down, or an object keyed by the records' own ids.
STYLES = ("array", "list", "nested", "map")

KEYS = ["title", "type", "kind", "status", "state", "price", "amount", "qty", "count", "total",
        "tags", "labels", "owner", "author", "email", "url", "path", "createdAt", "updated_at",
        "ts", "lat", "lng", "meta", "attrs", "props", "settings", "flags", "enabled", "active",
        "score", "rank", "level", "version", "parent", "children", "items", "lines", "notes",
        "comment", "lang", "locale", "currency", "region", "zone", "color", "size", "weight",
        "width", "height", "unit", "code", "sku", "source", "target", "events", "values", "data",
        "extra", "rating", "reviews", "address", "city", "country", "zip", "phone", "device",
        "os", "ip", "session", "user", "roles", "groups", "permissions", "limits", "quota",
        "usage", "period", "start", "end", "duration", "retries", "timeout", "priority",
        "category", "brand", "model", "serial", "batch", "warehouse", "stock", "discount"]
ID_KEYS = ["id", "uid", "key", "seq", "ref_id", "number", "itemId", "event_id"]
NAME_KEYS = ["name", "label", "summary", "description", "message", "subject", "text", "headline"]
TOP_KEYS = ["items", "records", "results", "entries", "events", "rows", "products", "users", "orders"]
WORDS = ["Alpha", "Widget", "Café", "Über", "naïve", "Nova", "Edge", "Panel", "Relay", "Sensor",
         "Kettle", "Drill", "Lamp", "Router", "São Paulo", "Zürich", "Ωmega", "東京", "価格",
         "Ünïcödé", "smörgåsbord", "jalapeño", "Straße", "🚀", "✓", "Prime", "Quiet", "Rapid",
         "Module", "Gadget", "Switch", "Valve", "Gear", "Link", "Flex", "Core", "Swift"]
ASCII_WORDS = ["alpha", "nova", "edge", "panel", "relay", "sensor", "kettle", "drill", "lamp",
               "router", "prime", "quiet", "rapid", "module", "gadget", "switch", "valve"]
# Endings that make a phrase need escaping.
ESCAPED = [' "quoted"', " back\\slash", "\nnext line", "\ttabbed", ' 12" pipe', " a/b/c"]
LOCALES = ["en-US", "pt-BR", "de-DE", "ja-JP", "zh-CN", "fr-FR", "es-ES", "it-IT", "nl-NL", "sv-SE"]
INT_STYLES = ("small", "count", "signed", "big")
FLOAT_STYLES = ("money", "coord", "ratio", "tiny")
STRING_STYLES = ("word", "words", "words", "code", "time", "url", "email", "hex", "digits")
MAP_KEY_STYLES = ("code", "date", "locale", "user")
PAD = " and the rest of it"


def encode(doc, ascii=False) -> bytes:
    """Compact JSON, UTF-8, or with every non-ASCII character as a \\u escape."""
    return json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()


def number(r: random.Random, style: str):
    """A number of one style. Integers stay within SAFE_INT; fractions are never whole."""
    if style == "small":
        return r.randint(0, 100)
    if style == "count":
        return r.randint(0, 100_000)
    if style == "signed":
        return r.randint(-1_000_000, 1_000_000)
    if style == "big":
        return r.randint(10**9, 10**12)
    if style == "money":
        cents = r.randint(1, 9_999_999)
        return (cents + (cents % 100 == 0)) / 100
    if style == "coord":
        x = round(r.uniform(-180, 180), 6)
        return x if x != int(x) else x + 0.5
    if style == "ratio":
        return r.random() or 0.5
    if style == "tiny":            # written with an exponent: 3.25e-07
        return round(r.uniform(1, 9.99), 3) * 10.0 ** -r.randint(5, 9)
    raise ValueError(style)


def text(r: random.Random, style: str) -> str:
    if style == "word":
        return r.choice(WORDS)
    if style == "words":
        s = " ".join(r.choice(WORDS) for _ in range(r.randint(2, 7)))
        return s + r.choice(ESCAPED) if r.random() < 0.25 else s
    if style == "code":
        return f"{r.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}{r.choice('ABCDEFGHJK')}-{r.randint(1000, 99999)}"
    if style in ("time", "date"):
        day = f"2026-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"
        return day if style == "date" else f"{day}T{r.randint(0, 23):02d}:{r.randint(0, 59):02d}:{r.randint(0, 59):02d}Z"
    if style == "url":
        return f"https://example.com/{r.choice(ASCII_WORDS)}/{r.randint(1, 9999)}?ref={r.choice(ASCII_WORDS)}"
    if style == "email":
        return f"{r.choice(ASCII_WORDS)}.{r.randint(1, 999)}@example.org"
    if style == "hex":
        return "%032x" % r.getrandbits(128)
    if style == "digits":          # a number in a string stays a string
        return str(r.randint(0, 10**9))
    if style == "locale":
        return r.choice(LOCALES)
    if style == "user":
        return f"user:{r.randint(1, 99999)}"
    raise ValueError(style)


def _scalar(r: random.Random):
    """A maker of one scalar kind, its style fixed: what one field holds in every record."""
    kind = r.random()
    if kind < 0.3:
        style = r.choice(INT_STYLES)
        return lambda g: number(g, style)
    if kind < 0.5:
        style = r.choice(FLOAT_STYLES)
        return lambda g: number(g, style)
    if kind < 0.85:
        style = r.choice(STRING_STYLES)
        return lambda g: text(g, style)
    return lambda g: g.random() < 0.6


def _anything(g: random.Random):
    """A value of a kind drawn on every call: a field whose type changes from record to record."""
    kind = g.randrange(8)
    if kind == 0:
        return number(g, g.choice(INT_STYLES))
    if kind == 1:
        return number(g, g.choice(FLOAT_STYLES))
    if kind == 2:
        return text(g, g.choice(STRING_STYLES))
    if kind == 3:
        return g.random() < 0.5
    if kind == 4:
        return None
    if kind == 5:
        return [number(g, "small") for _ in range(g.randint(0, 3))]
    if kind == 6:
        return {"code": text(g, "code"), "n": number(g, "count")}
    return {}


def _keyed(g: random.Random, style: str, make, most: int) -> dict:
    """An object whose keys are data (codes, dates, locales, user ids), not names."""
    out = {}
    for _ in range(g.randint(0, most)):
        key = text(g, style)
        if key not in out:
            out[key] = make(g)
    return out


def _field(r: random.Random, depth: int):
    """A maker for one field of a record type."""
    kind = r.random()
    if depth >= 3 or kind < 0.55:
        return _scalar(r)
    if kind < 0.62:                                 # sometimes null
        inner = _scalar(r)
        return lambda g: None if g.random() < 0.3 else inner(g)
    if kind < 0.70:                                 # a list of one scalar kind
        inner, most = _scalar(r), r.randint(2, 8)
        return lambda g: [inner(g) for _ in range(g.randint(0, most))]
    if kind < 0.76:                                 # any type, record to record
        return _anything
    if kind < 0.84:                                 # a nested object
        sub = schema(r, depth + 1)
        return lambda g: record(g, sub)
    if kind < 0.91:                                 # a list of nested objects
        sub, most = schema(r, depth + 1), r.randint(1, 4)
        return lambda g: [record(g, sub) for _ in range(g.randint(0, most))]
    if kind < 0.96:                                 # an object keyed by data
        inner, style, most = _scalar(r), r.choice(MAP_KEY_STYLES), r.randint(1, 6)
        return lambda g: _keyed(g, style, inner, most)
    columns, most = [r.choice(INT_STYLES + FLOAT_STYLES) for _ in range(r.randint(2, 4))], r.randint(1, 6)
    return lambda g: [[number(g, c) for c in columns] for _ in range(g.randint(0, most))]


def schema(r: random.Random, depth: int = 0) -> list:
    """A record type: (key, maker, always) for each field.

    A top-level record starts with an integer id and a string that are always
    there (the request's random id and the padding go in them); every other
    field is left out of some records.
    """
    keys = r.sample(KEYS, r.randint(5, 12) if depth == 0 else r.randint(2, 6))
    fields = [(k, _field(r, depth), False) for k in keys]
    if depth == 0:
        fields = [(r.choice(ID_KEYS), lambda g: number(g, "count") + 1, True),
                  (r.choice(NAME_KEYS), lambda g: text(g, "words"), True)] + fields
    return fields


def record(g: random.Random, fields: list) -> dict:
    return {k: make(g) for k, make, always in fields if always or g.random() < 0.85}


def _envelope(r: random.Random, style: str):
    """The root around the records, and the list or object the records go into."""
    if style == "array":
        root = []
        return root, root
    top = r.choice(TOP_KEYS)
    if style == "list":
        box = []
        root = {"version": r.randint(1, 9), "generated": text(r, "time"), top: box}
        if r.random() < 0.5:
            root["source"] = text(r, "url")
        return root, box
    if style == "nested":
        box = []
        page = {"size": r.randint(10, 500), "next": text(r, "hex") if r.random() < 0.7 else None}
        return {"data": {top: box, "page": page}, "meta": {"region": text(r, "word"), "took": number(r, "ratio")}}, box
    if style == "map":
        box = {}
        return {"kind": top, top: box, "complete": r.random() < 0.5}, box
    raise ValueError(style)


def document(r: random.Random, size: int = None, records: int = None, style: str = None,
             ascii: bool = False, sentinel: bool = False):
    """A document of a structure drawn from r.

    With size, it encodes (compact, with \\u escapes if ascii) to exactly that
    many bytes: records are added while they fit, then the last record's string
    is padded with ASCII. With records, it holds that many records.
    """
    if (size is None) == (records is None):
        raise ValueError("give size or records")
    style = style or r.choice(STYLES)
    fields = schema(r)
    root, box = _envelope(r, style)
    keyed = isinstance(box, dict)
    used, misses = len(encode(root, ascii)), 0
    while records is None or len(box) < records:
        rec = record(r, fields)
        if sentinel and not box:
            rec[fields[0][0]] = ID_SENTINEL
        key = None
        if keyed:
            key = text(r, "code")
            if key in box:
                continue
            grow = len(encode(key, ascii)) + 1 + len(encode(rec, ascii))
        else:
            grow = len(encode(rec, ascii))
        grow += 1 if box else 0                     # the comma before it
        if size is not None and used + grow > size:
            misses += 1                             # a smaller record may still fit
            if misses > 8 and box:
                break
            if misses > 200:
                raise ValueError(f"{size} bytes is smaller than one record")
            continue
        if keyed:
            box[key] = rec
        else:
            box.append(rec)
        used += grow
    if size is not None:
        last = box[next(reversed(box))] if keyed else box[-1]
        short = size - used
        last[fields[1][0]] += (PAD * (short // len(PAD) + 1))[:short]
        assert len(encode(root, ascii)) == size
    return root


def request(size_kib: int) -> bytes:
    """One premade request: a document of exactly size_kib KiB, with a structure of its own."""
    r = random.Random(f"json-{size_kib}k")
    ascii = size_kib % 3 == 0                       # a third of them \\u-escaped
    style = STYLES[size_kib % len(STYLES)]
    body = encode(document(r, size=size_kib * 1024, style=style, ascii=ascii, sentinel=True), ascii)
    marker = re.compile(rb":%d(?=[,}\]])" % ID_SENTINEL)
    if len(marker.findall(body)) != 1:
        raise ValueError(f"{size_kib} KiB: the id sentinel is not in the body exactly once")
    template = marker.sub(b":" + ID_PLACEHOLDER.encode(), body, count=1)
    head = ("POST /json HTTP/1.1\r\n"
            "Host: localhost:8080\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "\r\n").encode()
    return head + template


def main() -> int:
    out = Path(__file__).resolve().parent.parent / "requests" / "json"
    out.mkdir(parents=True, exist_ok=True)
    written = set()
    for size in SIZES:
        path = out / f"{size:02d}k.raw"
        data = request(size)
        path.write_bytes(data)
        written.add(path.name)
        print(f"{path.relative_to(out.parent.parent)}  {size * 1024:>6} bytes  {STYLES[size % len(STYLES)]}")
    # A size taken out of SIZES must not keep being sent.
    for stale in sorted(out.glob("*.raw")):
        if stale.name not in written:
            stale.unlink()
            print(f"removed {stale.relative_to(out.parent.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
