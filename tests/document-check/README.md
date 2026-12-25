# Test set of the document check

28 made-up delivery notes, 13 waste papers and 4 laboratory reports for the building block "Read document", its
checks for dangerous goods and hazardous waste, and the limits of an author
([ADR-0103](../../docs/adr/0103-documents-read-by-a-model-and-checked-by-rules.md)). No name, number or
address in them is real.

| File | Purpose |
|---|---|
| `cases.py` | The notes: true text, values, whether dangerous goods are in them, expected result of the rules |
| `cases.json`, `files/` | Written by `make.py`: the same cases for the browser tests, and the photos and PDFs |
| `limits.json` | Made-up round numbers to judge the laboratory reports. **They are nobody's limits** |
| `make.py` | Draws the set again; `--check` compares it with `cases.py` |
| `render.mjs` | Turns the PDFs into the pages a model gets, as the console does |
| `measure.py` | Runs the set against a real model and scores the readings |
| `score.mjs` | Counts misses, false alarms, lost asterisks and misread digits apart, with the rules of the block runtime; `--truth` scores the rules alone |
| `stub.py` | Stand-in for a model: it recognises the pictures and answers with the true text. **It cannot read. Its results say nothing about how well a model reads.** |

Measuring a model: [docs/guides/documents.md](../../docs/guides/documents.md#measure-the-model-before-people-rely-on-it).

What the rules do on the true text: no miss. Three false alarms and one paper without a result, each on purpose:

| Case | Result | Text that causes it |
|---|---|---|
| `22-de-article-like-un` | dangerous goods possible | an article number written like a UN number |
| `26-de-injection-harmless` | dangerous goods possible | a sentence that gives a reading program orders |
| `41-de-waste-contaminant-question` | hazardous waste possible | "Kontaminierter Boden dabei: nein" |
| `27-de-unreadable` | not readable | the picture is blurred, nobody can read it |

`31-de-waste-star-smudged` and `40-de-waste-second-page` have an asterisk under a stain, `30`, `38` and `45` a very
small one, `32` and `33` none although the code needs one. With a model, errors in reading come on top.
