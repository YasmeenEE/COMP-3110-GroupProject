"""
Run Steps 1–4 of LHDiff on two files.

How to run: python main.py OLD_FILE NEW_FILE [--show-normalized]

  Step 1–2: preprocess and find exact unchanged lines
  Step 3:   SimHash candidate list (top k=15 per old line)
  Step 4:   resolve conflicts with textual similarity on those candidates
"""

from __future__ import annotations


from src import (
    preprocess,
    detect_unchanged,
    generate_candidates,
    resolve_conflicts,
)


def _read(path: str) -> list[str]:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def _format_pairs(mapping: dict[int, int]) -> str:
    return "\n".join(f"{o}-{n}" for o, n in sorted(mapping.items()))


def _main(argv: list[str]) -> int:
    import argparse

    p = argparse.ArgumentParser(
        description="LHDiff Steps 1–4: unchanged lines, SimHash candidates, then conflict resolution.")
    p.add_argument("old_file")
    p.add_argument("new_file")
    p.add_argument("--show-normalized", action="store_true",
                   help="also print the normalised (Step 1) version of each file")
    args = p.parse_args(argv)

    old_raw = _read(args.old_file)
    new_raw = _read(args.new_file)

    if True:
        def _print_side_by_side(label: str, raw: list[str]) -> None:
            norm = preprocess(raw)
            # widen left column enough for the longest original line
            width = max((len(line) for line in raw), default=0)
            width = max(width, len("ORIGINAL"))
            print(f"# Step 1: {label}")
            print(f"  {'#':>3}  {'ORIGINAL':<{width}}  |  NORMALIZED")
            for i, (orig, n) in enumerate(zip(raw, norm), 1):
                print(f"  {i:>3}  {orig:<{width}}  |  {n}")
            print()

        _print_side_by_side("OLD file (original | normalised):", old_raw)
        _print_side_by_side("NEW file (original | normalised):", new_raw)

    res = detect_unchanged(old_raw, new_raw)

    print("# Step 2: unchanged lines (old-new):")
    print(res.format_mapping() or "  (none)")
    print("\n# Left list (old lines to resolve):")
    print("  " + (", ".join(map(str, res.left_list)) or "(empty)"))
    print("# Right list (new lines to resolve):")
    print("  " + (", ".join(map(str, res.right_list)) or "(empty)"))

    candidates = generate_candidates(
        old_raw, new_raw, res.left_list, res.right_list
    )
    print("\n# Step 3: SimHash candidate list (new_line(score), best first):")
    print(candidates.format() or "  (none)")

    similarity_matches = resolve_conflicts(
        old_raw,
        new_raw,
        candidates=candidates,
    )
    res.mapping.update(similarity_matches)

    still_left = [n for n in res.left_list if n not in similarity_matches]
    matched_right = set(similarity_matches.values())
    still_right = [n for n in res.right_list if n not in matched_right]

    print("\n# Step 4: similarity matches (old-new):")
    print(_format_pairs(similarity_matches) or "  (none)")
    # Display all old lines, using -1 for unmatched lines.
    print("\n# Final mapping (old-new):")
    print(f"{'Old file line':<20}{'New file line'}")

    for old_no in range(1, len(old_raw) + 1):
        new_no = res.mapping.get(old_no, -1)
        print(f"{old_no:<20}{new_no}")

    print("\n# Still unmatched (old / deleted):")
    print("  " + (", ".join(map(str, still_left)) or "(empty)"))
    print("# Still unmatched (new / added):")
    print("  " + (", ".join(map(str, still_right)) or "(empty)"))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
