#!/usr/bin/env python3
"""The json profile's documents and its contract, in one place.

POST /json?k=<k> carries a JSON document whose structure is not known in
advance. The server parses it into its dynamic JSON type (a document model:
the bodies have thousands of structures, so no class of its own fits them),
reorders every array in it by k (transform() below) and sends the document
back (site/content/docs/test-profiles/h1/json/).

This file is the one place documents are made:

  - The benchmark's requests: CORPUS_SIZE bodies, from 2 to 24 KiB, each with
    a structure of its own, made from CORPUS_SEED with a generator of our own
    (Rng), so the same corpus comes out on every machine, every run. The
    harness writes them into requests/json/ before the profile runs and checks
    CORPUS_FINGERPRINT, so a run never measures another corpus than this one:

        python3 scripts/json_bodies.py --ensure requests/json

    Every top-level record's id, and the request's k, are gcannon placeholders:
    a random 9-digit number on every request, so no two requests carry the same
    bytes and no answer can be kept for the next one. Each is as wide as the
    number it replaces: the work does not change from request to request.

  - scripts/validate-json.py builds its documents with document(), so
    validation draws structures of its own on every run, and checks a sample
    of the benchmark's bodies with request().

  - transform(), parse() and differs() are the contract: what the answer is,
    and how an answer is read and compared. validate-json.py and
    json_checker.py (the check that runs while the benchmark does) share them.

What every document keeps to, and so all an entry may rely on:
  - the root is an object or an array, nested at most MAX_DEPTH deep
  - an integer is written without a fraction or an exponent, and every other
    number has a fraction (it is never whole), so a parser that reads every
    number as a double writes each one back as the kind it came as
  - integers stay within SAFE_INT, where a double is exact
  - no object repeats a key
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# The deepest nesting a document may have; validation sends exactly this.
MAX_DEPTH = 32
# No integer goes past this: 2^53 - 1, exact in a double.
SAFE_INT = 2**53 - 1

# The benchmark's corpus. Changing any of these, or the generator, changes the
# workload: write the corpus again and put its new fingerprint here.
CORPUS_SIZE = 4096
CORPUS_SEED = 0x4A534F4E32303236          # "JSON2026"
SIZES = list(range(2, 25))                # KiB; body i is SIZES[i % len(SIZES)] KiB
CORPUS_FINGERPRINT = "ff4169a352cd42e1b8f15b38cde8f12ca036a44a390383f09af24474823dd2de"

# gcannon writes a random 9-digit number in place of each placeholder on every
# request. In the document the ids hold the sentinel until the template is
# written: both are 9 digits, so Content-Length holds.
PLACEHOLDER = "{RAND:100000000:999999999}"
ID_SENTINEL = 100000000

# What wraps the records: a bare array, an object holding the list, the list
# one level further down, or an object keyed by the records' own codes.
STYLES = ("array", "list", "nested", "map")


# ── a generator of our own ───────────────────────────────────────────────────

class Rng:
    """SplitMix64, with the handful of methods the generator draws from.

    random.Random would do, but its methods are free to change between Python
    versions, and the corpus has to be the same bytes on every machine. Only
    integer arithmetic and IEEE doubles here, both the same everywhere."""

    MASK = (1 << 64) - 1

    def __init__(self, seed: int):
        self.state = seed & self.MASK

    def _next(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & self.MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & self.MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & self.MASK
        return z ^ (z >> 31)

    def getrandbits(self, k: int) -> int:
        out, have = 0, 0
        while have < k:
            out, have = (out << 64) | self._next(), have + 64
        return out >> (have - k)

    def _below(self, n: int) -> int:
        bits = n.bit_length()
        while True:
            v = self.getrandbits(bits)
            if v < n:
                return v

    def random(self) -> float:
        return (self._next() >> 11) / float(1 << 53)

    def randrange(self, start: int, stop: int = None) -> int:
        if stop is None:
            start, stop = 0, start
        return start + self._below(stop - start)

    def randint(self, a: int, b: int) -> int:
        return a + self._below(b - a + 1)

    def choice(self, seq):
        return seq[self._below(len(seq))]

    def sample(self, population, k: int) -> list:
        pool = list(population)
        return [pool.pop(self._below(len(pool))) for _ in range(k)]

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.random()

    def shuffle(self, x: list) -> None:
        for i in range(len(x) - 1, 0, -1):
            j = self._below(i + 1)
            x[i], x[j] = x[j], x[i]


# ── values ───────────────────────────────────────────────────────────────────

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
ID_KEYS = ["id", "uid", "key", "seq", "ref_id", "number", "itemId", "event_id", "_id", "Id", "ID"]
NAME_KEYS = ["name", "label", "summary", "description", "message", "subject", "text", "headline"]
TOP_KEYS = ["items", "records", "results", "entries", "events", "rows", "products", "users", "orders"]
# Syllables for made-up keys: with them a document's fields are not drawn from
# a list an entry could know, so its structures can't be prepared for.
SYLLABLES = ["ka", "ro", "mi", "tel", "var", "zo", "quin", "lu", "dex", "pha", "nor", "bi",
             "sto", "rel", "ux", "gam", "ti", "vo", "cer", "an", "pel", "mo", "xi", "dra"]
# Keys a dictionary, a case-insensitive map or an object-as-array gets wrong.
ODD_KEYS = ["", " ", "Name", "NAME", "名前", "clé", "größe", "🔑", 'quo"te', "back\\slash",
            "tab\tkey", "a.b", "a/b", "$ref", "$type", "@type", "-1", "0", "1.5", "true", "null",
            "__value__", "constructor", "toString", "hasOwnProperty"]
WORDS = ["Alpha", "Widget", "Café", "Über", "naïve", "Nova", "Edge", "Panel", "Relay", "Sensor",
         "Kettle", "Drill", "Lamp", "Router", "São Paulo", "Zürich", "Ωmega", "東京", "価格",
         "Ünïcödé", "smörgåsbord", "jalapeño", "Straße", "🚀", "✓", "Prime", "Quiet", "Rapid",
         "Module", "Gadget", "Switch", "Valve", "Gear", "Link", "Flex", "Core", "Swift",
         "Ελλάδα", "Россия", "עברית", "عربى", "한국어", "👨‍👩‍👧", "👍🏽", "ﬀ ligature"]
ASCII_WORDS = ["alpha", "nova", "edge", "panel", "relay", "sensor", "kettle", "drill", "lamp",
               "router", "prime", "quiet", "rapid", "module", "gadget", "switch", "valve"]
# Endings that make a phrase need escaping.
ESCAPED = [' "quoted"', " back\\slash", "\nnext line", "\ttabbed", ' 12" pipe', " a/b/c",
           "\r\nwindows", " \x01ctrl", " nul\x00here", "  sep"]
LOCALES = ["en-US", "pt-BR", "de-DE", "ja-JP", "zh-CN", "fr-FR", "es-ES", "it-IT", "nl-NL", "sv-SE"]
INT_STYLES = ("small", "count", "signed", "big", "huge")
FLOAT_STYLES = ("money", "coord", "ratio", "tiny", "wide")
STRING_STYLES = ("word", "words", "words", "code", "time", "url", "email", "hex", "digits", "long")
MAP_KEY_STYLES = ("code", "date", "locale", "user")
PAD = " and the rest of it"


def encode(doc, ascii=False) -> bytes:
    """Compact JSON, UTF-8, or with every non-ASCII character as a \\u escape."""
    return json.dumps(doc, ensure_ascii=ascii, separators=(",", ":")).encode()


def number(r, style: str):
    """A number of one style. Integers stay within SAFE_INT; fractions are never whole.

    The small exponent numbers are read from text, not computed with **, which
    can differ in the last bit from one C library to the next."""
    if style == "small":
        return r.randint(0, 100)
    if style == "count":
        return r.randint(0, 100_000)
    if style == "signed":
        return r.randint(-1_000_000, 1_000_000)
    if style == "big":
        return r.randint(10**9, 10**12)
    if style == "huge":                      # past 32 bits, up to 2^53 - 1
        return r.randint(-SAFE_INT, SAFE_INT)
    if style == "money":
        cents = r.randint(1, 9_999_999)
        return (cents + (cents % 100 == 0)) / 100
    if style == "coord":
        x = round(r.uniform(-180, 180), 6)
        return x if x != int(x) else x + 0.5
    if style == "ratio":
        return r.random() or 0.5
    if style == "tiny":                      # written with an exponent: 3.25e-07
        return float(f"{r.randint(101, 999)}e-{r.randint(7, 11)}")
    if style == "wide":                      # 17 significant digits
        x = float(f"{r.randint(1, 9)}.{r.randint(10**15, 10**16 - 1)}e{r.randint(-3, 12)}")
        return x if x != int(x) else x + 0.5
    raise ValueError(style)


def text(r, style: str) -> str:
    if style == "word":
        return r.choice(WORDS)
    if style == "words":
        s = " ".join(r.choice(WORDS) for _ in range(r.randint(2, 7)))
        return s + r.choice(ESCAPED) if r.random() < 0.25 else s
    if style == "long":
        return " ".join(r.choice(WORDS + ASCII_WORDS) for _ in range(r.randint(12, 40)))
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
    if style == "digits":                    # a number in a string stays a string
        return str(r.randint(0, 10**9))
    if style == "locale":
        return r.choice(LOCALES)
    if style == "user":
        return f"user:{r.randint(1, 99999)}"
    raise ValueError(style)


def made_up_key(r) -> str:
    """A key no list holds: two to four syllables, camelCase, snake_case or plain."""
    parts = [r.choice(SYLLABLES) for _ in range(r.randint(2, 4))]
    form = r.randrange(3)
    if form == 0:
        return parts[0] + "".join(p.capitalize() for p in parts[1:])
    if form == 1:
        return "_".join(parts)
    return "".join(parts)


def field_key(r) -> str:
    p = r.random()
    if p < 0.45:
        return r.choice(KEYS)
    if p < 0.80:
        return made_up_key(r)
    if p < 0.92:
        return r.choice(KEYS) + "_" + made_up_key(r)
    return r.choice(ODD_KEYS)


def _scalar(r):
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


def _anything(g, depth=0):
    """A value of a kind drawn on every call: a field whose type changes from record to record."""
    kind = g.randrange(10 if depth < 4 else 5)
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
        return [_anything(g, depth + 1) for _ in range(g.randint(0, 4))]
    if kind == 6:
        return {"code": text(g, "code"), "n": number(g, "count")}
    if kind == 7:
        return {}
    if kind == 8:
        return []
    return {made_up_key(g): _anything(g, depth + 1) for _ in range(g.randint(1, 3))}


def _keyed(g, style: str, make, most: int) -> dict:
    """An object whose keys are data (codes, dates, locales, user ids), not names."""
    out = {}
    for _ in range(g.randint(0, most)):
        key = text(g, style)
        if key not in out:
            out[key] = make(g)
    return out


def _chain(g, levels: int):
    """Objects and arrays nested `levels` deep, a value at every level."""
    if levels <= 0:
        return number(g, g.choice(INT_STYLES + FLOAT_STYLES))
    if g.random() < 0.5:
        return {made_up_key(g): _chain(g, levels - 1), "at": levels}
    return [levels, _chain(g, levels - 1), text(g, "code")]


def _field(r, depth: int):
    """A maker for one field of a record type."""
    kind = r.random()
    if depth >= 4 or kind < 0.50:
        return _scalar(r)
    if kind < 0.57:                                 # sometimes null
        inner = _scalar(r)
        return lambda g: None if g.random() < 0.3 else inner(g)
    if kind < 0.65:                                 # a list of one scalar kind
        inner, most = _scalar(r), r.randint(2, 10)
        return lambda g: [inner(g) for _ in range(g.randint(0, most))]
    if kind < 0.71:                                 # any type, record to record
        return _anything
    if kind < 0.80:                                 # a nested object
        sub = schema(r, depth + 1)
        return lambda g: record(g, sub)
    if kind < 0.87:                                 # a list of nested objects
        sub, most = schema(r, depth + 1), r.randint(1, 5)
        return lambda g: [record(g, sub) for _ in range(g.randint(0, most))]
    if kind < 0.92:                                 # an object keyed by data
        inner, style, most = _scalar(r), r.choice(MAP_KEY_STYLES), r.randint(1, 6)
        return lambda g: _keyed(g, style, inner, most)
    if kind < 0.97:                                 # a table: a list of rows of numbers
        columns, most = [r.choice(INT_STYLES + FLOAT_STYLES) for _ in range(r.randint(2, 5))], r.randint(1, 6)
        return lambda g: [[number(g, c) for c in columns] for _ in range(g.randint(0, most))]
    levels = r.randint(4, 16)                       # something deep
    return lambda g: _chain(g, levels)


def schema(r, depth: int = 0) -> list:
    """A record type: (key, maker, always) for each field.

    A top-level record starts with an integer id and a string that are always
    there (the request's random id and the padding go in them); every other
    field is left out of some records."""
    want = r.randint(5, 24) if depth == 0 else r.randint(2, 8)
    keys = []
    while len(keys) < want:
        key = field_key(r)
        if key not in keys:
            keys.append(key)
    fields = [(k, _field(r, depth), False) for k in keys]
    if depth == 0:
        id_key = r.choice([k for k in ID_KEYS if k not in keys])
        name_key = r.choice([k for k in NAME_KEYS if k not in keys])
        fields = [(id_key, lambda g: number(g, "count") + 1, True),
                  (name_key, lambda g: text(g, "words"), True)] + fields
    return fields


def record(g, fields: list) -> dict:
    return {k: make(g) for k, make, always in fields if always or g.random() < 0.85}


def _envelope(r, style: str):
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


def document(r, size: int = None, records: int = None, style: str = None,
             ascii: bool = False, sentinel: bool = False):
    """A document of a structure drawn from r: one to four record types, mixed.

    With size, it encodes (compact, with \\u escapes if ascii) to exactly that
    many bytes: records are added while they fit, then the last record's string
    is padded with ASCII. With records, it holds that many records. With
    sentinel, every record's id is ID_SENTINEL."""
    return _document(r, size, records, style, ascii, sentinel)[0]


def _document(r, size, records, style, ascii, sentinel):
    """document(), and the list or object its records are in."""
    if (size is None) == (records is None):
        raise ValueError("give size or records")
    style = style or r.choice(STYLES)
    types = [schema(r) for _ in range(r.randint(1, 4))]
    root, box = _envelope(r, style)
    keyed = isinstance(box, dict)
    used, misses, last_fields = len(encode(root, ascii)), 0, None
    while records is None or len(box) < records:
        fields = r.choice(types)
        rec = record(r, fields)
        if sentinel:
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
        used, last_fields = used + grow, fields
    if size is not None:
        last = box[next(reversed(box))] if keyed else box[-1]
        short = size - used
        last[last_fields[1][0]] += (PAD * (short // len(PAD) + 1))[:short]
        assert len(encode(root, ascii)) == size
    return root, box


# ── the benchmark's requests ─────────────────────────────────────────────────

_SENTINEL_TOKEN = re.compile(rb":%d(?=[,}\]])" % ID_SENTINEL)


def request(i: int) -> bytes:
    """Request i of the corpus, as gcannon's template: placeholders and all."""
    r = Rng(CORPUS_SEED ^ (i * 0x9E3779B97F4A7C15))
    size = SIZES[i % len(SIZES)] * 1024
    ascii = i % 3 == 0                              # a third of them \\u-escaped
    style = STYLES[(i // len(SIZES)) % len(STYLES)]
    doc, box = _document(r, size, None, style, ascii, True)
    if depth(doc) > MAX_DEPTH:
        raise ValueError(f"request {i}: nested {depth(doc)} deep, more than {MAX_DEPTH}")
    body = encode(doc, ascii)
    template, n = _SENTINEL_TOKEN.subn(b":" + PLACEHOLDER.encode(), body)
    if n != len(box):
        raise ValueError(f"request {i}: {n} id placeholders for {len(box)} records")
    head = (f"POST /json?k={PLACEHOLDER} HTTP/1.1\r\n"
            "Host: localhost:8080\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "\r\n").encode()
    return head + template


def depth(v) -> int:
    """How deep a value nests: 0 for a scalar, 1 for a flat object or array."""
    if isinstance(v, dict):
        return 1 + max((depth(x) for x in v.values()), default=0)
    if isinstance(v, list):
        return 1 + max((depth(x) for x in v), default=0)
    return 0


def fill(template: bytes, rng) -> bytes:
    """A template with every placeholder replaced as gcannon does: a random
    number of the placeholder's range, as wide as its largest."""
    def one(m):
        lo, hi = int(m.group(1)), int(m.group(2))
        return str(rng.randint(lo, hi)).zfill(len(m.group(2))).encode()
    return re.sub(rb"\{RAND:(\d+):(\d+)\}", one, template)


def split(raw: bytes):
    """A filled request: (k, the document, the body's bytes)."""
    head, _, body = raw.partition(b"\r\n\r\n")
    k = int(re.match(rb"POST /json\?k=(\d+) ", head).group(1))
    return k, json.loads(body), body


def fingerprint(templates) -> str:
    h = hashlib.sha256()
    for t in templates:
        h.update(len(t).to_bytes(4, "big"))
        h.update(t)
    return h.hexdigest()


def corpus_names() -> list:
    return [f"{i:04d}.raw" for i in range(CORPUS_SIZE)]


def _sent(out: Path) -> list:
    """The files gcannon's --raw-dir sends from out: every regular file whose name
    does not start with a dot (a link to one too), in byte order of their names."""
    return sorted((p for p in out.iterdir() if not p.name.startswith(".") and p.is_file()),
                  key=lambda p: p.name.encode())


def write_corpus(out: Path) -> str:
    """Write the corpus into out, and nothing else: whatever else is there is
    removed, since gcannon would send it. Returns the fingerprint."""
    out.mkdir(parents=True, exist_ok=True)
    for stale in _sent(out):
        stale.unlink()
    templates = []
    for i, name in enumerate(corpus_names()):
        t = request(i)
        (out / name).write_bytes(t)
        templates.append(t)
    return fingerprint(templates)


def corpus_ok(out: Path) -> bool:
    """out holds the corpus the profile measures, byte for byte, and gcannon
    would send nothing else from it."""
    try:
        sent = _sent(out)
        if [p.name for p in sent] != corpus_names():
            return False
        return fingerprint(p.read_bytes() for p in sent) == CORPUS_FINGERPRINT
    except OSError:
        return False


# ── the contract ─────────────────────────────────────────────────────────────

def transform(v, k: int):
    """The document the answer carries: every array, at every depth, reversed
    and then rotated right by k places (k modulo its length). Objects keep
    their members; their order is free.

    With k = 1, [a, b, c, d] reversed is [d, c, b, a], and rotated right by one
    [a, d, c, b]."""
    if isinstance(v, list):
        items = [transform(x, k) for x in reversed(v)]
        n = len(items)
        r = k % n if n else 0
        return items[n - r:] + items[:n - r] if r else items
    if isinstance(v, dict):
        return {key: transform(x, k) for key, x in v.items()}
    return v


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
    """An answer as JSON, strictly: no NaN or Infinity, and no object with a key twice."""
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_constant)


def kind(v) -> str:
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


def main() -> int:
    ap = argparse.ArgumentParser(description="Write or check the json profile's corpus.")
    ap.add_argument("--ensure", metavar="DIR", help="write the corpus into DIR unless it is already there")
    ap.add_argument("--write", metavar="DIR", help="write the corpus into DIR and print its fingerprint")
    a = ap.parse_args()
    if a.write:
        print(write_corpus(Path(a.write)))
        return 0
    out = Path(a.ensure or Path(__file__).resolve().parent.parent / "requests" / "json")
    if corpus_ok(out):
        return 0
    fp = write_corpus(out)
    if fp != CORPUS_FINGERPRINT or not corpus_ok(out):
        print(f"json_bodies: the corpus written has fingerprint {fp}, not {CORPUS_FINGERPRINT}: "
              f"this machine does not make the corpus the profile measures", file=sys.stderr)
        return 1
    print(f"json_bodies: wrote {CORPUS_SIZE} requests into {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
