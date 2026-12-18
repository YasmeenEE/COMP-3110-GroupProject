"""
Step 5: Detect line splits and merges (slides 41-42).

A split is one old line broken over several new lines, e.g.
L40 -> {R20, R21, R22}. A merge is the reverse: several old lines
joined into one new line. Only lines left unmatched by Steps 2-4 are used.
"""

from __future__ import annotations

import re
from collections import Counter

from .resolve_conflicts import calculate_text_similarity

SPLIT_THRESHOLD = 0.8   # joined group vs. the old line
PIECE_THRESHOLD = 0.65  # one piece vs. its part of the old line
MAX_GROUP = 40          # most lines in one split
MAX_SKIPS = 2           # most unrelated lines allowed between pieces
ANCHOR_MIN_REST = 8     # shortest leftover worth matching to a neighbour line

_WHITESPACE = re.compile(r"\s+")
_CLOSER_ONLY = re.compile(r"^[)\]}]+[,;:]*$")


def compact(line: str) -> str:
    """Lowercase and remove all whitespace."""
    return _WHITESPACE.sub("", line.lower())


def bracket_depth(text: str) -> int:
    """Open brackets minus closed brackets."""
    opened = sum(text.count(c) for c in "([{")
    closed = sum(text.count(c) for c in ")]}")
    return opened - closed


def similarity_upper_bound(a: str, b: str) -> float:
    """Highest similarity a and b could have, without running Levenshtein."""
    max_length = max(len(a), len(b))
    if max_length == 0:
        return 1.0
    # Each character only one side has needs at least one edit.
    a_chars, b_chars = Counter(a), Counter(b)
    only_in_a = sum((a_chars - b_chars).values())
    only_in_b = sum((b_chars - a_chars).values())
    return 1.0 - max(only_in_a, only_in_b) / max_length


def levenshtein_row(a: str, b: str, limit: int) -> list[int] | None:
    """Edit distance from a to every prefix of b (row[j] is for b[:j]).

    Returns None once no prefix can be within `limit` edits. Values above
    `limit` are not exact, which is fine since they can't pass anyway.
    """
    too_far = limit + 1
    previous = [j if j <= limit else too_far for j in range(len(b) + 1)]
    for i, a_char in enumerate(a, start=1):
        current = [too_far] * (len(b) + 1)
        if i <= limit:
            current[0] = i
        # Cells further than `limit` from the diagonal need more edits.
        for j in range(max(1, i - limit), min(len(b), i + limit) + 1):
            value = min(
                current[j - 1] + 1,
                previous[j] + 1,
                previous[j - 1] + (a_char != b[j - 1]),
            )
            current[j] = min(value, too_far)
        if min(current) > limit:
            return None
        previous = current
    return previous


def similarity(a: str, b: str, threshold: float = 0.0) -> float:
    """Normalized Levenshtein similarity, or 0.0 if it can't pass `threshold`."""
    max_length = max(len(a), len(b))
    if max_length == 0:
        return 1.0
    if threshold > 0 and similarity_upper_bound(a, b) <= threshold:
        return 0.0
    limit = int((1 - threshold) * max_length) + 1
    row = levenshtein_row(a, b, limit)
    if row is None or row[-1] > limit:
        return 0.0
    return 1.0 - row[-1] / max_length


def best_length_group(old, new, start, allowed, threshold):
    """Join `start` with each run of following lines and keep the best."""
    group = [start]
    joined = new[start - 1]
    best_group, best = [start], 0.0
    line = start + 1

    while len(group) < MAX_GROUP and line <= len(new) and line in allowed:
        group.append(line)
        joined += new[line - 1]

        score = similarity(old, joined, threshold)
        if score > best:
            best_group, best = list(group), score

        # Joined text is already too long, and it only gets longer.
        if len(old) <= threshold * len(joined):
            break
        line += 1

    return best_group, best


