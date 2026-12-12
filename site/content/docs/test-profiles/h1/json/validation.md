---
title: Validation
seo_title: "JSON Round-Trip Benchmark: Validation Checks"
description: "The correctness checks validate.sh runs against the dynamic JSON round-trip benchmark before a framework's results are accepted."
---

The validation script (`scripts/validate.sh`) runs these checks for the `json` test profile, through `scripts/validate-json.py`. All must pass for a framework to be considered valid for this benchmark.

The documents are drawn at random on every run, each with a structure of its own, from the generator that writes the benchmark's requests, and every request names its own `k`: no answer can be prepared in advance, and no class can be written for them. The expected answer is always the document that was sent, its arrays [reordered by `k`](../implementation/#reordering-the-arrays). Every value is compared, with its type: `1.0` is not `1`, `true` is not `1`, `"1"` is not `1` and `{}` is not `[]`. A response must be strict JSON: no `NaN`, and no key twice in one object. The output prints the seed the documents came from; `VALIDATE_JSON_SEED=<seed>` sends the same ones again.

The checks go past the benchmark's requests on purpose, so an entry that depends on them fails here rather than when they change. See [what a document may hold](../implementation/#what-a-document-may-hold).

## Checks

### Round trip

Ten documents with structures drawn on the spot, in all four wrappings, from a single record to a quarter MiB, with the keys of every object in a random order. Non-ASCII text is sent as UTF-8 in half of them and as `\u` escapes in the other half.

### Benchmark requests

32 of the benchmark's 4,096 requests, as gcannon sends them: a random 9-digit number in place of each placeholder, `k` included.

### Arrays by k

Arrays of 0 to 9 elements, arrays nested in arrays and in objects, and arrays of every kind of value, under ten values of `k`: 0, 1, 2, 3, 5, 7, 2,520 (a multiple of every length), a large prime, 999,999,999 and one drawn at random.

### k on every request

One body sent seven times on one connection, its `k` changing: 5, 6, 5, 0, a random one, 1, 5. Every answer must follow its own `k`: a server that reads `k` once, or keeps the answer to a body, fails.

### No stale answers

Two bodies that are the same but for their very last value, sent in turns. An answer kept from an earlier request, or kept by part of the body, gives one of them the other's answer.

### Concurrent

32 documents at once, each on its own connection with its own `k`. Each must come back with its own answer: state shared between requests shows here.

### Content-Type is application/json

The response must carry a `Content-Type` header containing `application/json`.

### Root array

An array at the root, holding records, integers, a string, `null`, booleans, a fraction, `[]`, `{}` and nested arrays.

### Empty documents

`{}` and `[]` must come back as `{}` and `[]`.

### Any value anywhere

One key holding every type in turn across the objects of an array; numbers in strings (`"42"`, `"1e5"`, `"0x1F"`), which stay strings; `true`, `false` and `null`; and `{}` and `[]` nested where a serializer may confuse the two or drop them.

### Keys

An empty key, a space, keys that differ only in case (`Name`, `name`, `NAME`), `constructor` and `toString`, non-ASCII and emoji keys, keys with quotes, backslashes, tabs and line breaks, `$id`, `$ref` and `$type`, keys that read like numbers or literals, a 1,000-character key, and an object whose only keys are `"0"`, `"1"` and `"2"` (an array, to PHP). Sent once as UTF-8 and once as `\u` escapes.

### Integers

0, ±1, past 2^31 and 2^32, and ±(2^53 − 1), an integer of 16 digits. They must come back exactly, and still integers. An entry with 32-bit integers, or one that writes numbers with 14 significant digits, fails.

### Fractions

17-digit doubles such as `0.30000000000000004`, small, large and negative ones, and exponents written the ways JSON allows (`2.5E-3`, `-1.5e-7`, `1.255E+2`). They must come back as the same doubles.

### Strings

Quotes, backslashes, slashes, tabs, line breaks, control characters, `\u0000`, DEL, U+2028 and U+2029, non-ASCII text, emoji and emoji sequences, a backslash followed by `u0041` as plain text (it must not be decoded a second time), and one string of 100,000 characters. Sent once as UTF-8 and once as `\u` escapes.

### Strings are decoded

Keys and values written with escaped letters, such as `\u0041rena` for `Arena`. A serializer writes them back as letters. A response that still has the escapes was copied from the request, not serialized, and fails.

### Nesting

32 levels of objects and arrays, alternating, with an integer and a fraction at every level.

### Wide and long

An object of 2,000 keys and an array of 20,000 integers.

### Formatting

A body indented with tabs, with CRLF line breaks and spaces around every token, must be read like a compact one.

### Keep-alive

Three documents on one connection, each answered in full, without the server closing it.

### 1 MiB body

A document of exactly 1,048,576 bytes, every value compared.

### Malformed body

A body cut off halfway, and one with a `]` closing a `{`, must each be answered with a `4xx`, not a `200`.

## JSON compliance: JSONTestSuite

The parsing cases of [JSONTestSuite](https://github.com/nst/JSONTestSuite), the test suite of RFC 8259 parsers, kept in `scripts/json-test-suite/` with its license. Every case is sent as a body, and every 25 cases a small document must still come back right, so a case that takes the server down is named.

### Rejects what is not JSON

All 188 `n_` cases: trailing commas, single quotes, `NaN` and `Infinity`, leading zeros, comments, unescaped control characters, invalid escapes, unclosed structures, 100,000 opening brackets, an empty body. Each must be answered with a `4xx`. A parser that accepts any of them is not strict enough for this test.

### Takes what is JSON

The 95 `y_` cases. The 73 that hold a document the profile itself could send must round-trip exactly, reordered by `k` like any other. The other 22 (a value other than an object or an array at the root, a key twice in one object, an integer past 2^53) may be answered or refused, but must not take the server down.

### Survives the implementation-defined

The 35 `i_` cases, such as lone surrogates, invalid UTF-8 and numbers too large for a double, may be answered or refused, but must not take the server down.

## Checked while the benchmark runs

Validation checks a server at rest; the benchmark checks it again under its own load. See [checked while the benchmark runs](../implementation/#checked-while-the-benchmark-runs): one wrong answer and the run does not count.

## Running locally

```bash
./scripts/validate.sh <framework>
```

This runs the checks for every profile listed in the framework's `meta.json`. To run only these checks against a server already listening on 8080:

```bash
python3 scripts/validate-json.py localhost 8080
```
