"""
Evaluate the LHDiff line mapper (Steps 1-5) against XML ground-truth oracles.

Run from the repository root (both datasets, summary table):
    python scripts/evaluate_mapping.py

Single dataset:
    python scripts/evaluate_mapping.py --dataset datasets/provided/eclipseTest \
        --name "Provided dataset"
    python scripts/evaluate_mapping.py --dataset dataset --name "New dataset"

Detailed per-dataset breakdown:
    python scripts/evaluate_mapping.py --detailed

Dataset layout (eclipseTest / custom format):
    Name.xml          ground truth, one <VERSION NUMBER="k"> per version
    Name_1.*          original file (ORIG line numbers refer to this file)
    Name_k.*          version k (NEW line numbers refer to this file)

Version 1 maps Name_1 to itself (an identity sanity check); every other
version k maps Name_1 -> Name_k.

Scoring (one ground-truth mapping = one <LOCATION> element):
    expected = {NEW} plus any <ALT NEW=..> (ALT marks a line split), or {-1}
    predicted = the set of new lines our tool maps ORIG to, or {-1} if none
    correct  <=> predicted == expected
So a predicted -1 is correct only when the ground truth is -1, and a split is
correct only when every piece of it is found.

Accuracy (%) = correct / total ground-truth mappings * 100
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import (  # noqa: E402
    detect_unchanged,
    generate_candidates,
    resolve_conflicts,
    detect_line_splits,
)


# ---------------------------------------------------------------- mapper

def map_lines(old: list[str], new: list[str]) -> tuple[dict[int, list[int]], dict[int, str]]:
    """Run Steps 1-5 exactly as main.py does.

    Returns ({old line: [new lines]}, {old line: step that mapped it}).
    """
    res = detect_unchanged(old, new)
    step = {o: "step2_unchanged" for o in res.mapping}

    candidates = generate_candidates(old, new, res.left_list, res.right_list)
    step4 = resolve_conflicts(old, new, candidates=candidates)

    still_left = [o for o in res.left_list if o not in step4]
    used = set(step4.values())
    still_right = [n for n in res.right_list if n not in used]
    splits = detect_line_splits(old, new, still_left, still_right, step4_matches=step4)

    result: dict[int, list[int]] = {o: [n] for o, n in res.mapping.items()}
    for o, n in step4.items():
        result[o] = [n]
        step[o] = "step4_similarity"
    for o, group in splits.items():  # a split replaces the Step 4 match
        result[o] = sorted(group)
        step[o] = "step5_split"
    return result, step


# ---------------------------------------------------------------- oracle

@dataclass
class Expected:
    orig: int
    new: frozenset[int]  # {-1} for a deleted line


def read_oracle(xml_path: Path) -> dict[int, list[Expected]]:
    text = xml_path.read_text(encoding="utf-8", errors="replace")
    # Some files have stray text after </TEST>; keep just the element.
    m = re.search(r"<TEST\b.*?</TEST>", text, re.S)
    root = ET.fromstring(m.group(0) if m else text)
    versions: dict[int, list[Expected]] = {}
    for v in root.iter("VERSION"):
        locs = []
        for loc in v.iter("LOCATION"):
            targets = {int(loc.get("NEW"))}
            targets |= {int(a.get("NEW")) for a in loc.iter("ALT")}
            if len(targets) > 1:
                targets.discard(-1)
            locs.append(Expected(int(loc.get("ORIG")), frozenset(targets)))
        versions[int(v.get("NUMBER"))] = locs
    return versions


def read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def classify(expected: frozenset[int], predicted: frozenset[int]) -> str:
    if expected == predicted:
        return "correct"
    if predicted == {-1}:
        return "missed (predicted deleted)"
    if expected == {-1}:
        return "spurious (should be deleted)"
    if len(expected) > 1 or len(predicted) > 1:
        return "split mismatch"
    return "wrong line"


def fmt(targets: frozenset[int]) -> str:
    return "|".join(str(t) for t in sorted(targets))


# ---------------------------------------------------------------- evaluate

def find_version_file(dataset: Path, name: str, version: int) -> Path | None:
    """Locate Name_k.* source files (any language; ignore the XML oracle)."""
    matches = [
        p for p in dataset.glob(f"{name}_{version}.*")
        if p.suffix.lower() != ".xml"
    ]
    return matches[0] if matches else None


def evaluate(dataset: Path) -> list[dict]:
    rows = []
    for xml_path in sorted(dataset.glob("*.xml"), key=lambda p: p.stem.lower()):
        name = xml_path.stem
        orig_file = find_version_file(dataset, name, 1)
        if orig_file is None:
            print(f"skip {name}: no {name}_1.* source file", file=sys.stderr)
            continue
        old = read_lines(orig_file)
        for version, locs in sorted(read_oracle(xml_path).items()):
            new_file = find_version_file(dataset, name, version)
            if new_file is None:
                print(f"skip {name} v{version}: no {name}_{version}.*", file=sys.stderr)
                continue
            new = read_lines(new_file)
            mapping, step = map_lines(old, new)
            for loc in locs:
                predicted = frozenset(mapping.get(loc.orig, [-1]))
                outcome = classify(loc.new, predicted)
                rows.append({
                    "file": name,
                    "version": version,
                    "orig_line": loc.orig,
                    "expected_new": fmt(loc.new),
                    "predicted_new": fmt(predicted),
                    "correct": outcome == "correct",
                    "outcome": outcome,
                    "mapped_by": step.get(loc.orig, "unmapped"),
                    "orig_text": old[loc.orig - 1].strip() if 0 < loc.orig <= len(old) else "",
                })
    return rows


def tally(rows: list[dict]) -> tuple[int, int, int, float]:
    total = len(rows)
    correct = sum(r["correct"] for r in rows)
    acc = 100.0 * correct / total if total else 0.0
    return total, correct, total - correct, acc


def table_line(label: str, rows: list[dict], width: int = 34) -> str:
    t, c, i, a = tally(rows)
    return f"{label:<{width}}{t:>7}{c:>9}{i:>11}{a:>11.2f}%"


def summary_table(sections: list[tuple[str, list[dict]]]) -> str:
    """Assignment-style overview: Dataset | Total | Correct | Incorrect | Accuracy."""
    head = f"{'Dataset':<22}{'Total':>8}{'Correct':>10}{'Incorrect':>12}{'Accuracy':>12}"
    lines = [
        "Example evaluation results:",
        "",
        head,
        "-" * len(head),
    ]
    for label, rows in sections:
        t, c, i, a = tally(rows)
        lines.append(f"{label:<22}{t:>8}{c:>10}{i:>12}{a:>11.2f}%")
    return "\n".join(lines)


def report(rows: list[dict], name: str) -> str:
    head = f"{'Dataset':<34}{'Total':>7}{'Correct':>9}{'Incorrect':>11}{'Accuracy':>12}"
    changed = [r for r in rows if r["version"] != 1]
    identity = [r for r in rows if r["version"] == 1]
    total, correct, incorrect, acc = tally(rows)
    missing = sum(r["outcome"] == "missed (predicted deleted)" for r in rows)
    wrong = incorrect - missing
    out = [f"LHDiff evaluation: {name}", "=" * len(head), "",
           f"Total ground-truth line mappings evaluated: {total} "
           "(the answer-key entries in the XML files, each saying which new line "
           "an old line should map to, or -1 if it was deleted)",
           "",
           f"Correctly identified line mappings: {correct} "
           "(our tool gave exactly the answer in the answer key)",
           "",
           f"Incorrectly identified line mappings, including missing predictions: {incorrect}",
           f"  - Wrong predictions: {wrong} "
           "(our tool gave an answer, but it was not the answer in the answer key)",
           f"  - Missing predictions: {missing} "
           "(our tool gave no match (-1), but the line still exists in the new file)",
           "",
           f"Accuracy: {acc:.2f}%  (correct / total ground-truth mappings x 100)",
           "",
           head, "-" * len(head),
           table_line(f"{name} (all versions)", rows),
           table_line("  changed versions only (v>=2)", changed),
           table_line("  identity check only (v1)", identity),
           "",
           f"Files: {len({r['file'] for r in rows})}   "
           f"File-version pairs: {len({(r['file'], r['version']) for r in rows})}",
           ""]

    # By expected kind
    out.append("By ground-truth kind (changed versions only):")
    kinds = defaultdict(list)
    for r in changed:
        e = r["expected_new"]
        if e == "-1":
            kinds["deleted line (NEW=-1)"].append(r)
        elif "|" in e:
            kinds["line split (ALT)"].append(r)
        elif str(r["orig_line"]) == e:
            kinds["same line number"].append(r)
        else:
            kinds["moved / shifted line"].append(r)
    for k, rs in sorted(kinds.items()):
        out.append("  " + table_line(k, rs, 32))
    out.append("")

    # Errors by type
    out.append("Incorrect mappings by type (all versions):")
    for k, v in Counter(r["outcome"] for r in rows if not r["correct"]).most_common():
        out.append(f"  {k:<32}{v:>5}")
    out.append("")

    # By step that made the prediction
    out.append("Accuracy by the step that produced the prediction (all versions):")
    by_step = defaultdict(list)
    for r in rows:
        by_step[r["mapped_by"]].append(r)
    for k in ("step2_unchanged", "step4_similarity", "step5_split", "unmapped"):
        if by_step[k]:
            out.append("  " + table_line(k, by_step[k], 32))
    out.append("")

    # Per file-version
    out.append("Per file and version:")
    out.append(f"  {'File':<34}{'Ver':>4}{'Total':>7}{'Correct':>9}{'Incorrect':>11}{'Accuracy':>12}")
    groups = defaultdict(list)
    for r in rows:
        groups[(r["file"], r["version"])].append(r)
    for (f, v), rs in sorted(groups.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1])):
        t, c, i, a = tally(rs)
        out.append(f"  {f:<34}{v:>4}{t:>7}{c:>9}{i:>11}{a:>11.2f}%")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    provided = root / "datasets/provided/eclipseTest"
    new_dataset = root / "dataset"

    p = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    p.add_argument(
        "--dataset",
        type=Path,
        help="evaluate only this dataset directory (default: both provided + new)",
    )
    p.add_argument("--name", default=None, help="label used with --dataset")
    p.add_argument(
        "--detailed",
        action="store_true",
        help="also print the full per-dataset breakdown after the summary table",
    )
    args = p.parse_args(argv)

    # Single-dataset mode (legacy / focused runs)
    if args.dataset is not None:
        name = args.name or args.dataset.name
        rows = evaluate(args.dataset)
        if not rows:
            print("no ground-truth mappings found", file=sys.stderr)
            return 1
        print(summary_table([(name, rows)]))
        if args.detailed:
            print()
            print(report(rows, name))
        return 0

    # Default: both datasets + combined row
    provided_rows = evaluate(provided)
    new_rows = evaluate(new_dataset)
    if not provided_rows and not new_rows:
        print("no ground-truth mappings found", file=sys.stderr)
        return 1

    combined = provided_rows + new_rows
    print(summary_table([
        ("Provided dataset", provided_rows),
        ("New dataset", new_rows),
        ("Combined dataset", combined),
    ]))

    if args.detailed:
        if provided_rows:
            print()
            print(report(provided_rows, "Provided dataset"))
        if new_rows:
            print()
            print(report(new_rows, "New dataset"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
