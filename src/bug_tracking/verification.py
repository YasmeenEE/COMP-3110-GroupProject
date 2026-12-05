"""Check a bug-specific regression test in disposable historical checkouts."""
from __future__ import annotations

from pathlib import Path
import os
import subprocess
import tempfile

from .git_repository import GitError, GitRepository


def verify_first_failure(repo: GitRepository, fix: str, good: str,
                         command: list[str], max_commits: int = 200,
                         timeout: int = 60) -> dict:
    """Find the first reproducible failure in a bounded, single-parent range."""
    if not command or max_commits < 1 or timeout < 1:
        raise ValueError('A test command and positive limits are required')
    fix, good = repo.resolve(fix), repo.resolve(good)
    report = {
        'status': 'unresolved', 'fix_commit': fix, 'good_commit': good,
        'command': command, 'max_commits': max_commits, 'timeout_seconds': timeout,
        'scope': 'single-parent history after the supplied good commit, through the fix parent',
        'tests': [],
    }

    def stop(reason):
        report['reason'] = reason
        return report

    commit = repo.commit(fix)
    if len(commit.parents) != 1:
        return stop('The fix must have one parent')
    bad = commit.parents[0]
    report['bad_commit'] = bad
    revisions = []
    cursor = bad
    while cursor != good:
        if len(revisions) >= max_commits:
            return stop('Verification range exceeds the commit limit')
        previous = repo.commit(cursor)
        if len(previous.parents) != 1:
            return stop(
                'The range crosses a merge, history boundary, '
                'or is not descended from the good commit'
            )
        revisions.append(cursor)
        cursor = previous.parents[0]
    report['commits_in_range'] = len(revisions)

    with tempfile.TemporaryDirectory(prefix='bug-history-') as directory:
        checkout = Path(directory) / 'checkout'
        # Reset and clean only the disposable clone.
        repo.run('clone', '--quiet', '--shared', '--no-checkout',
                 '-c', 'core.autocrlf=false', '--', str(repo.path), str(checkout))
        temporary = GitRepository(checkout)
        completed = {}

        def test(sha):
            if sha in completed:
                return completed[sha]
            item = {'commit': sha, 'outcome': 'error', 'returncode': None}
            try:
                temporary.run('reset', '--hard', sha)
                temporary.run('clean', '-ffdx')
                env = {**os.environ, 'BUG_HISTORY_REVISION': sha}
                with tempfile.TemporaryFile() as log:
                    try:
                        process = subprocess.run(command, cwd=checkout, env=env,
                                                 stdout=log, stderr=subprocess.STDOUT,
                                                 timeout=timeout)
                        item['returncode'] = process.returncode
                        item['outcome'] = {0: 'pass', 1: 'fail', 125: 'skip'}.get(process.returncode, 'error')
                    except subprocess.TimeoutExpired:
                        item['outcome'] = 'skip'
                        item['reason'] = 'test timeout'
                    log.seek(0, os.SEEK_END)
                    log.seek(max(0, log.tell() - 4000))
                    item['output_tail'] = log.read().decode('utf-8', errors='replace')
            except (OSError, GitError) as exc:
                item['reason'] = str(exc)
            completed[sha] = item
            report['tests'].append(item)
            return item

        # A failing test is useful only if it passes before the bug and after the fix.
        for sha, expected, label in ((good, 'pass', 'known-good revision'),
                                     (fix, 'pass', 'fix revision'),
                                     (bad, 'fail', 'fix parent')):
            if test(sha)['outcome'] != expected:
                return stop(f'The {label} did not produce the expected {expected} result')

        uncertain = []
        passing_parent = good
        for sha in reversed(revisions):
            outcome = test(sha)['outcome']
            if outcome in {'skip', 'error'}:
                uncertain.append(sha)
            elif outcome == 'fail':
                report['first_observed_failure'] = sha
                if uncertain:
                    report['unverified_commits'] = uncertain
                    return stop('Untestable revisions prevent identifying the first failure')
                introduction = repo.commit(sha)
                report.update({
                    'status': 'verified_first_failure', 'first_failing_commit': sha,
                    'passing_parent': passing_parent, 'author': introduction.author,
                    'date': introduction.date, 'subject': introduction.message.partition('\n')[0],
                })
                return report
            else:
                passing_parent = sha
    return stop('No failing revision was found in the selected range')
