LHDiff: Source Code Line Tracking
COMP 3110 Group Project

A line of code can move, change its wording, or span several new lines without losing its original purpose. Our project explores how to follow those changes using a Python implementation of LHDiff. Given two versions of a source file, the tool identifies corresponding lines and produces a mapping from the old version to the new one.

We also evaluate the mappings against annotated datasets and apply line tracking to Git history to investigate where code affected by bug fixes may have originated.
Project overview
Task	Purpose	Entry point
1	Track lines across file versions	main.py
2	Evaluate mappings against XML ground truth	scripts/evaluate_mapping.py
3	Trace candidate bug-introducing changes	bug_tracker.py


Getting started
Use Python 3.10 or newer. Git is required to clone the project and run the bug-history tools and their tests.
git clone https://github.com/YasmeenEE/COMP-3110-GroupProject.git
cd COMP-3110-GroupProject
python -m venv .venv
Activate the virtual environment on macOS/Linux:
source .venv/bin/activate
On Windows PowerShell:
.\.venv\Scripts\Activate.ps1
Install the dependencies (rapidfuzz and scikit-learn):
python -m pip install -r requirements.txt
Run the following commands from the repository root.
Task 1 — Line tracking
Our implementation works through five stages. The earlier stages narrow down possible matches so that the later stages can concentrate on more difficult changes.
Stage	What it does	Main implementation
1. Preprocessing	Lowercases text, trims leading/trailing whitespace and collapses repeated whitespace.	src/preprocessing.py
2. Unchanged lines	Uses difflib.SequenceMatcher to find exact normalized matches and identify unresolved lines.	src/detect_unchanged.py
3. Candidate generation	Ranks unresolved new lines using 32-bit SimHash fingerprints and Hamming similarity for content and surrounding context.	src/generate_candidates.py, src/simhash_util.py, src/context_extractor.py
4. Conflict resolution	Rescores candidates using normalized Levenshtein content similarity and TF-IDF cosine context similarity. Accepts the strongest non-conflicting matches above the threshold.	src/resolve_conflicts.py, src/context_similarity.py
5. Splits and merges	Compares compacted groups of lines to recover statements that have been split, joined or re-wrapped, including replacing some partial Step 4 matches.	src/detect_line_split.py


The final CLI mapping uses one-based line numbers. The RapidFuzz-based src/match_candidates.py and src/similarity.py remain available as an alternative helper path; the primary resolver uses Levenshtein directly.
Default settings
Setting	Value
SimHash fingerprint	32 bits
Maximum candidates per old line	15
Context window	Up to 4 lines above and 4 below
Content/context weights	0.6 / 0.4
Step 4 similarity threshold	0.45 (score must exceed it)
Step 5 group similarity threshold	0.8


For Steps 3 and 4, the combined score is 0.6 × content similarity + 0.4 × context similarity. Step 3 uses fingerprint similarity to shortlist candidates; Step 4 uses textual similarity to make the final one-to-one selection. Step 5 then handles more complex line groupings.
Run the mapper
python main.py examples/filereader_old.txt examples/filereader_new.txt
python main.py examples/linesplit_old.txt examples/linesplit_new.txt
To compare your own files:
python main.py path/to/old_file path/to/new_file
The program prints intermediate results, including normalized text, unchanged matches, unresolved lines, candidate scores, conflict resolution, splits and merges, followed by the final mapping table.
Reading the output
The left column refers to the old file and the right column refers to the new file. For example, the following is an illustrative mapping, not a recorded run:
Old file line       New file line
1                   1
2                   4, 5
3                   -1
4                   7
5                   7
Old line 1 remains at line 1. Old line 2 is split into new lines 4 and 5. Old line 3 has no match. Old lines 4 and 5 map to the same new line, illustrating a merge. A value of -1 indicates an unmatched old line; it is a predicted deletion, not proof that the statement was removed.
Use the mapper in Python
from pathlib import Path
from src.line_mapping import map_lines

