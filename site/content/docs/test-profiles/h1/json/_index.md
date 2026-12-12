---
title: JSON
seo_title: "JSON Round-Trip Benchmark"
description: "A JSON document of unknown structure posted over HTTP/1.1, parsed into a dynamic tree, its arrays reordered, and sent back: reading, changing and writing JSON in one request."
---

The client POSTs a JSON document of 2 to 24 KiB over **HTTP/1.1** on port 8080, with a structure the server does not know in advance: every body has a shape of its own. The server parses it into its dynamic JSON type, reorders every array in it by a number the request names, and sends the document back. Both halves of a JSON API are measured, reading a body and writing a response, with no class to bind either to, and the answer can't be copied or kept: it changes with every request. The other JSON profiles only serialize a dataset loaded at startup.

Scored, with weight 0 for its first week: it has its column, its ranking and its medals, but adds nothing to the composite yet. The board marks it **NEW**.

{{< cards >}}
  {{< card link="implementation" title="Implementation Guidelines" subtitle="Endpoint, request and response, what a document may hold, and the run plan." icon="code" >}}
  {{< card link="validation" title="Validation" subtitle="All checks executed by the validation script for this test profile." icon="check-circle" >}}
{{< /cards >}}
