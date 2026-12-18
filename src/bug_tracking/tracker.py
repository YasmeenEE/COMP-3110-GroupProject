"""SZZ-style candidate discovery with LHDiff history tracing and evidence."""
from __future__ import annotations

import ast
from difflib import SequenceMatcher
from functools import lru_cache

from ..line_mapping import map_lines
from .classifier import classify_fix, is_source_path
from .git_repository import GitError, GitRepository


def affected_old_lines(old: tuple[str, ...], new: tuple[str, ...]) -> list[int]:
    """Use raw, case-sensitive text: preprocessing would hide real fixes."""
    return [n for tag, a, b, _, _ in SequenceMatcher(
        a=old, b=new, autojunk=False
    ).get_opcodes() if tag in {'replace', 'delete'} for n in range(a + 1, b + 1)]


def is_code_line(line: str, path: str = '') -> bool:
    """Conservative whole-line comment/blank filter; no language parser."""
    text = line.strip()
    if not text or text.startswith(('//', '/*', '*/', '* ', '<!--')):
        return False
    # C/C++ preprocessor directives and decrement expressions are code.
    hash_languages = ('.py', '.rb', '.sh', '.bash', '.pl', '.r', '.yaml', '.yml', '.toml', '.ps1')
    if text.startswith('#') and (path.lower().endswith(hash_languages) or path.endswith('Makefile')):
        return False
    return not (text.startswith('-- ') and path.lower().endswith('.sql'))


def code_line_numbers(path: str, lines: tuple[str, ...]) -> set[int]:
    """Filter obvious comments; also exclude actual Python docstring nodes."""
    eligible = {n for n, text in enumerate(lines, 1) if is_code_line(text, path)}
    if path.endswith('.py'):
        try:
            tree = ast.parse('\n'.join(lines))
        except (SyntaxError, ValueError):
            return eligible
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if ast.get_docstring(node, clean=False) is not None:
                    doc = node.body[0]
                    eligible.difference_update(range(doc.lineno, doc.end_lineno + 1))
    return eligible


def same_text(old: str, new_parts: list[str], ignore_indentation: bool = False) -> bool:
    """Preserve raw text by default; splits join trimmed fragments with spaces."""
    if len(new_parts) == 1 and not ignore_indentation:
        return old == new_parts[0]
    return old.strip() == ' '.join(part.strip() for part in new_parts)


