# COMP-3110 — LHDiff Line Tracking

Python implementation of **LHDiff**: compare two versions of a file, map corresponding lines, evaluate accuracy on datasets, and (optionally) trace bug-fix lines backward through Git history to find candidate bug-introducing changes.

Requires **Python 3.10+** and Git (for Task 3).

```bash
cd COMP-3110-GroupProject
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Dependencies: `rapidfuzz`, `scikit-learn`.

---

## Project overview (3 tasks)

| Task | Goal | Entry points |
|------|------|----------------|
| **1** | Implement LHDiff (Steps 1–5 + output) | `main.py`, `src/` |
| **2** | Dataset + accuracy evaluation | `dataset/`, `datasets/provided/eclipseTest/`, `scripts/evaluate_mapping.py` |
| **3** | Identify bug-introducing changes | `bug_tracker.py`, `src/bug_tracking/` |

---

## Task 1: Implement LHDiff

Pipeline (orchestrated by `main.py` and reused by `src/line_mapping.py`):

```text
old_file / new_file
        │
        ▼
 Step 1  preprocess / normalize          src/preprocessing.py
        │
        ▼
 Step 2  detect unchanged / left / right src/detect_unchanged.py
        │
        ▼
 Step 3  top-15 SimHash candidates       src/generate_candidates.py
        │                                 (+ simhash_util, context_extractor)
        ▼
 Step 4  resolve conflicts (threshold)   src/resolve_conflicts.py
        │                                 (+ context_similarity; RapidFuzz path in match_candidates)
        ▼
 Step 5  line splits / merges            src/detect_line_split.py
        │
        ▼
 Output  old ↔ new line mapping          main.py / line_mapping.map_lines
```

### Step → file → function map

| # | Requirement | File(s) | Key functions / symbols |
|---|-------------|---------|-------------------------|
| **1** | Preprocessing: lowercase, collapse spaces, strip formatting noise | `src/preprocessing.py` | `normalize()`, `preprocess()` |
| **2** | Diff → unchanged / added / deleted / modified | `src/detect_unchanged.py` | `detect_unchanged()`, `Step2Result` (`mapping`, `left_list`, `right_list`) |
| **3** | Candidate list (content + context), keep top **15** | `src/generate_candidates.py` | `generate_candidates()`, `Candidate`, `CandidateListResult`, `CANDIDATE_K = 15` |
| **3** | SimHash + Hamming similarity | `src/simhash_util.py` | `simhash()`, `hamming_distance()`, `hamming_similarity()` |
| **3** | Above/below context windows (default 4 lines) | `src/context_extractor.py` | `extract_context()`, `region_text()`, `is_empty_region()` |
| **4** | Resolve conflicts with combined similarity + threshold | `src/resolve_conflicts.py` | `resolve_conflicts()`, `combined_similarity()`, `calculate_text_similarity()` (Levenshtein), `THRESHOLD = 0.45` |
| **4** | Cosine context similarity (TF-IDF) | `src/context_similarity.py` | `calculate_context_similarity()` |
| **4** | Alternate RapidFuzz content path (legacy / helper) | `src/similarity.py`, `src/match_candidates.py` | `calculate_content_similarity()`, `match_changed_lines()` |
| **5** | Detect line splits (1 old → many new) and merges | `src/detect_line_split.py` | `detect_line_splits()`, `detect_line_merges()`, `similarity()` (normalized Levenshtein), `SPLIT_THRESHOLD = 0.8` |
| **6** | Print / return final mapping | `main.py`, `src/line_mapping.py` | `_main()`, `_format_final()`, `map_lines()` |

**Metric placement note:** assignment text groups Levenshtein, Cosine, and SimHash under candidate generation. In this repo:

- **Step 3** ranks candidates with **SimHash** only (`0.6 * content + 0.4 * context`).
- **Step 4** rescores those candidates with **Levenshtein** content similarity and **TF-IDF cosine** context similarity (same 60/40 weights; keep matches ≥ `0.45`).
- **Step 5** uses **normalized Levenshtein** on compacted (whitespace-stripped) text for splits/merges.

### Run Task 1

```bash
# Full Steps 1–5 on sample files
python main.py examples/filereader_old.txt examples/filereader_new.txt

