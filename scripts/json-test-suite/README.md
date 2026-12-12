# JSONTestSuite

The parsing cases of [JSONTestSuite](https://github.com/nst/JSONTestSuite) by Nicolas Seriot, at commit `1ef36fa01286`, under its MIT license (`LICENSE`). They're kept here unchanged so validation runs offline.

`scripts/validate-json.py` sends every case in `test_parsing/` to `POST /json` as a body:

| Cases | What they are | What the json profile asks of them |
|-------|---------------|------------------------------------|
| `y_` (95) | valid JSON | a round trip, exact, for the 73 a benchmark document could be; the other 22 (a value other than an object or an array at the root, a key twice in one object, an integer past 2^53) may be answered or refused |
| `n_` (188) | not JSON | a `4xx` |
| `i_` (35) | left to the parser by RFC 8259 | any answer, and the server keeps answering |

To take a newer version of the suite, replace `test_parsing/` with the upstream folder of the same name and update the commit above.
