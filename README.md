# LHDiff: Source Code Line Tracking

**COMP 3110 Group Project**

A line of code can move, change its wording, or span several new lines without losing its original purpose. Our project explores how to follow those changes using a Python implementation of LHDiff. Given two versions of a source file, the tool identifies corresponding lines and produces a mapping from the old version to the new one.

We also evaluate the mappings against annotated datasets and apply line tracking to Git history to investigate where code affected by bug fixes may have originated.

---

## Table of Contents

- [Project Overview](#project-overview)
- [Getting Started](#getting-started)
- [Task 1 — Line Tracking](#task-1--line-tracking)
- [Task 2 — Dataset and Evaluation](#task-2--dataset-and-evaluation)
- [Task 3 — Bug-History Analysis](#task-3--bug-history-analysis)
- [Testing](#testing)
- [Repository Structure](#repository-structure)
- [Limitations](#limitations)
- [References and Credits](#references-and-credits)

---

## Project Overview

| Task | Purpose | Entry Point |
| --- | --- | --- |
| **1** | Track corresponding lines across file versions | `main.py` |
| **2** | Evaluate predicted mappings against XML ground truth | `scripts/evaluate_mapping.py` |
| **3** | Trace candidate bug-introducing changes through Git history | `bug_tracker.py` |

---

## Getting Started

### Requirements

- Python 3.10 or newer
- Git
- RapidFuzz
- scikit-learn

### Installation

Clone the repository:

```bash
git clone https://github.com/YasmeenEE/COMP-3110-GroupProject.git
cd COMP-3110-GroupProject
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate the environment on macOS or Linux:

```bash
source .venv/bin/activate
```

On Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install the required dependencies:

```bash
python -m pip install -r requirements.txt
```

All commands in this README should be run from the project root unless stated otherwise.

---

## Task 1 — Line Tracking

Our implementation follows five stages of LHDiff. The earlier stages establish straightforward matches and narrow down potential candidates, allowing the later stages to focus on more difficult changes.

### Implementation Pipeline

```text
Old File                 New File
    │                        │
    └───────────┬────────────┘
                │
                ▼
      Step 1: Preprocessing
                │
                ▼
      Step 2: Detect Unchanged Lines
                │
                ▼
      Step 3: Generate SimHash Candidates
                │
                ▼
      Step 4: Resolve Conflicts
                │
                ▼
      Step 5: Detect Splits and Merges
                │
                ▼
          Final Line Mapping
```

### Step 1: Preprocessing

Before comparing two files, we normalize their contents to reduce differences caused by formatting.

The preprocessing stage:

- Converts characters to lowercase.
- Collapses repeated whitespace into a single space.
- Removes leading and trailing whitespace.
- Preserves the original line numbering.

For example:

**Original:**

```java
FileReader fr = new FileReader(path);
```

**Normalized:**

```java
filereader fr = new filereader(path);
```

Implementation: [`src/preprocessing.py`](src/preprocessing.py)

### Step 2: Detect Unchanged Lines

We use Python's `difflib.SequenceMatcher` to identify exact matches between normalized lines.

This produces three collections:

- **Mapping:** Lines that have already been matched.
- **Left list:** Old lines that still require a match.
- **Right list:** New lines that remain available for matching.

Finding unchanged lines first reduces the number of comparisons required in the subsequent stages.

Implementation: [`src/detect_unchanged.py`](src/detect_unchanged.py)

### Step 3: Generate Candidates Using SimHash

An edited line may no longer have an exact match. Instead of comparing every unresolved line using a more expensive textual similarity calculation, we first create a shortlist of potential matches using SimHash.

For each unresolved old line:

1. Generate a 32-bit SimHash fingerprint of its content.
2. Generate separate fingerprints for the surrounding upper and lower context.
3. Compare fingerprints using Hamming distance.
4. Combine content and context similarity scores.
5. Retain up to 15 of the strongest candidates.

The surrounding context includes up to four lines above and four lines below the target line.

Content similarity is calculated as:

```text
Content Similarity = 1 - (Hamming Distance / 32)
```

The combined score is:

```text
Score = 0.6 × Content Similarity
      + 0.4 × Context Similarity
```

Empty or punctuation-only context regions are excluded from the context comparison to avoid artificially increasing similarity scores.

Implementation:

- [`src/simhash_util.py`](src/simhash_util.py)
- [`src/context_extractor.py`](src/context_extractor.py)
- [`src/generate_candidates.py`](src/generate_candidates.py)

### Step 4: Resolve Conflicts

SimHash helps identify promising candidates, but it does not determine the final mapping on its own.

We reassess the shortlisted candidates using:

- **Levenshtein similarity:** Measures differences between the contents of two lines.
- **TF-IDF cosine similarity:** Compares their surrounding context.

The final similarity score uses the same 60/40 weighting:

```text
Final Similarity = 0.6 × Content Similarity
                 + 0.4 × Context Similarity
```

Candidates must exceed the default threshold of `0.45`.

The strongest candidates are considered first. When two candidates have the same score, smaller line movements are preferred. Each old and new line can participate in only one match during this stage.

The primary implementation uses Levenshtein distance directly. A separate RapidFuzz-based matching implementation is also retained in the repository.

Implementation:

- [`src/resolve_conflicts.py`](src/resolve_conflicts.py)
- [`src/context_similarity.py`](src/context_similarity.py)
- [`src/match_candidates.py`](src/match_candidates.py)
- [`src/similarity.py`](src/similarity.py)

### Step 5: Detect Line Splits and Merges

Not every source code change fits a one-to-one mapping. A developer might divide a long statement into several lines or combine several lines into a single statement.

Our final stage accounts for these changes by comparing groups of lines using normalized Levenshtein similarity.

**Line split example:**

Before:

```java
result = calculate(first, second, third);
```

After:

```java
result = calculate(
    first,
    second,
    third);
```

One old line now corresponds to several new lines.

**Line merge example:**

Before:

```java
result = calculate(
    first,
    second);
```

After:

```java
result = calculate(first, second);
```

Several old lines now correspond to a single new line.

This stage can also reconsider partial matches from Step 4 when a group of lines provides a stronger correspondence.

Implementation: [`src/detect_line_split.py`](src/detect_line_split.py)

### Default Configuration

| Parameter | Default Value |
| --- | --- |
| SimHash fingerprint size | 32 bits |
| Maximum candidates per old line | 15 |
| Upper context window | 4 lines |
| Lower context window | 4 lines |
| Content similarity weight | 0.60 |
| Context similarity weight | 0.40 |
| Conflict resolution threshold | 0.45 |
| Split/merge similarity threshold | 0.80 |

### Running the Line-Tracking Tool

Compare the included FileReader examples:

```bash
python main.py examples/filereader_old.txt examples/filereader_new.txt
```

Test line splitting:

```bash
python main.py examples/linesplit_old.txt examples/linesplit_new.txt
```

Compare your own files:

```bash
python main.py path/to/old_file path/to/new_file
```

The program displays the intermediate results of each stage before producing the final line mapping.

### Understanding the Output

All line numbers are one-based. The left column represents the original file, while the right column represents the corresponding lines in the new file.

The following is an illustrative example:

```text
Old file line       New file line
1                   1
2                   4, 5
3                   -1
4                   7
5                   7
```

| Mapping | Meaning |
| --- | --- |
| `1 → 1` | Old line 1 corresponds to new line 1. |
| `2 → 4, 5` | Old line 2 has been split across new lines 4 and 5. |
| `3 → -1` | No corresponding new line was identified. |
| `4 → 7` and `5 → 7` | Old lines 4 and 5 have been merged into new line 7. |

An unmatched line is represented by `-1`. This indicates that the tool could not establish a correspondence, rather than proving that the line was deleted.

### Using the Mapper in Python

The reusable mapping function can also be imported into another Python script.

```python
from pathlib import Path
from src.line_mapping import map_lines

old = Path("examples/filereader_old.txt").read_text(
    encoding="utf-8"
).splitlines()

new = Path("examples/filereader_new.txt").read_text(
    encoding="utf-8"
).splitlines()

mapping = map_lines(old, new)

for line in range(1, len(old) + 1):
    print(line, mapping.get(line, [-1]))
```

The function returns a dictionary containing old line numbers and their corresponding new line numbers. Unmatched lines are omitted from the dictionary.

> **Implementation note:** The command-line mapper currently includes both split and merge detection. The reusable mapper and XML evaluator include split detection but do not yet invoke the same merge-detection stage. Their results may therefore differ from the CLI.

Additional implementation details are available in [TASK1_IMPLEMENTATION_MAP.md](TASK1_IMPLEMENTATION_MAP.md).

---

## Task 2 — Dataset and Evaluation

A line-tracking algorithm is only useful if its predictions can be evaluated against known correspondences. We use two datasets to examine how well our implementation handles different kinds of source code changes.

### Datasets

| Dataset | Description | Location |
| --- | --- | --- |
| Provided dataset | Eclipse Java source files and XML annotations supplied for the course | `datasets/provided/eclipseTest/` |
| Group-collected dataset | Real source code changes collected from four open-source projects | `dataset/` |

### Group-Collected Dataset

We collected five file pairs from four open-source projects, covering four programming languages. Each pair contains two source file versions and an XML file describing the expected line mappings.

Rather than creating artificial edits, we selected existing commits containing meaningful changes that developers had made to real projects.

| File Pair | Project | Language | Mappings |
| --- | --- | --- | ---: |
| RequestsApi | Requests | Python | 10 |
| RequestsModels | Requests | Python | 10 |
| ProtoTypeAdapter | Gson | Java | 10 |
| ExpressRouter | Express | JavaScript | 10 |
| CJSONUtils | cJSON | C | 10 |
| **Total** | **4 projects** | **4 languages** | **50** |

The dataset covers the following types of changes:

| Change Type | Number of Mappings |
| --- | ---: |
| Unchanged | 7 |
| Split | 8 |
| Merged | 8 |
| Deleted | 7 |
| Moved | 7 |
| Re-indented | 7 |
| Modified | 6 |
| **Total** | **50** |

The mappings were established manually by comparing both versions and considering the role of each selected statement within the surrounding code.

The original commits, selection process, annotation conventions and upstream licence information are documented in the [dataset README](dataset/README.md).

### Ground-Truth Format

Both datasets use XML annotations.

Each test generally contains:

```text
Name_1.ext    Original source file
Name_2.ext    Modified source file
Name.xml      Expected line mappings
```

The XML format identifies:

- `ORIG`: The original line number.
- `NEW`: The corresponding new line number.
- `ALT`: Additional target lines when a statement has been split.
- `-1`: A deleted line.

For example, an illustrative ground-truth entry is:

```xml
<LOCATION ORIG="10" NEW="15"/>
```

This indicates that old line 10 corresponds to new line 15.

A split can be represented as:

```xml
<LOCATION ORIG="10" NEW="15">
    <ALT NEW="16"/>
</LOCATION>
```

A deleted line is represented as:

```xml
<LOCATION ORIG="10" NEW="-1"/>
```

For a merge, multiple original lines can reference the same new line.

### Evaluation Method

Each predicted mapping is compared with its corresponding XML annotation. A prediction is considered correct only when the complete set of predicted target lines matches the expected set.

The evaluator distinguishes between:

| Outcome | Description |
| --- | --- |
| Correct | The predicted mapping matches the ground truth exactly. |
| Missed | The tool returns no match for a line that still exists. |
| Spurious | The tool assigns a match to a line that should be deleted. |
| Wrong line | The tool identifies an incorrect target line. |
| Split mismatch | The predicted group of lines differs from the expected group. |

Accuracy is calculated as:

```text
Accuracy (%) = (Correct Mappings / Total Evaluated Mappings) × 100
```

Incorrect mappings include both wrong predictions and missing predictions.

Version 1 annotations compare a file against itself and serve as identity checks. These are included in the default evaluation totals. Changed-version results are also reported separately to provide a more meaningful assessment of performance on actual source code changes.

### Running the Evaluation

Evaluate both datasets:

```bash
python scripts/evaluate_mapping.py
```

Display a more detailed breakdown:

```bash
python scripts/evaluate_mapping.py --detailed
```

Evaluate only the provided dataset:

```bash
python scripts/evaluate_mapping.py --dataset datasets/provided/eclipseTest --name "Provided dataset" --detailed
```

Evaluate only our collected dataset:

```bash
python scripts/evaluate_mapping.py --dataset dataset --name "New dataset" --detailed
```

The detailed evaluation reports:

- Total ground-truth mappings.
- Correctly identified mappings.
- Incorrectly identified mappings.
- Wrong and missing predictions.
- Overall accuracy.
- Changed-version accuracy.
- Identity-check accuracy.
- Error categories.
- Performance by file and version.

### Recorded Evaluation Results

An earlier evaluation of the provided dataset produced the following results:

| Dataset | Total | Correct | Incorrect | Accuracy |
| --- | ---: | ---: | ---: | ---: |
| All provided versions | 546 | 499 | 47 | 91.39% |
| Changed versions only | 298 | 253 | 45 | 84.90% |
| Identity checks | 248 | 246 | 2 | 99.19% |

These results were recorded before the final integration of the mapping stages. They should not be interpreted as the final merged implementation's performance.

The evaluation commands above can be used to obtain current results for both datasets.

Further discussion and error analysis can be found in [docs/EVALUATION.md](docs/EVALUATION.md).

---

## Task 3 — Bug-History Analysis

Comparing two versions of a file is useful, but it only reveals part of the story. When a developer fixes a bug, an equally interesting question is where the affected code originally came from.

We extended our line-tracking implementation to investigate this question using Git history and an SZZ-style approach.

Instead of relying entirely on the most recent commit associated with a line, the extension uses LHDiff mappings to follow code backwards through earlier revisions, including certain changes in its location and formatting.

### How It Works

```text
Git Repository
      │
      ▼
Identify Likely Bug-Fixing Commits
      │
      ▼
Examine Changed Files and Affected Lines
      │
      ▼
Map Lines Across Earlier Versions
      │
      ▼
Trace Candidate Introducing Changes
      │
      ▼
Generate Evidence and History Report
      │
      ▼
Optional Regression Verification
```

The extension:

1. Examines commit messages to identify likely bug fixes.
2. Retrieves changed files and their previous versions.
3. Identifies affected source code lines.
4. Uses LHDiff to establish correspondences across revisions.
5. Traces those lines backwards through available Git history.
6. Groups candidate commits by supporting evidence.
7. Reports unresolved cases when a reliable origin cannot be established.

Where sufficient evidence is available, the extension can follow code through moves, file renames and line splits.

The reported origins are candidates rather than guaranteed causes of a bug.

### Implementation

| Component | Responsibility |
| --- | --- |
| `bug_tracker.py` | Command-line interface and report generation |
| `src/bug_tracking/classifier.py` | Identification of likely fixing commits |
| `src/bug_tracking/git_repository.py` | Git history and file-version retrieval |
| `src/bug_tracking/tracker.py` | Backward line tracing and candidate identification |
| `src/bug_tracking/verification.py` | Optional regression verification |
| `src/line_mapping.py` | Reusable LHDiff mapping pipeline |

### Scanning a Repository

Scan the history of a local Git repository:

```bash
python bug_tracker.py /path/to/repository --ref main
```

Limit the number of commits examined:

```bash
python bug_tracker.py /path/to/repository --ref main --limit 200
```

Save the report as JSON:

```bash
python bug_tracker.py /path/to/repository --ref main --limit 200 --format json --output reports/history.json
```

### Analyzing a Specific Fix

If a fixing commit is already known, it can be supplied directly rather than relying on automatic classification.

```bash
python bug_tracker.py /path/to/repository --fix FIX_SHA --format json --output reports/fix.json
```

Replace `FIX_SHA` with the appropriate Git commit hash.

### Command-Line Options

| Option | Description |
| --- | --- |
| `--ref` | Branch or revision to scan. Defaults to `HEAD`. |
| `--fix` | Analyze an explicit fixing commit. Can be repeated. |
| `--limit` | Maximum number of commits to scan. Defaults to 100. |
| `--max-depth` | Maximum backward-tracing depth. Defaults to 500. |
| `--ignore-indentation` | Treat indentation-only edits as non-substantive changes. |
| `--format` | Select text or JSON output. |
| `--output` | Save the generated report to a file. |
| `--verify-good` | Specify a known passing revision for regression verification. |
| `--verify-limit` | Maximum verification range. Defaults to 200 commits. |
| `--test-timeout` | Test timeout in seconds. Defaults to 60. |
| `--test-command` | Regression test command. Must appear last. |

Indentation ignoring should be used carefully, particularly for languages such as Python, where indentation can affect program behaviour.

### Report Contents

The generated report includes:

- Repository information.
- Fixing commit details.
- Commit classification information.
- Changed files.
- Added and deleted line counts.
- Altered source code lines.
- Corresponding line mappings.
- Backward-tracing evidence.
- Candidate introducing commits.
- Supporting line counts.
- Unresolved cases.
- Regression verification status.

An example JSON report is available in [docs/repository_scan_example.json](docs/repository_scan_example.json).

### Optional Regression Verification

Line-history analysis can identify a possible introducing commit, but textual correspondence alone cannot establish whether that commit actually caused a particular failure.

When a known passing revision and a reproducible regression test are available, the optional verification feature examines the selected history range to identify the first failing revision.

```bash
python bug_tracker.py /path/to/repository --fix FIX_SHA --verify-good GOOD_SHA --format json --output reports/verified.json --test-command python /absolute/path/check_bug.py
```

Replace:

- `FIX_SHA` with the known fixing commit.
- `GOOD_SHA` with a known passing revision.
- `/absolute/path/check_bug.py` with the regression test.

The test runs in a disposable checkout so that the original repository's working tree is not modified by test checkouts.

Verification requires exactly one explicit fixing commit and a trusted, reproducible test command. The `--test-command` option must appear last.

The result applies only to the supplied regression test and the selected history range.

### Controlled Bug-History Benchmark

To examine whether LHDiff improves backward line tracing, we compared our extension with basic Git blame using 25 controlled synthetic Git histories.

The histories cover five types of changes:

- Direct edits
- Moved lines
- Indentation changes
- Line splits
- File renames

These scenarios were repeated across five source file extensions: `.py`, `.java`, `.c`, `.js` and `.rs`.

Because the introducing commit is known in each controlled history, we can check whether the tool returns the expected candidate set.

### Benchmark Results

| Method | Correct | Incorrect | Total | Accuracy |
| --- | ---: | ---: | ---: | ---: |
| **LHDiff-assisted tracking** | **25** | **0** | **25** | **100%** |
| Basic Git blame | 10 | 15 | 25 | 40% |

Our extension recovered the expected candidate set in all 25 controlled histories, compared with 10 using basic Git blame.

The baseline uses `git blame --line-porcelain` without the `-w`, `-M` or `-C` options. The generated indentation changes are deliberately non-semantic, and indentation ignoring is enabled for the extension during this experiment.

These results demonstrate the potential benefit of incorporating line tracking into Git history analysis. However, the benchmark is synthetic and does not establish 100% accuracy on real-world bug histories.

### Reproducing the Benchmark

```bash
python -m scripts.evaluate_bug_tracking
```

To save the evaluation results:

```bash
python scripts/evaluate_bug_tracking.py --output docs/bug_tracking_evaluation.json
```

The recorded benchmark results are available in [docs/bug_tracking_evaluation.json](docs/bug_tracking_evaluation.json).

For additional examples, report definitions and implementation details, see [docs/BUG_TRACKING.md](docs/BUG_TRACKING.md).

---

## Testing

The repository includes automated tests for the bug-history extension, covering history tracing, classification, evidence reporting and regression verification.

Run the unit tests:

```bash
python -m unittest discover -s tests -v
```

Run the controlled bug-history benchmark:

```bash
python -m scripts.evaluate_bug_tracking
```

### Continuous Integration

The GitHub Actions workflow automatically runs the unit tests and controlled benchmark on pushes and pull requests.

The workflow uses Python 3.10 and Python 3.12.

Configuration: [`.github/workflows/tests.yml`](.github/workflows/tests.yml)

---

## Repository Structure

```text
COMP-3110-GroupProject/
│
├── main.py
├── bug_tracker.py
├── requirements.txt
├── README.md
├── TASK1_IMPLEMENTATION_MAP.md
│
├── src/
│   ├── __init__.py
│   ├── preprocessing.py
│   ├── detect_unchanged.py
│   ├── simhash_util.py
│   ├── context_extractor.py
│   ├── generate_candidates.py
│   ├── similarity.py
│   ├── context_similarity.py
│   ├── match_candidates.py
│   ├── resolve_conflicts.py
│   ├── detect_line_split.py
│   ├── line_mapping.py
│   │
│   └── bug_tracking/
│       ├── __init__.py
│       ├── classifier.py
│       ├── git_repository.py
│       ├── tracker.py
│       └── verification.py
│
├── examples/
│   ├── filereader_old.txt
│   ├── filereader_new.txt
│   ├── linesplit_old.txt
│   └── linesplit_new.txt
│
├── dataset/
│   ├── README.md
│   ├── RequestsApi_1.py
│   ├── RequestsApi_2.py
│   ├── RequestsApi.xml
│   └── ...
│
├── datasets/
│   └── provided/
│       └── eclipseTest/
│
├── scripts/
│   ├── __init__.py
│   ├── evaluate_mapping.py
│   └── evaluate_bug_tracking.py
│
├── tests/
│   ├── test_bug_tracking.py
│   └── test_bug_history_details.py
│
├── docs/
│   ├── BUG_TRACKING.md
│   ├── EVALUATION.md
│   ├── REPOSITORY_REVIEW.md
│   ├── bug_tracking_evaluation.json
│   └── repository_scan_example.json
│
└── .github/
    └── workflows/
        └── tests.yml
```

### Documentation

| Document | Description |
| --- | --- |
| [TASK1_IMPLEMENTATION_MAP.md](TASK1_IMPLEMENTATION_MAP.md) | Detailed mapping between implementation stages and source files |
| [dataset/README.md](dataset/README.md) | Dataset sources, selection process and manual annotations |
| [docs/EVALUATION.md](docs/EVALUATION.md) | Recorded line-mapping results and error analysis |
| [docs/BUG_TRACKING.md](docs/BUG_TRACKING.md) | Bug-history implementation, usage and report interpretation |
| [docs/REPOSITORY_REVIEW.md](docs/REPOSITORY_REVIEW.md) | Repository review and implementation considerations |
| [docs/bug_tracking_evaluation.json](docs/bug_tracking_evaluation.json) | Recorded controlled benchmark results |
| [docs/repository_scan_example.json](docs/repository_scan_example.json) | Example bug-history report |

---

## Limitations

Although the implementation can recover many line correspondences that exact matching would miss, there are situations where its predictions remain uncertain.

### Line-Tracking Limitations

- **Repeated code:** Nearly identical statements may appear in several locations, making it difficult to identify the intended correspondence.
- **Substantial rewrites:** A statement may preserve its purpose while changing too much text to produce a strong similarity score.
- **Short or generic lines:** Braces, declarations and other common statements can produce ambiguous matches.
- **Normalization:** Lowercasing and whitespace normalization may hide meaningful changes in case-sensitive or whitespace-sensitive languages.
- **Mapping consistency:** The CLI, reusable mapper and evaluation script may currently differ in their handling of line merges.

The implementation primarily compares textual content and context. It does not perform a complete semantic analysis of the source code.

### Evaluation Limitations

- Accuracy depends on the correctness of the XML annotations.
- The group-collected dataset represents a limited selection of open-source changes.
- Identity comparisons can increase overall accuracy without reflecting performance on actual modifications.
- Previously recorded results may differ from those obtained after implementation changes.

### Bug-History Limitations

- Commit-message classification cannot identify every bug fix reliably.
- Shallow repositories may not contain enough history to establish an origin.
- Tracing may stop at merge commits, ambiguous predecessors or configured history limits.
- Bugs caused entirely by missing code may not provide an earlier affected line to trace.
- Candidate commits indicate possible origins, not definitive proof of causation.
- Regression verification depends on a reliable test and an appropriate history range.
- The controlled benchmark does not represent the full complexity of real-world software defects.

---

## References and Credits

This project draws on existing research and open-source tools in source code tracking and software evolution.

- **LHDiff:** *LHDiff: A Language-Independent Hybrid Approach for Tracking Source Code Lines.*
- **SZZ:** The approach that motivates tracing affected lines from fixing commits to potential bug-introducing changes.
- [Python difflib](https://docs.python.org/3/library/difflib.html)
- [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz)
- [scikit-learn](https://scikit-learn.org/)
- [Git](https://git-scm.com/)

The group-collected dataset uses source code from:

- [Requests](https://github.com/psf/requests)
- [Gson](https://github.com/google/gson)
- [Express](https://github.com/expressjs/express)
- [cJSON](https://github.com/DaveGamble/cJSON)

Individual source commits and upstream licence information are documented in [dataset/README.md](dataset/README.md).

We also acknowledge the Eclipse evaluation dataset provided for the course.

---

**Developed as a group project for COMP 3110.**
