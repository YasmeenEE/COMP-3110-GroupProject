# Task 3: Evaluation of Our LHDiff Technique

## 1. Setup

**Dataset.** We used the instructor's dataset (`datasets/provided/eclipseTest`): 23 Java files from Eclipse, 51 file-version pairs, and 546 ground-truth line mappings in XML.

- `Name_1.java` is the original file, and `ORIG` line numbers point into it.
- Version *k* compares `Name_1.java` with `Name_k.java`. Version 1 compares the file with itself, so it is an identity check. BaseTypes has 7 versions and every other file has 2.
- `NEW="-1"` means the line was deleted. `<ALT NEW=..>` means the line was split across several new lines (RefreshLocal).

**Technique.** The full pipeline (Steps 1–5) runs exactly as in `main.py`, with default settings: SimHash top-k = 15, Step 4 threshold = 0.45, and Step 5 split threshold = 0.8.

**Scoring.** Each `<LOCATION>` element counts as one ground-truth mapping. A mapping is **correct** only when the set of new lines our tool predicts equals the expected set (`NEW` plus any `ALT`). If our tool leaves an old line unmapped, the prediction is `-1`, and it is correct only when the ground truth is also `-1`. A missing prediction for a line that still exists counts as incorrect.

```
Accuracy (%) = correct mappings / total ground-truth mappings evaluated x 100
```

To reproduce the results:

```bash
python scripts/evaluate_mapping.py   # prints all results to the terminal
```

## 2. Results

| Dataset                                   | Total | Correct | Incorrect | Accuracy   |
|-------------------------------------------|------:|--------:|----------:|-----------:|
| **Provided dataset (all versions)**       | **546** | **499** | **47**  | **91.39%** |
| Changed versions only (v ≥ 2)             |   298 |     253 |        45 |     84.90% |
| Identity versions only (v1)               |   248 |     246 |         2 |     99.19% |

The headline number is **91.39%**. Version 1 pairs only compare a file with itself, so they inflate that figure. The more honest measure of how well the technique tracks *real* changes is **84.90%** on the changed versions.

### 2.1 Per file (changed version, v2; BaseTypes v2–v7 combined)

| File | Total | Correct | Accuracy | What changed (from `TestCaseDescription.txt`) |
|---|--:|--:|--:|---|
| BaseTypes (v2–v7) | 60 | 60 | 100.00% | comments added, block moved down |
| DialogCustomize | 8 | 8 | 100.00% | |
| DirectoryDialog | 3 | 3 | 100.00% | variable rename and add |
| GC2 | 11 | 11 | 100.00% | |
| JavaCodeScanner | 13 | 13 | 100.00% | renamed method, many changes |
| JavaModelManager | 6 | 6 | 100.00% | fields become public |
| JavaPerspectiveFactory | 8 | 8 | 100.00% | |
| RefreshLocal | 6 | 6 | 100.00% | line split |
| ResourceInfo | 13 | 13 | 100.00% | |
| GC | 13 | 12 | 92.31% | deletes, rename, three lines moved |
| ArrayReference | 12 | 11 | 91.67% | deletes, rename, lines moved |
| CPListLabelProvider | 12 | 11 | 91.67% | method rename, many deletes |
| CompilationUnitDocumentProvider | 17 | 15 | 88.24% | try/catch wrapped around code |
| ResourceCompareInput | 15 | 13 | 86.67% | |
| asdf | 6 | 5 | 83.33% | |
| FontData | 14 | 11 | 78.57% | many adds with repeated code, rename |
| ASTResolving | 18 | 13 | 72.22% | many renames, if → switch |
| BuildPathsPropertyPage | 13 | 9 | 69.23% | reordering |
| DeltaProcessor | 12 | 8 | 66.67% | big change, many deletes |
| SaveManager | 6 | 4 | 66.67% | severe change, deletes and adds |
| PluginSearchScope | 8 | 5 | 62.50% | method rename, changes, deletes |
| TabFolder | 12 | 6 | 50.00% | |
| DoubleCache | 12 | 2 | 16.67% | many lines merged into one |

### 2.2 Additional experiments

**By kind of ground-truth mapping (changed versions only)**

| Kind | Total | Correct | Accuracy |
|---|--:|--:|--:|
| Same line number | 26 | 25 | 96.15% |
| Moved / shifted line | 225 | 191 | 84.89% |
| Deleted line (`-1`) | 45 | 35 | 77.78% |
| Line split (`ALT`) | 2 | 2 | 100.00% |