class BugTracker:
    def __init__(self, repository: GitRepository, max_depth: int = 500,
                 ignore_indentation: bool = False):
        if max_depth < 1:
            raise ValueError('max_depth must be positive')
        self.repo = repository
        self.max_depth = max_depth
        self.ignore_indentation = ignore_indentation

    @lru_cache(maxsize=128)
    def mapping(self, parent: str, sha: str, old_path: str, new_path: str) -> dict[int, list[int]]:
        old = self.repo.lines(parent, old_path)
        new = self.repo.lines(sha, new_path)
        # A pure rename does not need similarity scoring.
        if old == new:
            return {n: [n] for n in range(1, len(old) + 1)}
        return map_lines(list(old), list(new))

    @lru_cache(maxsize=128)
    def links(self, parent: str, sha: str, old_path: str, new_path: str) -> tuple[dict, dict]:
        forward = self.mapping(parent, sha, old_path, new_path)
        backward = {}
        for old_line, new_lines in forward.items():
            for new_line in new_lines:
                backward.setdefault(new_line, []).append(old_line)
        return forward, backward

    @lru_cache(maxsize=2048)
    def trace(self, sha: str, path: str, line: int) -> dict:
        """Follow a line until its text changes or the history becomes uncertain."""
        steps = []
        skipped = 0
        for _ in range(self.max_depth):
            try:
                commit = self.repo.commit(sha)
                if not commit.parents:
                    if self.repo.shallow:
                        return self._unresolved(sha, path, line, 'shallow history boundary', steps, skipped)
                    return self._origin(sha, path, line, 'root commit', steps, skipped)
                if len(commit.parents) != 1:
                    return self._unresolved(sha, path, line, 'merge history boundary', steps, skipped)
                parent = commit.parents[0]
                change = next((c for c in self.repo.changes(parent, sha) if c.new_path == path), None)
                if change is None:
                    sha = parent
                    skipped += 1
                    continue
                if change.old_path is None:
                    return self._origin(sha, path, line, 'file added', steps, skipped)
                old_path = change.old_path
                old, new = self.repo.lines(parent, old_path), self.repo.lines(sha, path)
                forward, backward = self.links(parent, sha, old_path, path)
                preceding = backward.get(line, [])
                if len(preceding) != 1:
                    reason = (
                        'missing predecessor mapping' if not preceding
                        else 'ambiguous predecessor mapping'
                    )
                    return self._unresolved(sha, path, line, reason, steps, skipped)
                old_line = preceding[0]
                group = forward[old_line]
                new_text = [new[n - 1] for n in group]
                unchanged = same_text(old[old_line - 1], new_text, self.ignore_indentation)
                if unchanged:
                    kind = 'split' if len(group) > 1 else 'mapped unchanged text'
                else:
                    kind = 'substantive edit'
                steps.append({
                    'commit': sha, 'path': path, 'line': line, 'new_lines': group,
                    'parent_commit': parent, 'parent_path': old_path, 'parent_line': old_line,
                    'old_text': old[old_line - 1], 'new_text': new_text,
                    'kind': kind,
                })
                if not unchanged:
                    return self._origin(sha, path, line, 'mapped substantive edit', steps, skipped)
                sha, path, line = parent, old_path, old_line
            except GitError as exc:
                return self._unresolved(sha, path, line, str(exc), steps, skipped)
        return self._unresolved(sha, path, line, 'history depth limit', steps, skipped)

    @staticmethod
    def _unresolved(sha, path, line, reason, steps, skipped):
        return {'status': 'unresolved', 'reason': reason, 'trace': steps,
                'boundary': {'commit': sha, 'path': path, 'line': line},
                'unchanged_commits_skipped': skipped}

    def _origin(self, sha, path, line, reason, steps, skipped):
        commit = self.repo.commit(sha)
        return {'status': 'candidate', 'commit': sha, 'path': path, 'line': line,
                'author': commit.author, 'date': commit.date, 'subject': commit.message.partition('\n')[0],
                'text': self.repo.lines(sha, path)[line - 1],
                'reason': reason, 'trace': steps, 'unchanged_commits_skipped': skipped}

    def analyze_fix(self, revision: str, explicit: bool = False) -> dict:
        sha = self.repo.resolve(revision)
        commit = self.repo.commit(sha)
        result = {'fix_commit': sha, 'subject': commit.message.partition('\n')[0],
                  'author': commit.author, 'date': commit.date, 'parent_commit': None,
                  'classification': None, 'status': 'skipped', 'evidence': [], 'notes': [],
                  'candidates': [], 'files': [], 'summary': {},
                  'verification': {'status': 'not_run'}}
        if len(commit.parents) != 1:
            result['notes'].append('Fix must have exactly one parent; root/merge fixes are unsupported.')
            return result
        parent = commit.parents[0]
        result['parent_commit'] = parent
        changes = self.repo.changes(parent, sha)
        classification = classify_fix(commit.message, [c.new_path or c.old_path for c in changes])
        result['classification'] = classification.to_dict()
        if not explicit and not classification.is_bug_fix:
            return result
        result['status'] = 'analyzed'
        if explicit:
            result['notes'].append('Fix selected explicitly; commit-message classification was overridden.')
        stats = self.repo.numstat(parent, sha)
        for index, change in enumerate(changes):
            path = change.old_path or change.new_path
            key = (change.old_path or path, change.new_path or path)
            added, deleted = stats.get(key, (None, None))
            source = any(is_source_path(p) for p in (change.old_path, change.new_path) if p)
            file_result = {
                'old_path': change.old_path, 'new_path': change.new_path, 'status': change.status,
                'lines_added': added, 'lines_deleted': deleted, 'binary': added is None,
                'analysis_status': 'pending', 'altered_lines': [],
            }
            result['files'].append(file_result)
            try:
                old = self.repo.lines(parent, change.old_path) if change.old_path else ()
                new = self.repo.lines(sha, change.new_path) if change.new_path else ()
                old_changed, new_changed = self.repo.changed_lines(
                    parent, sha, change.old_path, change.new_path
                )
                forward, backward = {}, {}
                if source and old and new and (old_changed or new_changed):
                    forward, backward = self.links(parent, sha, change.old_path, change.new_path)
                eligible = (
                    code_line_numbers(change.old_path or path, old)
                    if source and old_changed else set()
                )
                evidence_ids = {}
                for line in old_changed:
                    group = forward.get(line, [])
                    row = {'side': 'old', 'number': line, 'text': old[line - 1],
                           'mapped_lines': group, 'evidence_ids': []}
                    if not source:
                        row['tracking_status'] = 'excluded_file'
                    elif line not in eligible:
                        row['tracking_status'] = 'comment_or_blank'
                    elif group and same_text(
                        old[line - 1], [new[n - 1] for n in group], self.ignore_indentation
                    ):
                        row['tracking_status'] = 'unchanged_text'
                    else:
                        origin = self.trace(parent, change.old_path, line)
                        evidence_id = f'{index}:old:{line}'
                        evidence_ids[line] = evidence_id
                        row['tracking_status'] = origin['status']
                        row['evidence_ids'] = [evidence_id]
                        result['evidence'].append({
                            'id': evidence_id, 'fix_path': change.new_path,
                            'fix_lines': group, 'parent_path': change.old_path,
                            'parent_line': line, 'old_text': old[line - 1], 'origin': origin,
                        })
                    file_result['altered_lines'].append(row)
                for line in new_changed:
                    preceding = backward.get(line, [])
                    ids = [evidence_ids[n] for n in preceding if n in evidence_ids]
                    if not source:
                        tracking_status = 'excluded_file'
                    elif ids:
                        tracking_status = 'linked_to_old_line'
                    else:
                        tracking_status = 'not_a_trace_seed' if preceding else 'no_predecessor'
                    file_result['altered_lines'].append({
                        'side': 'new', 'number': line, 'text': new[line - 1],
                        'mapped_lines': preceding, 'evidence_ids': ids,
                        'tracking_status': tracking_status,
                    })
                file_result['analysis_status'] = 'analyzed' if source else 'excluded_file'
            except GitError as exc:
                file_result['analysis_status'] = 'unreadable'
                file_result['reason'] = str(exc)
                result['notes'].append(f'{path}: {exc}')
        groups = {}
        for evidence in result['evidence']:
            origin = evidence['origin']
            if origin['status'] == 'candidate':
                groups.setdefault(origin['commit'], []).append(evidence)
        result['candidates'] = [
            {'commit': candidate, 'subject': items[0]['origin']['subject'],
             'supporting_lines': len(items)}
            for candidate, items in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
        ]
        if not result['evidence']:
            result['notes'].append(
                'No traceable old code lines. Addition-only fixes require another technique.'
            )
        result['summary'] = {
            'files_changed': len(changes),
            'source_files_analyzed': sum(f['analysis_status'] == 'analyzed' for f in result['files']),
            'unreadable_files': sum(f['analysis_status'] == 'unreadable' for f in result['files']),
            'binary_files': sum(f['binary'] for f in result['files']),
            'lines_added': sum(f['lines_added'] or 0 for f in result['files']),
            'lines_deleted': sum(f['lines_deleted'] or 0 for f in result['files']),
            'old_lines_traced': len(result['evidence']),
            'unresolved_lines': sum(e['origin']['status'] == 'unresolved' for e in result['evidence']),
        }
        return result
