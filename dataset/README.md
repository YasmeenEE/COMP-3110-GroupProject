# Line-Tracking Dataset

5 file pairs from 4 open-source projects in 4 languages, with 50 hand-verified line mappings.
The XML uses the same format as the instructor's evaluation dataset, so the same evaluator can read both.

## Files

Each pair has three files:

- `Name_1.ext`: the old version (the parent commit)
- `Name_2.ext`: the new version (the commit itself)
- `Name.xml`: the expected line mappings

| Test | Pair | Project (language) | Commit | Mappings | Main changes |
|---|---|---|---|---|---|
| TEST1 | RequestsApi | psf/requests (Python) | [00f066a](https://github.com/psf/requests/commit/00f066a467901bdbb107396c015c17275fb59cc6) | 10 | long lines split over several lines, a new function copied from an old one, deleted import |
| TEST2 | RequestsModels | psf/requests (Python) | [428fc9c](https://github.com/psf/requests/commit/428fc9c0bd889eb673fcfe0803e7eab0e3712ea6) | 10 | `try` blocks removed, code moved into another method and a new property, deletions |
| TEST3 | ProtoTypeAdapter | google/gson (Java) | [5187808](https://github.com/google/gson/commit/5187808233eff87bd2c8cc582d5ef545f755a5e5) | 10 | inner `try`/`catch` removed so the whole body is re-indented, two-line statements merged |
| TEST4 | ExpressRouter | expressjs/express (JavaScript) | [6911815](https://github.com/expressjs/express/commit/691181517117e0784493a8f877beb593923577b5) | 10 | block moved into a new inner function, checks rewritten and moved |
| TEST5 | CJSONUtils | DaveGamble/cJSON (C) | [491cf02](https://github.com/DaveGamble/cJSON/commit/491cf029b29ad819da210df05d14ed7dae4116c1) | 10 | function moved from the bottom to the top of the file, `for` loops rewritten as `while` loops |

## How the pairs were chosen

We searched the full history of each project for commits that change one source file with
roughly 10 to 140 lines added or removed. Test files and very small or very large files were
skipped. Each candidate was ranked by how many kinds of change its diff contains (moved lines,
edited lines, pure additions and deletions, and possible splits or merges), and we read the
top diffs by hand to pick ones that are real, non-trivial edits.

We used real commits instead of made-up edits so the changes are the kind developers actually
make. We picked four languages so the technique isn't only tested on Java, which is all the
instructor's dataset contains.

## How the mappings were made

In each pair we picked about 10 old lines around the changes so that, across the dataset,
every kind of change appears several times. We mapped each line by reading both versions side
by side, deciding from what the code does and not only from how similar the text looks. For
example, a deleted `try:` maps to -1 even when an unrelated new `try:` is nearby, and a closing
brace maps to the brace that closes the same block.

No tool was used to decide a mapping. After labelling, we compared every label with a plain
`diff` alignment and with our own tool, and rechecked each disagreement by hand.

## Conventions

These follow the instructor's dataset:

- **Unchanged, edited, re-indented or moved line:** `NEW` is the line it became.
- **Deleted line:** `NEW="-1"`.
- **Split** (one old line now spans several new lines): `NEW` is the first new line, and
  each other line is an `<ALT NEW="..."/>`.
- **Merge** (several old lines joined into one): each old line has the same `NEW`.
- `VERSION 1` maps each chosen line to itself, as in the instructor's files. Only
  `VERSION 2` counts as ground truth.

We also added a `TYPE` attribute to each `VERSION 2` mapping so results can be broken down
by kind of change: `same`, `reindented`, `modified`, `moved`, `split`, `merged` or `deleted`.
Parsers that don't know about `TYPE` can ignore it.

| Change type | Mappings |
|---|---|
| same | 7 |
| split | 8 |
| merged | 8 |
| deleted (-1) | 7 |
| moved | 7 |
| reindented | 7 |
| modified | 6 |
| **Total** | **50** |

## Licences

All source files are unchanged copies from their projects, under the licence each project
used at that commit: requests under ISC, gson under Apache 2.0, and express and cJSON under MIT.
