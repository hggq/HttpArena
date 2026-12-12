---
title: Implementation Guidelines
seo_title: "JSON Round-Trip Benchmark: Implementation Guide"
description: "Endpoint contract, what a posted document may hold, the limits an entry must accept, and the run plan of the dynamic JSON round-trip benchmark."
---
{{< type-rules standard="Must read the body with the framework's own request binding or its standard JSON library into that library's document model (its dynamic JSON type: JsonElement, JsonNode, map[string]any, serde_json::Value and the like), and write the response from it with the framework's standard JSON serializer. The body is parsed and the response serialized on every request: no caches of parsed bodies or of responses, and no part of the response copied from the request's bytes." tuned="May use any JSON library and framework-specific optimizations. The whole body must still be parsed into a data structure that holds the document, and the response serialized from it, on every request: no caches of parsed bodies or of responses, and no part of the response copied or spliced from the request's bytes." engine="No specific rules." >}}

The client POSTs a JSON document over HTTP/1.1 on port 8080, and its structure is not known in advance: every body has a shape of its own, and validation draws new ones on every run. The server parses it into its dynamic JSON type and sends the same document back. There is no class to bind it to: the test measures reading and writing JSON whose structure only the data knows.

## How it works

1. The server listens on **port 8080**, serving HTTP/1.1
2. On each `POST /json` with `Content-Type: application/json`, the server:
   - parses the body, a JSON object or array, into a document model
   - serializes the document from it and responds `200` with `Content-Type: application/json`
3. A body that is not valid JSON gets a `4xx`

Nothing is read from disk: everything the server needs is in the request.

## Request

```
POST /json HTTP/1.1
Content-Type: application/json
Content-Length: 208

{"version":4,"generated":"2026-03-14T09:26:53Z","orders":[{"uid":482913077,"summary":"Café \"Nova\" Panel","price":129.99,"qty":2,"lines":[{"sku":"KD-48213","n":5}],"zip":"02134","paid":true,"coupon":null}]}
```

## Response

```json
{"version":4,"generated":"2026-03-14T09:26:53Z","orders":[{"uid":482913077,"summary":"Café \"Nova\" Panel","price":129.99,"qty":2,"lines":[{"sku":"KD-48213","n":5}],"zip":"02134","paid":true,"coupon":null}]}
```

The same document, every value as it was sent: `2` stays an integer, `129.99` the same double, `"02134"` a string, `true` and `null` themselves. The next body may have an array at its root or its records keyed by their ids, and none of these keys.

Key order and whitespace are free, a number may be written in any notation that reads back as the same number, and non-ASCII may come back as UTF-8 or as `\u` escapes. Nothing else may change.

## What a document may hold

Nothing about the structure is fixed: an entry must not assume any key, type or shape, and the same key can hold a number in one object and a string, an array or an object in the next. What every document keeps to:

| What | Rule |
|------|------|
| Root | an object or an array |
| Nesting | up to 32 levels of objects and arrays |
| Keys | any string: empty, non-ASCII, escaped, `"0"`, `"$ref"`, and keys that differ only in case (`Name` and `name` are two keys). No object repeats a key. |
| Integers | written without a fraction or an exponent, within ±(2^53 − 1), so JavaScript's numbers hold them exactly. Use 64-bit integers, not 32-bit ones. |
| Other numbers | always have a fraction, so they are never whole: `2.0` and `1e5` are never sent. They come back as the same double. |
| Strings | any length and content, `\u0000` included, sent as UTF-8 or as `\u` escapes, sent back as the same strings |
| `true`, `false`, `null` | come back as they were: `true` is not `1`, and a `null` is not left out |
| `{}` and `[]` | come back as they were: an empty object stays an object |
| Body | up to 1 MiB |

An integer comes back as an integer and a fraction as a fraction: `2` written back as `2.0` fails. Because no whole number is ever sent with a fraction or an exponent, a parser that reads every number as a double (JavaScript, Go's `any`) writes each one back as the kind it came as.

Some defaults stop short of this. Raise them or go around them:

- Express's `express.json()` takes 100 KB and Spring WebFlux 256 KB: raise the limit to 1 MiB.
- ASP.NET Core's minimal API binding of a `JsonNode` parameter builds its objects with the web defaults, whose keys are case-insensitive: an object holding both `Name` and `name` fails. Bind a `JsonElement`, or read the body with `JsonNode.ParseAsync`.
- System.Text.Json stops at 64 levels and Ruby's `JSON.parse` at 100: both above 32, but a lower limit of your own fails.
- Lua's `cjson` writes an empty array as `{}`, and numbers with 14 significant digits, unless told otherwise (`decode_array_with_array_mt(true)`, `encode_number_precision(16)`). PHP's `json_decode($body, true)` turns `{}` and `{"0": …, "1": …}` into arrays: use object mode.
- A serializer set to leave out nulls or default values drops fields.

## Parameters

| Parameter | Value |
|-----------|-------|
| Endpoint | `POST /json` on port 8080, HTTP/1.1 |
| Bodies | 23, one per KiB from 2 to 24 KiB, each with a structure of its own, in `requests/json/` |
| Requests per connection | 25, then the connection closes and a new one moves on to the next body |
| Connections | 4096 |
| Warm-up | 1 round of 15 s, not measured |
| Runs | 3 of 15 s, the best kept |
| Load generator | gcannon |

The bodies wrap their records four ways, in turn: an array at the root, an object holding the list, the list one level further down, and an object keyed by the records' ids. A third of them carry their non-ASCII text as `\u` escapes. No two requests carry the same bytes: gcannon writes a random 9-digit integer into the first record of every request.

`scripts/json_bodies.py` writes the bodies. Changing them means changing `SIZES` there, or the generator, and running it again: the profile sends every file in `requests/json/`, and validation draws its documents from the same generator.

## Scoring

Scored for frameworks and engines, with **weight 0 for its first week**: the profile has its column, its ranking and its medals, but adds nothing to the composite yet. Its column header is marked **NEW**. See [weights](/docs/scoring/composite-score/#weights).
