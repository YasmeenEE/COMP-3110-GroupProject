# Bug history and line tracking

This extension finds likely bug-fix commits from their subjects, then traces the
old code lines changed by each fix through Git history. It uses the group's
existing Steps 1–5 mapper through `src.line_mapping.map_lines`.

A line origin is a candidate introducing change. Optional regression testing
can verify the first failing revision after a known passing revision. That is a
commit-level result for one test and one history range; it does not establish
that every changed line or file caused the bug.

## Setup

Use Python 3.10+ and Git. From the cloned repository, install the existing
requirements. PowerShell does not need to activate the virtual environment:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Use a complete Git clone when possible. A ZIP download has no commit history.
The positional repository argument must point to a Git repository directory.
The analyzer reads committed snapshots, so unfinished working-tree changes are
not part of its results.

## Find likely fix commits

```powershell
.\.venv\Scripts\python.exe bug_tracker.py . --ref origin/main --limit 200
.\.venv\Scripts\python.exe bug_tracker.py . --ref origin/main --limit 200 --format json --output reports\main-bug-history.json
```

The existing classifier checks commit subjects for repair verbs such as `fix`,
`resolve`, and `correct`. A defect keyword such as `bug`, `crash`, or `error`
strengthens the classification. Issue references are recorded but do not prove
that a commit is a fix. Merge/revert subjects, documentation-only changes, and
cosmetic subjects without defect keywords are excluded.

These rules can miss fixes and select unrelated changes. Select a known fix
explicitly when its message is unclear:

```powershell
.\.venv\Scripts\python.exe bug_tracker.py . --fix FIX_SHA --format json --output reports\fix-FIX_SHA.json
```

`--fix` can be repeated. Explicit selection preserves the original classifier
result and records that classification was overridden. `--limit` bounds scanned
commits; `--max-depth` bounds each line's backward traversal. The defaults are
100 and 500 respectively. A scan follows commits reachable from its chosen ref;
run a separate scan for another branch when needed.

The original two-file comparison command still works:

```powershell
.\.venv\Scripts\python.exe main.py examples/filereader_old.txt examples/filereader_new.txt
```

## What gets traced

1. Compare the selected fix with its single parent. Read changed-file counts
   and added/deleted text-line counts from Git. Read altered line numbers from
   zero-context Git patches using the same diff algorithm.
2. Store a record for every altered line in readable text files, including
   documentation and comment changes. Binary files and unsupported encodings
   carry an unreadable reason instead of fabricated line records.
3. Select substantive old code lines as backward-tracing seeds. Blank lines,
   obvious whole-line comments, recognized Python docstrings, and excluded files
   do not become seeds. New fix lines link to mapped old-line evidence when
   available; a new line without a predecessor has no direct backward trace.
4. Reuse Steps 1–5 to map file versions. Follow a predecessor only when it is
   unique and its original text is preserved, or its split fragments reconstruct
   the old line. Raw, case-sensitive text keeps normalization from hiding fixes.
5. Report a mapped substantive edit, file addition, or root addition as a
   candidate origin. Missing or multiple predecessor mappings stay unresolved.
   Stop at merges, shallow boundaries, read failures, and depth limits.
6. Group candidates by supporting old-line count with deterministic SHA ties.
   Supporting-line counts measure evidence, not confidence probabilities.

The method belongs to the SZZ family of bug-introducing change heuristics. The
LHDiff mapper helps it follow moves, renames, and line splits. The candidate
stage does not execute the historical program.

Commit metadata, snapshots, changes, forward/reverse mappings, and completed
line traces use bounded caches. Unchanged file contents, including pure renames,
use an identity mapping without running similarity scoring. The analyzer avoids
mapping excluded files and files with no altered text lines.

## Read the report

JSON schema version 2 stores the configuration, shallow-history flag, examined
and skipped commit counts, and selected fix reports.

| Field in a fix report | Meaning |
| --- | --- |
| `fix_commit`, `parent_commit` | Exact versions compared |
| `classification` | Keyword reasons, strength, and issue references |
| `summary` | Changed-file, text-line, tracing, and unreadable-file counts |
| `files` | Every file changed by the fix, including excluded files |
| `files[].old_path`, `new_path` | Paths before and after the fix |
| `files[].lines_added`, `lines_deleted` | Git text counts; `null` for binary files |
| `files[].altered_lines` | Raw altered text, side, line number, mapping, and status |
| `altered_lines[].evidence_ids` | References to detailed old-line traces |
| `evidence[].origin` | Candidate origin or unresolved history boundary |
| `origin.trace` | Traversed mappings, both revisions, paths, line numbers, and text |
| `origin.unchanged_commits_skipped` | Traversed commits that did not change the file |
| `verification` | Optional regression-test results; `not_run` by default |

