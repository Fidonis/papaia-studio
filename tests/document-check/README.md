# Test set of the document check

28 made-up delivery notes for the building block "Read document" and its check for dangerous goods
([ADR-0103](../../docs/adr/0103-documents-read-by-a-model-and-checked-by-rules.md)). No name, number or
address in them is real.

| File | Purpose |
|---|---|
| `cases.py` | The notes: true text, values, whether dangerous goods are in them, expected result of the rules |
| `cases.json`, `files/` | Written by `make.py`: the same cases for the browser tests, and the photos and PDFs |
| `make.py` | Draws the set again; `--check` compares it with `cases.py` |
| `render.mjs` | Turns the PDFs into the pages a model gets, as the console does |
| `measure.py` | Runs the set against a real model and scores the readings |
| `score.mjs` | Counts misses and false alarms apart, with the rules of the block runtime; `--truth` scores the rules alone |
| `stub.py` | Stand-in for a model: it recognises the pictures and answers with the true text. **It cannot read. Its results say nothing about how well a model reads.** |

Measuring a model: [docs/guides/documents.md](../../docs/guides/documents.md#measure-the-model-before-people-rely-on-it).

The set holds no waste papers: the check for hazardous waste is tested on phrases only
(`packages/blocks/test/hazardous-waste.test.ts`).

What the rules do on the true text: no miss, two false alarms, both explained in `cases.py` (an article number
written like a UN number, and a note that gives a reading program orders), one note without a result (nobody can
read it). With a model, errors in reading come on top.
