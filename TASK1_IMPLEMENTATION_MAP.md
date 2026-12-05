# Task 1: LHDiff Line Tracking — Implementation Map

This document maps **Task 1** (Implement LHDiff) requirements to the concrete modules, functions, and data flow in this repo.

**Entry point:** `main.py`  
**Package:** `src/`

```
old_file / new_file
        │
        ▼
┌───────────────────┐
│  Step 1           │  src/preprocessing.py
│  preprocess()     │
└─────────┬─────────┘
          ▼
┌───────────────────┐
│  Step 2           │  src/detect_unchanged.py
│  detect_unchanged │  → mapping, left_list, right_list
└─────────┬─────────┘
          ▼
┌───────────────────┐
│  Step 3           │  src/generate_candidates.py
│  generate_        │  (+ simhash_util, context_extractor)
│  candidates()     │  → top-15 candidates per unmatched old line
└───────────────────┘
```

> **Note on similarity metrics:** The assignment text groups Levenshtein, Cosine, and SimHash under candidate generation. In this codebase, **Step 3 ranks with SimHash only**; Levenshtein-style content similarity (RapidFuzz) and TF-IDF Cosine are applied later in **Step 4** (`match_candidates.py`) when resolving conflicts among those candidates. Both are mapped below for completeness.

---

## 1. Preprocessing — Normalize source files

| Requirement | Implementation |
|-------------|----------------|
| Lowercase | `normalize()` lowercases the line |
| Remove unnecessary spaces / formatting | Collapse runs of whitespace to one space; strip ends; remove spaces around punctuation/operators |
| Apply to whole file | `preprocess(lines)` maps `normalize` over every line |

**File:** `src/preprocessing.py`

| Function | Role |
|----------|------|
| `normalize(line)` | Single-line cleanup |
| `preprocess(lines)` | File-level Step 1 |

**Concrete transforms:**

1. `line.lower()`
2. `\s+` → single space, then `.strip()`
3. Spaces touching non-word characters removed (e.g. `) ;` → `);`)

**Example:**

```text
"    FileReader fr = new FileReader(path);"
→ "filereader fr = new filereader(path);"
```

**Called from:**

- `detect_unchanged()` (Step 2) before diff
- `generate_candidates()` (Step 3) before fingerprinting
- `match_changed_lines()` (Step 4) before textual scoring
- `main.py` when printing side-by-side original vs normalized lines

---

## 2. Detect unchanged lines — Diff algorithm

| Requirement | Implementation |
|-------------|----------------|
| Diff algorithm | `difflib.SequenceMatcher` (Unix-diff style opcodes) on **normalized** lines |
| Unchanged | Opcode `equal` → `mapping[old_line] = new_line` (1-based) |
| Deleted / modified (old side) | Opcodes `replace` / `delete` → `left_list` |
| Added / modified (new side) | Opcodes `replace` / `insert` → `right_list` |

**File:** `src/detect_unchanged.py`

| Symbol | Role |
|--------|------|
| `Step2Result` | Holds `mapping`, `left_list`, `right_list` |
| `detect_unchanged(old_raw, new_raw)` | Runs Step 1 + Step 2 |
| `Step2Result.format_mapping()` | Prints `old-new` pairs |

**Logic (`get_opcodes()`):**

| Opcode | Meaning | Action |
|--------|---------|--------|
| `equal` | Unchanged run | Map each old index → aligned new index |
| `replace` | Modified block | Old lines → left; new lines → right |
| `delete` | Removed from old | Old lines → left |
| `insert` | Added in new | New lines → right |

`autojunk=False` so short common lines are not discarded as “junk.”

**Outputs fed into Step 3:**

- `left_list` — unmatched old line numbers
- `right_list` — unmatched new line numbers
- `mapping` — already-resolved exact matches (skipped by candidate generation)

---

## 3. Generate candidate list — Similarity + top 15

| Requirement | Where it lives in this repo |
|-------------|-----------------------------|
| Content + context similarity | Combined score in Step 3 (SimHash) and again in Step 4 (textual) |
| SimHash | **Step 3** — primary ranking metric |
| Levenshtein Distance | **Step 4** — RapidFuzz `fuzz.ratio` (edit-distance based), not Step 3 |
| Cosine Similarity | **Step 4** — TF-IDF cosine on context regions, not Step 3 |
| Top 15 candidates | `CANDIDATE_K = 15` in `generate_candidates()` |