def match_piece(piece: str, old: str, pos: int) -> int | None:
    """Where the part of `old` matching `piece` ends, starting at `pos`."""
    remaining = len(old) - pos
    if not piece or remaining <= 0:
        return None

    # The matching part may be a little shorter or longer than the piece.
    slack = max(2, len(piece) // 5)
    lengths = sorted({
        min(length, remaining)
        for length in range(max(1, len(piece) - slack), len(piece) + slack + 1)
    })

    longest = lengths[-1]
    limit = int((1 - PIECE_THRESHOLD) * max(len(piece), longest)) + 1
    row = levenshtein_row(piece, old[pos:pos + longest], limit)
    if row is None:
        return None

    best_end, best = None, 0.0
    for length in lengths:
        score = 1.0 - row[length] / max(len(piece), length)
        if score > best:
            best_end, best = pos + length, score

    return best_end if best >= PIECE_THRESHOLD else None


def in_order_group(old, new, start, allowed, threshold):
    """Take lines that match the old line piece by piece, left to right.

    Up to MAX_SKIPS lines that don't fit (e.g. an added comment) are
    skipped and left unmatched.
    """
    pos = match_piece(new[start - 1], old, 0)
    if pos is None:
        return [start], 0.0

    group = [start]
    skips = 0
    line = start + 1

    while pos < len(old) and line <= len(new) and len(group) < MAX_GROUP:
        end = match_piece(new[line - 1], old, pos) if line in allowed else None
        if end is None:
            skips += 1
            if skips > MAX_SKIPS:
                break
        else:
            group.append(line)
            pos = end
        line += 1

    joined = "".join(new[n - 1] for n in group)
    return group, similarity(old, joined, threshold)


def add_closing_brackets(group, new, allowed):
    """Add following lines like ")" or "});" while brackets are still open.

    They add almost no text, so the score alone would leave them out.
    """
    depth = bracket_depth("".join(new[n - 1] for n in group))
    line = group[-1] + 1
    while (
        depth > 0
        and line <= len(new)
        and line in allowed
        and _CLOSER_ONLY.match(new[line - 1])
    ):
        group = group + [line]
        depth += bracket_depth(new[line - 1])
        line += 1
    return group


def find_groups(old_lines, new_lines, unmapped_old, unmapped_new,
                step4_matches, threshold):
    """Map old lines to groups of new lines. Lines must be compacted."""
    if not unmapped_new:
        return {}

    # Step 4 often matches just the first piece of a split, so that line
    # may still be part of the split.
    allowed = {o: set(unmapped_new) for o in unmapped_old}
    for o, n in step4_matches.items():
        allowed[o] = set(unmapped_new) | {n}

    proposals = []
    for old_no, allowed_new in allowed.items():
        old = old_lines[old_no - 1]
        if not old:
            continue
        step4_line = step4_matches.get(old_no)

        for start in sorted(allowed_new):
            if not new_lines[start - 1]:
                continue

            # Ties go to the first option.
            group, score = max(
                best_length_group(old, new_lines, start, allowed_new, threshold),
                in_order_group(old, new_lines, start, allowed_new, threshold),
                key=lambda option: option[1],
            )
            group = [n for n in group if new_lines[n - 1]]
            group = add_closing_brackets(group, new_lines, allowed_new)

            # A single line is a one-to-one match, which is Step 4's job.
            if len(group) < 2 or score <= threshold:
                continue

            # Only replace a Step 4 match with a group that keeps its line
            # and fits the old line better.
            if step4_line is not None:
                if step4_line not in group:
                    continue
                alone = calculate_text_similarity(old, new_lines[step4_line - 1])
                if score <= alone:
                    continue

            proposals.append((score, old_no, group))

    # Same order as Step 4: best score first, then smaller line movement.
    proposals.sort(key=lambda p: (-p[0], abs(p[1] - p[2][0]), p[1], p[2][0]))

    used_old, used_new, groups = set(), set(), {}
    for score, old_no, group in proposals:
        if old_no in used_old or any(n in used_new for n in group):
            continue
        groups[old_no] = group
        used_old.add(old_no)
        used_new.update(group)

    add_anchored_neighbours(groups, old_lines, new_lines, step4_matches,
                            set(unmapped_new))
    return dict(sorted(groups.items()))


def best_prefix_end(piece, text):
    """Where the part of `text` that best matches `piece` ends."""
    row = levenshtein_row(piece, text, len(piece) + len(text))
    return min(range(len(row)), key=lambda j: (row[j], abs(j - len(piece))))


def add_anchored_neighbours(groups, old_lines, new_lines, step4_matches, free_new):
    """Extend a Step 4 match with the next new line when it holds the rest.

    A split or merge with edits can score too low as a whole, but if Step 4
    already matched one piece, the leftover text should match the next line.
    """
    used_new = {n for group in groups.values() for n in group}
    for old_no, partner in step4_matches.items():
        if old_no in groups or partner in used_new:
            continue
        old, piece = old_lines[old_no - 1], new_lines[partner - 1]
        if not old or not piece:
            continue

        # The leftover can come after the matched piece or before it.
        for neighbour, flip in ((partner + 1, False), (partner - 1, True)):
            if neighbour not in free_new or neighbour in used_new:
                continue
            nxt = new_lines[neighbour - 1]
            if not nxt:
                continue
            a, b, c = (old[::-1], piece[::-1], nxt[::-1]) if flip else (old, piece, nxt)
            rest = a[best_prefix_end(b, a):]
            if len(rest) < ANCHOR_MIN_REST or len(rest) < 0.2 * len(a):
                continue
            if similarity(rest, c[-len(rest):]) >= SPLIT_THRESHOLD:
                groups[old_no] = sorted([partner, neighbour])
                used_new.update(groups[old_no])
                break


def find_rewraps(old_lines, new_lines, unmapped_old, unmapped_new,
                 step4_matches, groups, threshold):
    """Two old lines re-wrapped over several new lines.

    E.g. a long call reformatted so the first old line now ends partway
    through a new line, which both old lines then share.
    """
    used_new = {n for group in groups.values() for n in group}
    free_old = (set(unmapped_old) | set(step4_matches)) - set(groups)
    free_new = (set(unmapped_new) | set(step4_matches.values())) - used_new

    proposals = []
    for first_no in sorted(free_old):
        second_no = first_no + 1
        if second_no not in free_old:
            continue
        first, second = old_lines[first_no - 1], old_lines[second_no - 1]
        if not first or not second:
            continue
        text = first + second

        for start in sorted(free_new):
            if not new_lines[start - 1]:
                continue
            group, score = best_length_group(text, new_lines, start, free_new, threshold)
            group = [n for n in group if new_lines[n - 1]]
            # Fewer new lines than three would be a merge, not a re-wrap.
            if len(group) < 3 or score <= threshold:
                continue

            # Find where the first old line ends inside the joined new lines.
            joined = "".join(new_lines[n - 1] for n in group)
            cut = best_prefix_end(first, joined)
            starts, pos = [], 0
            for n in group:
                starts.append(pos)
                pos += len(new_lines[n - 1])
            # A cut on a line boundary is two one-to-one matches, not a re-wrap.
            if cut in starts or cut >= len(joined):
                continue
            # Each old line has to match its own part, not just the pair overall.
            if (similarity(first, joined[:cut], threshold) <= threshold
                    or similarity(second, joined[cut:], threshold) <= threshold):
                continue
            first_part = [n for n, s in zip(group, starts) if s < cut]
            second_part = [n for n, s in zip(group, starts)
                           if s + len(new_lines[n - 1]) > cut]
            proposals.append((score, first_no, first_part, second_part))

    proposals.sort(key=lambda p: (-p[0], p[1], p[2][0]))
    used_old = set()
    found = {}
    for score, first_no, first_part, second_part in proposals:
        lines = set(first_part) | set(second_part)
        if {first_no, first_no + 1} & used_old or lines & used_new:
            continue
        found[first_no], found[first_no + 1] = first_part, second_part
        used_old.update((first_no, first_no + 1))
        used_new.update(lines)

    # The second old line can also end a split that was already found.
    for old_no, group in sorted({**groups, **found}.items()):
        nxt = old_no + 1
        if nxt not in free_old or nxt in used_old or nxt in found or not old_lines[nxt - 1]:
            continue
        old, joined = old_lines[old_no - 1], "".join(new_lines[n - 1] for n in group)
        both = similarity(old + old_lines[nxt - 1], joined, threshold)
        if both < threshold or both <= similarity(old, joined):
            continue
        cut = best_prefix_end(old, joined)
        end = 0
        for n in group:
            end += len(new_lines[n - 1])
            if end > cut:
                break
        if end - len(new_lines[n - 1]) < cut:  # the old line ends inside line n
            found[nxt] = [m for m in group if m >= n]
            used_old.add(nxt)
    return found


def detect_line_splits(
    old_raw: list[str],
    new_raw: list[str],
    unmapped_old: list[int],
    unmapped_new: list[int],
    step4_matches: dict[int, int] | None = None,
    threshold: float = SPLIT_THRESHOLD,
) -> dict[int, list[int]]:
    """Return {old line: [new lines]} for each split."""
    old_lines = [compact(l) for l in old_raw]
    new_lines = [compact(l) for l in new_raw]
    step4_matches = step4_matches or {}
    groups = find_groups(old_lines, new_lines, unmapped_old, unmapped_new,
                         step4_matches, threshold)
    groups.update(find_rewraps(old_lines, new_lines, unmapped_old, unmapped_new,
                               step4_matches, groups, threshold))
    return dict(sorted(groups.items()))


def detect_line_merges(
    old_raw: list[str],
    new_raw: list[str],
    unmapped_old: list[int],
    unmapped_new: list[int],
    step4_matches: dict[int, int] | None = None,
    threshold: float = SPLIT_THRESHOLD,
) -> dict[int, list[int]]:
    """Return {new line: [old lines]} for each merge.

    A merge is a split seen backwards, so this swaps the two files.
    """
    flipped = {n: o for o, n in (step4_matches or {}).items()}
    return find_groups(
        [compact(l) for l in new_raw],
        [compact(l) for l in old_raw],
        unmapped_new,
        unmapped_old,
        flipped,
        threshold,
    )