# Line-split example
python main.py examples/linesplit_old.txt examples/linesplit_new.txt

# Also print Step 1 normalized lines (original | normalized)
python main.py examples/filereader_old.txt examples/filereader_new.txt --show-normalized
```

Output includes unchanged pairs (`old-new`), left/right unresolved lists, top SimHash candidates, Step 4 matches, splits/merges, and the final mapping table.

**Library usage:**

```python
from src import (
    detect_unchanged,
    generate_candidates,
    resolve_conflicts,
    detect_line_splits,
    detect_line_merges,
)
from src.line_mapping import map_lines

old = open("examples/filereader_old.txt").read().splitlines()
new = open("examples/filereader_new.txt").read().splitlines()

# One-shot mapping (Steps 1–5; returns {old_line: [new_line(s)]})
print(map_lines(old, new))

# Or step by step:
res = detect_unchanged(old, new)
cands = generate_candidates(old, new, res.left_list, res.right_list)
matches = resolve_conflicts(old, new, candidates=cands)
still_left = [o for o in res.left_list if o not in matches]
still_right = [n for n in res.right_list if n not in matches.values()]
splits = detect_line_splits(old, new, still_left, still_right, step4_matches=matches)
```

Public exports are listed in `src/__init__.py`. Detailed Step 1–3 notes: `TASK1_IMPLEMENTATION_MAP.md`.

---

## Task 2: Dataset and evaluation

| Requirement | Where it lives |
|-------------|----------------|
| Collect real-world source files | `dataset/` (custom pairs from requests, gson, express, cJSON) and `datasets/provided/eclipseTest/` (instructor Eclipse/Java set) |
| Create modifications | Real commits recorded in `dataset/README.md` (splits, merges, moves, deletes, renames, re-indents) |
| Ground truth (manual line mappings) | `dataset/*.xml` and `datasets/provided/eclipseTest/*.xml` (`ORIG` / `NEW` / optional `<ALT>` for splits) |
| Run evaluation | `scripts/evaluate_mapping.py` → runs Steps 1–5 via local `map_lines()` |
| Measure accuracy | `classify()`, `tally()`, `report()` — correct vs incorrect; error buckets: missed, spurious, wrong line, split mismatch |
| Compare vs other tools | Results discussion in `docs/EVALUATION.md`; bug-tracking synthetic compare vs `git blame` in `scripts/evaluate_bug_tracking.py` |

### Scoring (evaluator)

For each ground-truth `<LOCATION>`:

- **correct** — predicted new-line set equals expected (`NEW` + any `<ALT>`; `-1` = deleted)
- **missed** — tool predicted deleted (`-1`) but the line still exists *(related to “eliminated”)*
- **spurious** — tool mapped a line that ground truth marks deleted
- **wrong line / split mismatch** — mapped, but to the wrong target(s) *(related to “changed”)*

```text
Accuracy (%) = correct mappings / total ground-truth mappings × 100
```

### Run Task 2

Pass **any number of dataset folders**; each gets a row, plus a **Combined** row when you pass more than one:

```bash
# Default: provided eclipseTest + custom dataset/
python scripts/evaluate_mapping.py

# Explicit folders (same as default)
python scripts/evaluate_mapping.py datasets/provided/eclipseTest dataset

# As many folders as you want
python scripts/evaluate_mapping.py datasets/provided/eclipseTest dataset path/to/another_ds

# Custom display names (one --name per folder, same order)
python scripts/evaluate_mapping.py datasets/provided/eclipseTest dataset \
  --name "Provided dataset" --name "New dataset"

# Full per-dataset breakdown after the summary table
python scripts/evaluate_mapping.py datasets/provided/eclipseTest dataset --detailed

# Spot-check one pair with the CLI mapper
python main.py dataset/RequestsApi_1.py dataset/RequestsApi_2.py
```

Output shape:

```text
Example evaluation results:

Dataset                  Total   Correct   Incorrect    Accuracy
----------------------------------------------------------------
Provided dataset           ...       ...         ...      xx.xx%
New dataset                ...       ...         ...      xx.xx%
Combined dataset           ...       ...         ...      xx.xx%
```

Write-up of provided-dataset accuracy and error analysis: [`docs/EVALUATION.md`](docs/EVALUATION.md).  
Custom dataset design notes: [`dataset/README.md`](dataset/README.md).

---

## Task 3: Identify bug-introducing changes

SZZ-style extension: find likely **bug-fix** commits, take fixed lines, track them **backward** with LHDiff (`map_lines`), and report candidate **bug-introducing** commits.

| Requirement | File(s) | Key functions |
|-------------|---------|---------------|
| Find bug-fix commits (message heuristics) | `src/bug_tracking/classifier.py` | `classify_fix()`, `FixClassification`, `is_source_path()` |
| Git history / file snapshots | `src/bug_tracking/git_repository.py` | `GitRepository`, `Commit`, `Change` |
| Identify fixed / altered lines; trace predecessors | `src/bug_tracking/tracker.py` | `BugTracker.analyze_fix()`, `affected_old_lines()`, `trace()`, `mapping()`, `links()` |
| LHDiff for version-to-version mapping | `src/line_mapping.py` | `map_lines()` (Steps 1–5) |
| Optional: verify first failing revision | `src/bug_tracking/verification.py` | `verify_first_failure()` |
| CLI + report output | `bug_tracker.py` | `main()`, `format_text()` |
| Tests / synthetic evaluation | `tests/`, `scripts/evaluate_bug_tracking.py` | unittest suite; compare vs basic `git blame` |

### Run Task 3

```bash
# Scan a repo for likely fix commits (from a ref)
python bug_tracker.py /path/to/repository --ref main
python bug_tracker.py /path/to/repository --ref main --limit 200 --format json --output report.json

# Analyze an explicit fix commit
python bug_tracker.py /path/to/repository --fix FIX_SHA --format json --output reports/fix.json

# Optional regression verification (known-good → first failure)
python bug_tracker.py /path/to/repository \
  --fix FIX_SHA \
  --verify-good GOOD_SHA \
  --format json --output verified.json \
  --test-command python /absolute/path/check_bug.py

# Unit tests + synthetic bug-tracking evaluation
python -m unittest discover -s tests -v
python -m scripts.evaluate_bug_tracking
```

Example on this repo (import-fix history):

```bash
python bug_tracker.py . --fix 0f1829b --format json --output reports/import-fix.json
```

Full field reference, PowerShell notes, and limits: [`docs/BUG_TRACKING.md`](docs/BUG_TRACKING.md).

---

## Repository layout

```text
main.py                      Task 1 CLI (Steps 1–5)
bug_tracker.py               Task 3 CLI
src/
  preprocessing.py           Step 1
  detect_unchanged.py        Step 2
  generate_candidates.py     Step 3
  simhash_util.py            SimHash helpers
  context_extractor.py       Context windows
  resolve_conflicts.py       Step 4 (primary)
  match_candidates.py        Step 4 (RapidFuzz helper path)
  similarity.py              RapidFuzz content similarity
  context_similarity.py      TF-IDF cosine context
  detect_line_split.py       Step 5
  line_mapping.py            Reusable Steps 1–5 API
  bug_tracking/              Task 3 package
scripts/
  evaluate_mapping.py        Task 2 accuracy evaluator
  evaluate_bug_tracking.py   Task 3 synthetic evaluation
dataset/                     Custom ground-truth pairs
datasets/provided/eclipseTest/  Instructor dataset
examples/                    Small demo old/new files
tests/                       Unit tests (esp. bug tracking)
docs/                        Evaluation & bug-tracking write-ups
requirements.txt
```

---

## Defaults (useful when reading scores)

| Setting | Value | Defined in |
|---------|-------|------------|
| Candidate list size | `15` | `generate_candidates.CANDIDATE_K` |
| Content / context weights | `0.6` / `0.4` | Steps 3 and 4 |
| Step 4 match threshold | `0.45` | `resolve_conflicts.THRESHOLD` |
| Step 5 split/merge threshold | `0.8` | `detect_line_split.SPLIT_THRESHOLD` |
| Context window | `4` lines above/below | `context_extractor.extract_context` |

---

