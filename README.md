# LHDiff - Steps 1–5

This is our COMP 3110 project. We are using Python to compare two versions of a file and find which lines in the old file match lines in the new file.

We have implemented all five steps of LHDiff.

## Step 1: Preprocessing

Prepare each line before comparing:

- Lowercase all letters
- Collapse extra whitespace to a single space
- Trim leading/trailing spaces

Example:

Before: `FileReader fr = new FileReader(path);`

After: `filereader fr = new filereader(path);`

Code: `src/preprocessing.py`

## Step 2: Detect Unchanged Lines

Compare normalized files with Python's `difflib.SequenceMatcher`.

Results:

- **Mapping:** exact unchanged matches (`old-new`)
- **Left list:** old lines still unresolved
- **Right list:** new lines still unresolved

Code: `src/detect_unchanged.py`

## Step 3: Generate Candidate List (SimHash)

For each unmatched old line, rank possible new-line matches without using Levenshtein:

1. Build a 32-bit SimHash fingerprint of the line **content**
2. Build separate SimHash fingerprints for **upper** and **lower** context (up to 4 lines each)
3. Compare old/new fingerprints with Hamming distance (XOR + bit count)
4. Convert distances to similarity and combine with the 60/40 weights:

```text
content_sim = 1 - Hamming(content) / 32
context_sim = average of above↔above and below↔below similarities
score       = 0.6 * content_sim + 0.4 * context_sim
```

5. Keep the top **k=15** candidates per old line (or all if fewer than 15)

Empty / punctuation-only context regions are ignored so they do not inflate scores. Upper and lower context stay distinct.

Code:

- `src/simhash_util.py` — SimHash + Hamming distance
- `src/context_extractor.py` — above/below context windows
- `src/generate_candidates.py` — candidate ranking

## Step 4: Resolve Conflicts

For each old line, score only its Step 3 candidates with **textual** similarity (not SimHash):

```text
combined = 0.6 * content_similarity + 0.4 * context_similarity
```

- Content similarity: RapidFuzz ratio
- Context similarity: TF-IDF cosine on above/below regions separately

Keep the best one-to-one matches that clear the threshold (default `0.45`).

Code:

- `src/similarity.py` — content similarity
- `src/context_similarity.py` — context similarity
- `src/match_candidates.py` — conflict resolution

## Step 5: Detect Line Splits and Merges

A **split** is one old line broken over several new lines. A **merge** is several old lines joined into one new line. Step 5 only uses lines left unmatched by Steps 2–4.

Lines are compared with all whitespace removed, using normalized Levenshtein:

```text
similarity = 1 - Levenshtein(old, joined) / max(len(old), len(joined))
```

For each unmatched old line, each unmatched new line is tried as the start of a group, in two ways:

- **Best length:** join the next 1, 2, 3… lines and keep the group that scores highest
- **Pieces in order:** each line must match the next part of the old line; up to 2 lines that don't fit (e.g. an added comment) are skipped and left unmatched

The higher-scoring group is kept if it has 2+ lines and scores above `0.8`. A line holding only closing brackets (like `)`) right after the group is added while brackets are still open.

- A Step 4 match can be grown into a split, since Step 4 may match just the first piece
- If two groups want the same line, the higher score wins
- Merges are found by running the same detection with the two files swapped

Examples:

- Split (slide 42): `L40 -> {R20, R21, R22}`
- Merge: `{L2, L3} -> R2`

Code: `src/detect_line_split.py`

## Project Files

- `src/preprocessing.py` — Step 1
- `src/detect_unchanged.py` — Step 2
- `src/simhash_util.py` — SimHash helpers
- `src/context_extractor.py` — context windows
- `src/generate_candidates.py` — Step 3
- `src/similarity.py` — content similarity (Step 4)
- `src/context_similarity.py` — context similarity (Step 4)
- `src/match_candidates.py` — Step 4
- `src/detect_line_split.py` — Step 5 (splits and merges)
- `src/__init__.py` — package exports
- `main.py` — CLI entry point
- `examples/` — sample old/new files
- `requirements.txt` — dependencies
- `README.md` — this file

## Setup

Requires Python 3.10+.