old = Path('examples/filereader_old.txt').read_text(encoding='utf-8').splitlines()
new = Path('examples/filereader_new.txt').read_text(encoding='utf-8').splitlines()

mapping = map_lines(old, new)
for line in range(1, len(old) + 1):
    print(line, mapping.get(line, [-1]))
The reusable mapper returns a dictionary of old line numbers to lists of new line numbers. Unmatched entries are omitted. In the current branch implementation, the reusable mapper and XML evaluator include split detection but do not yet invoke the CLI's merge-detection stage; their results can therefore differ from the CLI. See [implementation notes](TASK1_IMPLEMENTATION_MAP.md) for more details.
Task 2 — Dataset and evaluation
We use two datasets to see how well the tool handles both the supplied Java examples and changes from other open-source projects.
Dataset	Location	Description
Provided	datasets/provided/eclipseTest/	Eclipse Java source versions and XML annotations supplied for the course.
Group-collected	dataset/	Five file pairs from four open-source projects, with 50 manually verified changed-version mappings.


Our collected examples cover Python (Requests), Java (Gson), JavaScript (Express) and C (cJSON). They include moved code, deleted lines, indentation changes, edits, splits and merges taken from real commits. The [dataset README](dataset/README.md) records the source commits, labelling process and upstream licence information.
Ground-truth format
Each test has a Name.xml annotation file, an original Name_1.ext source file and one or more later versions (Name_2.ext, etc.). Each LOCATION identifies an original line (ORIG) and its expected new line (NEW). A NEW value of -1 represents deletion, and ALT elements identify additional target lines for a split. For a merge, multiple original lines can have the same target.
Run the evaluation
# Both datasets, with a combined summary
python scripts/evaluate_mapping.py

# Detailed results, including changed-version and identity checks
python scripts/evaluate_mapping.py --detailed

# Evaluate a single dataset
python scripts/evaluate_mapping.py --dataset datasets/provided/eclipseTest --name "Provided dataset" --detailed
python scripts/evaluate_mapping.py --dataset dataset --name "New dataset" --detailed
A mapping counts as correct only if the predicted set of target lines exactly matches the XML annotation. The evaluator distinguishes missed mappings, spurious matches to deleted lines, wrong targets and split mismatches.
Accuracy (%) = correct mappings / evaluated ground-truth mappings × 100
Version 1 compares a file with itself. These identity checks are included in the default totals, so the detailed changed-version results should also be reported to show performance on actual edits. Missing source-version files are skipped with a warning.
Recorded evaluation results
The earlier provided-dataset experiment documented in [EVALUATION.md](docs/EVALUATION.md) reported:
Comparison	Correct	Total	Accuracy
All versions	499	546	91.39%
Changed versions only	253	298	84.90%
Identity checks	246	248	99.19%


These are previously recorded results, not a fresh evaluation of the final merged implementation. Run the commands above to obtain current results for both datasets, particularly after changes to the mapping pipeline.
Task 3 — Bug-history analysis
Rather than stopping at a comparison of two files, we use line mappings to follow code backwards through Git history. Our SZZ-style extension starts from likely bug-fixing commits and traces affected old source lines to candidate introducing changes.

The extension uses commit-message heuristics to select likely fixes, examines changed files and affected code lines, follows available line correspondences across earlier revisions and groups candidate commits by the number of supporting lines. It can follow file renames and certain non-substantive edits, such as moves and line splits. The report retains unresolved cases instead of presenting uncertain matches as confirmed origins.
Scan a local Git repository
python bug_tracker.py /path/to/repository --ref main --limit 200
Save the results as JSON:
python bug_tracker.py /path/to/repository --ref main --limit 200 --format json --output reports/history.json
Analyze a known fixing commit instead of relying on automatic classification (replace FIX_SHA with a real commit):
python bug_tracker.py /path/to/repository --fix FIX_SHA --format json --output reports/fix.json
Useful options:
Option	Purpose
--ref	Branch or revision to scan (default HEAD).
--fix	Analyze explicit fixing commits; may be repeated.
--limit	Maximum commits scanned (default 100).
--max-depth	Maximum backward-tracing depth (default 500).
--ignore-indentation	Treat indentation-only changes as non-substantive; use carefully for whitespace-sensitive languages.
--format	Select text or json output.
--output	Save the report to a file instead of printing it.