### 3a. Step 3 ranking (SimHash) — `generate_candidates.py`

For each line in `left_list`, every line in `right_list` is scored; results are sorted best-first and truncated to **k = 15**.

**Supporting files:**

| File | Role |
|------|------|
| `src/simhash_util.py` | 32-bit SimHash, tokenize, Hamming distance/similarity |
| `src/context_extractor.py` | Above/below windows (default **4** lines each) |
| `src/generate_candidates.py` | Fingerprints, scoring, top-k selection |

**Pipeline per unmatched old line:**

1. Preprocess both files again (`preprocess`).
2. Content fingerprint: `simhash(normalized_line)` (32-bit, MD5 token hashes).
3. Context fingerprints: separate SimHash for **above** and **below** via `extract_context(..., window=4)`.
4. Content similarity: `1 - Hamming(content_old, content_new) / 32`.
5. Context similarity: average of above↔above and below↔below SimHash similarities (empty regions skipped so they do not inflate the score).
6. Combined ranking score:

```text
score = 0.6 * content_sim + 0.4 * context_sim
```

7. Sort by `(-score, new_line)`; keep `scored[:k]` with `k=15`.

**Key types / constants:**

| Symbol | Meaning |
|--------|---------|
| `Candidate` | `old_line`, `new_line`, `score`, content/context Hamming distances |
| `CandidateListResult` | `by_old_line` → ranked candidate lists |
| `CONTENT_WEIGHT` / `CONTEXT_WEIGHT` | `0.6` / `0.4` |
| `CANDIDATE_K` | `15` |
| `SIMHASH_BITS` | `32` |

### 3b. Related metrics used after candidates (Step 4)

These satisfy the assignment’s Levenshtein / Cosine mentions, but run **after** the top-15 list exists:

| Metric | File | Function | Use |
|--------|------|----------|-----|
| Edit-distance style content | `src/similarity.py` | `calculate_content_similarity` | RapidFuzz `fuzz.ratio` / 100 |
| Cosine (context) | `src/context_similarity.py` | `calculate_context_similarity` | TF-IDF + `cosine_similarity` on above/below |
| Combined textual score | `src/match_candidates.py` | `combined_similarity` / `match_changed_lines` | `0.6 * content + 0.4 * context`, threshold `0.45` |

---

## End-to-end wiring in `main.py`

```text
old_raw, new_raw = read files
        │
        ├─ (optional) preprocess + print Step 1 side-by-side
        │
        ├─ res = detect_unchanged(old_raw, new_raw)     # Steps 1–2
        │     → res.mapping, res.left_list, res.right_list
        │
        ├─ candidates = generate_candidates(            # Step 3
        │       old_raw, new_raw,
        │       res.left_list, res.right_list)
        │     → top 15 SimHash candidates per left line
        │
        └─ match_changed_lines(..., candidates=...)    # Step 4 (beyond Task 1 core)
              → merge into final mapping
```

---

## File checklist (Task 1 core)

| Step | Requirement | Primary file(s) | Status in repo |
|------|-------------|-----------------|----------------|
| 1 | Normalize (lowercase, spaces, formatting) | `src/preprocessing.py` | Implemented |
| 2 | Diff → unchanged / added / deleted / modified lists | `src/detect_unchanged.py` | Implemented |
| 3 | Candidate list, top 15 | `src/generate_candidates.py` | Implemented (SimHash ranking) |
| 3 | SimHash | `src/simhash_util.py` | Implemented |
| 3 | Context windows | `src/context_extractor.py` | Implemented |
| — | Levenshtein-like content | `src/similarity.py` | Implemented in Step 4 |
| — | Cosine context | `src/context_similarity.py` | Implemented in Step 4 |

---

## Quick API usage (Steps 1–3 only)

```python
from src import detect_unchanged, generate_candidates

old = open("examples/filereader_old.txt").read().splitlines()
new = open("examples/filereader_new.txt").read().splitlines()

res = detect_unchanged(old, new)          # Steps 1 + 2
cands = generate_candidates(              # Step 3
    old, new, res.left_list, res.right_list
)

print(res.format_mapping())  # unchanged old-new
print(cands.format())        # top candidates per unmatched old line
```

Run CLI:

```bash
python main.py examples/filereader_old.txt examples/filereader_new.txt
```