```bash
cd COMP-3110-GroupProject
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Dependencies: `rapidfuzz`, `scikit-learn`

## How to Run

```bash
python main.py examples/filereader_old.txt examples/filereader_new.txt
```

Example output:

```text
# Step 2: unchanged lines (old-new):
1-1
2-3
4-5
7-9

# Left list (old lines to resolve):
  3, 5, 6, 8
# Right list (new lines to resolve):
  2, 4, 6, 7, 8

# Step 3: SimHash candidate list (new_line(score), best first):
  old 3: 4(0.731), 6(0.556), 2(0.512), 7(0.431), 8(0.400)
  old 5: 6(0.812), 4(0.688), 7(0.600), 2(0.556), 8(0.475)
  old 6: 7(0.738), 6(0.500), 8(0.463), 2(0.425), 4(0.406)
  old 8: 8(0.788), 6(0.537), 2(0.438), 7(0.400), 4(0.344)

# Step 4: similarity matches (old-new):
3-4
5-6
6-7

# Step 5: line splits (old line -> new lines):
  (none)

# Step 5: line merges (old lines -> new line):
  (none)

# Final mapping (old-new):
1-1
2-3
3-4
4-5
5-6
6-7
7-9

# Still unmatched (old / deleted):
  8
# Still unmatched (new / added):
  2, 8
```

`2-3` means old line 2 matches new line 3. In Step 3, `old 3: 4(0.731)` means new line 4 is the best SimHash candidate for old line 3 with score 0.731.

Line split example (slide 41):

```bash
python main.py examples/linesplit_old.txt examples/linesplit_new.txt
```

Step 5 finds `L1 -> {R1, R2, R3}`.

Show normalized lines (Step 1):

```bash
python main.py examples/filereader_old.txt examples/filereader_new.txt --show-normalized
```

### Steps 1–3 only

```python
from src import detect_unchanged, generate_candidates

old = open("examples/filereader_old.txt").read().splitlines()
new = open("examples/filereader_new.txt").read().splitlines()

res = detect_unchanged(old, new)
cands = generate_candidates(old, new, res.left_list, res.right_list)

print(res.format_mapping())
print(cands.format())
```

## Using the Code

```python
from src import (
    preprocess,
    detect_unchanged,
    generate_candidates,
    resolve_conflicts,
    detect_line_splits,
    detect_line_merges,
)

old_lines = [...]
new_lines = [...]

res = detect_unchanged(old_lines, new_lines)
candidates = generate_candidates(
    old_lines, new_lines, res.left_list, res.right_list
)
matches = resolve_conflicts(old_lines, new_lines, candidates=candidates)

still_left = [o for o in res.left_list if o not in matches]
still_right = [n for n in res.right_list if n not in matches.values()]
splits = detect_line_splits(
    old_lines, new_lines, still_left, still_right, step4_matches=matches
)

# Merges use the lines the splits didn't take
used = {n for group in splits.values() for n in group}
merges = detect_line_merges(
    old_lines, new_lines,
    [o for o in still_left if o not in splits],
    [n for n in still_right if n not in used],
)
```

## Next Steps

Still to do (project goals, slides 53–55):

- **Goal 2:** Evaluate the tool on a new dataset of at least 25 files, plus the old dataset
- **Goal 3:** Evaluate the bug-history extension below on additional real bug fixes

## Bug-tracking extension

Identify likely bug-fix commits and trace their changed old lines to candidate
bug-introducing changes using Git history and the complete Steps 1–5 mapper:

```bash
python bug_tracker.py /path/to/repository --ref main
python bug_tracker.py /path/to/repository --fix FIX_SHA --format json --output report.json
python -m unittest discover -s tests -v
```

Reports include candidate commits, original affected lines, classification
reasons, changed-file and line counts, and a record for each altered text line.
JSON reports also store the historical paths, line mappings, authors, and dates.
An optional regression test can verify the first failing revision within a
supplied single-parent history range:

```bash
python bug_tracker.py /path/to/repository --fix FIX_SHA --verify-good GOOD_SHA --format json --output verified.json --test-command python /absolute/path/check_bug.py
```

Line origins remain candidates for review. Verification establishes when the
supplied test first fails in the selected range; it does not prove that every
altered line caused the bug. See [the guide](docs/BUG_TRACKING.md) for setup,
PowerShell commands, report fields, verification, and limits. The earlier
[repository review](docs/REPOSITORY_REVIEW.md) records the original branch snapshot.
