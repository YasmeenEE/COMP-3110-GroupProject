"""Scan fix commits, trace changed lines, and save a detailed history report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from src.bug_tracking import BugTracker, GitError, GitRepository
from src.bug_tracking.verification import verify_first_failure


def format_text(report: dict) -> str:
    lines = [report['method'], report['warning'],
             f"Examined {report['commits_examined']} commits; {len(report['fixes'])} selected fixes."]
    if report['shallow_history']:
        lines.append('Shallow repository: results may stop at the history boundary.')
    for fix in report['fixes']:
        lines.append(f"\nFix {fix['fix_commit'][:12]}: {fix['subject']}")
        if fix['summary']:
            summary = fix['summary']
            lines.append(
                f"  {summary['files_changed']} files changed; "
                f"+{summary['lines_added']} / -{summary['lines_deleted']} text lines."
            )
            lines.append(
                f"  {summary['source_files_analyzed']} source files analyzed; "
                f"{summary['unresolved_lines']} unresolved old lines."
            )
        for file in fix['files']:
            path = file['new_path'] or file['old_path']
            if file['binary']:
                counts = 'binary; line counts unavailable'
            else:
                counts = f"+{file['lines_added']} / -{file['lines_deleted']}"
            lines.append(f"  {file['status']} {path}: {counts}")
            for row in file['altered_lines']:
                lines.append(
                    f"    {row['side']}:{row['number']} -> "
                    f"{row['mapped_lines']} [{row['tracking_status']}]"
                )
        for evidence in fix['evidence']:
            origin = evidence['origin']
            target = origin.get('commit', 'unresolved')[:12]
            lines.append(
                f"  {evidence['parent_path']}:{evidence['parent_line']} "
                f"-> {target}: {origin['reason']}"
            )
        verification = fix['verification']
        lines.append(f"  Verification: {verification['status']}")
        if 'first_failing_commit' in verification:
            lines.append(f"    First failing revision in range: {verification['first_failing_commit']}")
        if 'reason' in verification:
            lines.append(f"    {verification['reason']}")
        lines.extend(f'  Note: {note}' for note in fix['notes'])
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repository', help='path to a local Git repository')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--fix', action='append', help='explicit fix SHA/ref; repeat for multiple fixes')
    mode.add_argument('--ref', default='HEAD', help='branch/ref to scan')
    parser.add_argument('--limit', type=int, default=100)
    parser.add_argument('--max-depth', type=int, default=500)
    parser.add_argument('--ignore-indentation', action='store_true')
    parser.add_argument('--format', choices=('text', 'json'), default='text')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--verify-good', help='known passing revision; requires one explicit --fix')
    parser.add_argument('--verify-limit', type=int, default=200)
    parser.add_argument('--test-timeout', type=int, default=60)
    parser.add_argument('--test-command', nargs=argparse.REMAINDER,
                        help='regression test command; put this option last')
    args = parser.parse_args(argv)
    if min(args.limit, args.max_depth, args.verify_limit, args.test_timeout) < 1:
        parser.error('All limits must be positive')
    if bool(args.verify_good) != bool(args.test_command):
        parser.error('Use --verify-good together with --test-command')
    if args.verify_good and (not args.fix or len(args.fix) != 1):
        parser.error('Verification requires exactly one explicit --fix')
    try:
        repo = GitRepository(args.repository)
        tracker = BugTracker(repo, args.max_depth, args.ignore_indentation)
        revisions = args.fix or repo.revisions(args.ref, args.limit)
        analyzed = [tracker.analyze_fix(revision, explicit=bool(args.fix)) for revision in revisions]
        if args.verify_good:
            analyzed[0]['verification'] = verify_first_failure(
                repo, args.fix[0], args.verify_good, args.test_command,
                args.verify_limit, args.test_timeout,
            )
        report = {
            'schema_version': 2, 'method': 'LHDiff-assisted bug history',
            'warning': (
                'Line origins are candidates. Verification applies to one regression test '
                'and the selected history range.'
            ),
            'repository': str(repo.path), 'shallow_history': repo.shallow,
            'configuration': {
                'max_depth': args.max_depth,
                'ignore_indentation': args.ignore_indentation,
                'history_policy': 'stop at merges',
                'line_mapper': 'src.line_mapping.map_lines',
            },
            'commits_examined': len(revisions),
            'skipped_commits': sum(r['status'] == 'skipped' for r in analyzed),
            'fixes': [r for r in analyzed if r['status'] != 'skipped' or args.fix],
        }
        if args.format == 'json':
            output = json.dumps(report, indent=2, ensure_ascii=False)
        else:
            output = format_text(report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(output + '\n', encoding='utf-8')
        else:
            print(output)
        return 0
    except (GitError, OSError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