All line numbers are one-based. In an `old` row, `mapped_lines` refers to the fix
version; in a `new` row it refers to the parent version. A replacement normally
has an old-side deletion row and a new-side addition row. They are the two sides
of the edit, not two independently established bugs.

Summary line totals include all changed text files, even if tracing excludes
that file type. Binary files count toward `files_changed` and `binary_files`,
but do not contribute numeric line totals. Read failures are reported separately.
Use JSON for full text and trace details; terminal output provides a compact view.

Use a distinct output filename for each report you want to retain. Reusing an
output path replaces the previous report. The output directory is created if
necessary; no database is required.

## Verify when the bug first appears

Supply a bug-specific regression test and a known passing revision. Keep the
test outside the historical checkout so it remains available at older commits.
The command runs with the disposable historical repository as its current
working directory. Load the code under test from that directory rather than
from your current source tree. `BUG_HISTORY_REVISION` contains the tested SHA.

The test must use these exit codes:

| Exit code | Meaning |
| --- | --- |
| `0` | Expected behavior passes |
| `1` | This particular bug is reproduced |
| `125` | This revision cannot be tested, such as missing dependencies |
| Other | Test or infrastructure error |

Use an absolute interpreter path and absolute test-script path because the
working directory changes during verification. For PowerShell:

```powershell
$python = (Resolve-Path ".\.venv\Scripts\python.exe").Path
$fixSha = "REPLACE_WITH_FIX_SHA"
$goodSha = "REPLACE_WITH_KNOWN_PASSING_SHA"
& $python bug_tracker.py . --fix $fixSha --verify-good $goodSha --format json --output reports\verified-bug.json --test-command $python "C:\BugHistoryTests\check_bug.py"
```

Put `--test-command` last: all remaining arguments belong to that command.
Verification requires exactly one explicit fix. Use `--verify-limit` and
`--test-timeout` before `--test-command` to change the defaults of 200 commits
and 60 seconds per test execution.

The verifier creates a disposable shared clone, then resets and cleans only
that clone between tests. The original checkout and unfinished edits remain
untouched. It checks that the known-good revision and fix pass, and that the fix
parent fails. It then tests revisions chronologically, stopping at the first
failure. Results are cached so a revision is not tested twice.

Chronological scanning can detect an earlier failure even when the behavior
later passed and then failed again. It takes up to one test execution per
revision in the selected range, plus the endpoint checks. A short, relevant
range and a focused regression test keep verification practical.

A successful result has `status: verified_first_failure`, a
`first_failing_commit`, its `passing_parent`, and commit metadata. Untestable
revisions before an observed failure prevent an exact first-failure claim.
The report retains the tested outcomes and the tail of each test's output.

This version requires a single-parent chain from the supplied good revision
through the fix parent. Merge boundaries and incomplete ranges remain
unresolved. "First" applies only after the supplied good revision; earlier
history is outside the claim. Test outcomes depend on the provided regression
check and environment. They do not automatically prove line-level causality.

## Indentation policy

The default preserves outer whitespace for one-to-one mappings because
indentation can change program behavior. Enable `--ignore-indentation` only
when those edits are known to be cosmetic. Case and internal whitespace remain
significant. Split comparisons join trimmed fragments with spaces, which is
still a textual approximation of equivalence.

## Validate it

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m scripts.evaluate_bug_tracking
```

The tests construct real temporary Git histories with known origins. They cover
classification, multiple origins, movement, splits, renames, case and indentation,
addition-only fixes, deletion, missing/ambiguous mappings, raw statistics,
Unicode separators, binary/encoding errors, history boundaries, saved JSON,
regression verification, and preservation of the original working tree.

The separate evaluation combines five source extensions with five patterns:
direct edit, move, indentation, split, and rename. It currently returns 25/25
exact candidate-set matches, compared with 10/25 for basic `git blame` without
`-w`, `-M`, or `-C`. This is a controlled synthetic regression dataset. It is
not a real-world accuracy estimate or the course's separate 25-file line-mapping
benchmark. The existing evaluation script can regenerate the detailed results.

A real repository example is the import-fix commit `0f1829b`:

```powershell
.\.venv\Scripts\python.exe bug_tracker.py . --fix 0f1829b --format json --output reports\import-fix.json
```

The reference run reports six changed files, 14 added text lines, nine deleted
text lines, and three traced code lines pointing to `f8562d4` as a candidate
origin. Regression verification is not enabled by this command.

## Remaining limits

Keyword selection and line similarity are heuristics. A fix can include
unrelated edits. Addition-only defects, missing code, cross-file moves, line
merges, and semantic refactoring may not have a reliable backward line trace.
Git rename detection can treat a large simultaneous rewrite as deletion and
addition. Generic comment filtering is limited and may retain noise.

Caches bound retained entries, not individual file size. Large files and long
ranges can still be expensive. Candidate rankings and author fields describe
Git evidence; they do not establish developer responsibility.
