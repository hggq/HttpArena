---
title: Validation
seo_title: "Uneven Load Benchmark: Validation Checks"
description: "The checks validate.sh runs for the uneven load benchmark."
---

The profile sends the baseline GET to `/baseline11`, so `validate.sh` runs the [baseline checks](/docs/test-profiles/h1/baseline/validation/) for every framework subscribed to `uneven-con`, whether or not it is subscribed to `baseline`. There are no checks of its own: how the load is spread is what the profile measures, not something a request can be checked for.