The JSON report includes commit information, changed files, added/deleted line counts, altered-line mappings, tracing evidence, candidate commits, unresolved cases and verification status. See the [bug-tracking guide](docs/BUG_TRACKING.md) for the full field reference and examples.
Optional regression verification
If a known passing revision and a reproducible regression test are available, the tool can look for the first failing revision in the selected history range. Use a trusted test command and one explicit fixing commit. The test runs in a disposable checkout; the original working tree is not used for test checkouts.
python bug_tracker.py /path/to/repository --fix FIX_SHA --verify-good GOOD_SHA --format json --output reports/verified.json --test-command python /absolute/path/check_bug.py
Place --test-command last. Verification is bounded by --verify-limit (default 200) and --test-timeout (default 60 seconds). It depends on a reliable regression test and verifies behaviour only within the selected history range.
Controlled benchmark
To compare our approach with basic Git blame, we generated 25 synthetic Git histories covering direct edits, moves, indentation changes, splits and renames across .py, .java, .c, .js and .rs files.
Method	Exact candidate-set matches	Accuracy
LHDiff-assisted tracking	25/25	100%
Basic Git blame	10/25	40%


The baseline uses git blame --line-porcelain without -w, -M or -C. Indentation changes in these controlled histories are deliberately non-semantic, and the extension is run with indentation ignoring enabled. The experiment tests whether the expected introducing commit is recovered; it does not establish real-world bug-detection accuracy.

Reproduce the benchmark:
python -m scripts.evaluate_bug_tracking
The recorded results are in [bug_tracking_evaluation.json](docs/bug_tracking_evaluation.json). An example report is available in [repository_scan_example.json](docs/repository_scan_example.json).
Testing
python -m unittest discover -s tests -v
python -m scripts.evaluate_bug_tracking
The unit tests cover bug-history behaviour and detailed reporting. The GitHub Actions workflow in .github/workflows/tests.yml runs the unit tests and synthetic benchmark on Python 3.10 and 3.12 for pushes and pull requests.
Repository structure
COMP-3110-GroupProject/
├── main.py                         Line-tracking CLI
├── bug_tracker.py                  Bug-history CLI
├── requirements.txt                Python dependencies
├── TASK1_IMPLEMENTATION_MAP.md     Implementation reference
├── src/                            Line-tracking modules
│   ├── line_mapping.py             Reusable mapping API
│   └── bug_tracking/               Classification, Git access, tracing, verification
├── examples/                       Small demonstration files
├── dataset/                        Group-collected dataset
├── datasets/provided/eclipseTest/  Provided Eclipse dataset
├── scripts/                        Mapping and bug-history evaluators
├── tests/                          Unit tests
├── docs/                           Evaluation notes, examples and guides
└── .github/workflows/tests.yml     Automated validation
Limitations
The mapper compares text and surrounding context rather than fully understanding program semantics. Repeated statements, short generic lines, substantial rewrites and changes in both content and context can lead to incorrect matches. Normalization can also hide meaningful case or whitespace changes. The separate CLI and reusable mapping paths may differ in their handling of merges.

Bug-history analysis depends on available Git history, the quality of line mappings and the accuracy of fix classification. Tracing can stop at merge commits, shallow history boundaries, ambiguous predecessors or configured depth limits. A candidate commit is evidence of a possible origin, not proof that it caused a bug. Changes that only add missing code may not provide an old line to trace.