**By the step that produced the prediction (all versions)**

| Step | Total | Correct | Accuracy |
|---|--:|--:|--:|
| Step 2 – unchanged (diff) | 300 | 297 | 99.00% |
| Step 4 – similarity match | 182 | 165 | 90.66% |
| Step 5 – line split | 2 | 2 | 100.00% |
| Unmapped (predicted `-1`) | 62 | 35 | 56.45% |

**Types of error (47 total)**

| Error type | Count |
|---|--:|
| Missed: we predicted `-1` but the line still exists | 27 |
| Spurious: we mapped a line that was actually deleted | 10 |
| Wrong line: mapped to a different new line | 10 |

## 3. Discussion

### Where the technique works well

- **Unchanged and shifted lines.** Step 2 finds these with the diff and is almost never wrong (99.00%). This holds even when large blocks are inserted above them (BaseTypes, GC2, ResourceInfo). Lowercasing and whitespace normalization also keep indentation and reformatting changes from breaking a match.
- **Small edits and renames.** If a line keeps most of its text (a renamed variable or method, a changed argument, added `/*nonNLS*/` comments), the SimHash candidates plus the RapidFuzz and TF-IDF context score in Step 4 pick the right line 90.66% of the time. JavaCodeScanner (renamed method), DirectoryDialog (variable rename) and JavaModelManager (modifiers changed) are all 100%.
- **Line splits.** Step 5 finds both RefreshLocal splits (`92 → {64, 65}` and `94 → {67, 68}`).

### Where the technique fails

1. **Line merges (13 of 47 errors).** In DoubleCache, a `System.arraycopy(` call written over six lines becomes one line, so ten old lines should all map to one new line. ASTResolving 115 and PluginSearchScope 73–74 show the same pattern. Step 5 only handles *splits* (one old line → many new lines), not the opposite. Step 4 is one-to-one, so once a new line is used, every other piece stays unmapped. This one pattern is why DoubleCache scores 16.67%. A "merge" step that mirrors Step 5 (join consecutive *old* lines and compare them with one new line) would fix most of these.
2. **Heavily rewritten code (missed mappings).** If a line is rewritten so much that its content similarity drops below the 0.45 threshold, it gets no match. Examples: the `if/else` → `switch` rewrite in ASTResolving (117, 124, 130), the reordered branches in BuildPathsPropertyPage (55, 56, 59), and ArrayReference 177 (`return this.expressionType = …` rewritten). For these lines the ground truth relies on a person's judgment about what the code *means*, which character-level similarity cannot see.
3. **Deleted lines that look like surviving lines (spurious, 10 errors).** Short or generic lines like `}`, `int offset = 0;`, `} catch (JavaModelException e) {` and `if (!cpentry.isMissing()) {` have many look-alikes in the new file. When the real line is deleted, Step 4 still finds a look-alike above the threshold and maps to it. Sometimes the look-alike is far away: DeltaProcessor 2023 `}` was mapped to line 118, almost 2,000 lines from where it was. Using the context score as a hard filter for short lines, or limiting how far a match can move, would reduce these.
4. **Repeated or near-duplicate code (wrong line).** FontData adds several almost identical `start= stop+1; stop= string.indexOf("|", start);` blocks, and TabFolder has many short `int …` declarations. The correct line is one of several equally good candidates, and the one-to-one greedy choice picks a neighbour that is off by a few lines. Step 2 can also go wrong here: CompilationUnitDocumentProvider 199 `try {` was paired with a different identical `try {` line by the diff.
5. **Ground-truth anomalies (2 errors).** Both v1 identity errors come from the oracle, not the tool. FontData v1 lists `104 → 103` and SaveManager v1 lists `217 → 217` and `217 → 218` for a file compared with itself. These are almost certainly typos. Excluding them gives 499 / 544 = **91.73%** overall and 100% on the identity check.

### Summary

The technique is very reliable for unchanged, moved and lightly edited lines. That is the large majority of the dataset, and those categories score 85–100%. Accuracy drops where the code's structure changes: lines are merged, branches are rewritten or reordered, or short generic lines are deleted. Adding merge detection and stricter matching for short or common lines are the two changes most likely to raise the 84.90% changed-version accuracy.
