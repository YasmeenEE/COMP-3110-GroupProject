"""Checks for detailed reports and regression-test verification."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest.mock import patch

from bug_tracker import main
from test_bug_tracking import History
from src.bug_tracking import BugTracker, GitRepository
from src.bug_tracking.verification import verify_first_failure


class DetailedHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.history = History(self.temp.name)
        self.repo = GitRepository(self.temp.name)

    def test_statistics_include_docs_and_binary_files(self):
        h = self.history
        (h.path / 'README.md').write_text('Old notes\n', encoding='utf-8')
        (h.path / 'data.bin').write_bytes(b'\0old')
        h.commit('value = -1\n', 'Initial behavior')
        (h.path / 'README.md').write_text('New notes\n', encoding='utf-8')
        (h.path / 'data.bin').write_bytes(b'\0new')
        (h.path / 'helper.py').write_text('a = 1\nb = 2\n', encoding='utf-8')
        fix = h.commit('value = 0\n', 'Fix value error')
        report = BugTracker(self.repo).analyze_fix(fix)
        self.assertEqual(report['summary']['files_changed'], 4)
        self.assertEqual(report['summary']['lines_added'], 4)
        self.assertEqual(report['summary']['lines_deleted'], 2)
        self.assertEqual(report['summary']['binary_files'], 1)
        for file in report['files']:
            if file['binary']:
                self.assertIsNone(file['lines_added'])
            else:
                rows = file['altered_lines']
                self.assertEqual(sum(r['side'] == 'old' for r in rows), file['lines_deleted'])
                self.assertEqual(sum(r['side'] == 'new' for r in rows), file['lines_added'])
        evidence = report['evidence'][0]
        app = next(f for f in report['files'] if f['new_path'] == 'app.py')
        self.assertIn(evidence['id'], app['altered_lines'][0]['evidence_ids'])

    def test_missing_mapping_does_not_invent_an_origin(self):
        h = self.history
        h.commit('value = -1\n', 'Add behavior')
        h.commit('# explanation\nvalue = -1\n', 'Explain behavior')
        fix = h.commit('# explanation\nvalue = 0\n', 'Fix value error')
        tracker = BugTracker(self.repo)
        with patch.object(tracker, 'mapping', return_value={}):
            report = tracker.analyze_fix(fix)
        self.assertEqual(report['candidates'], [])
        self.assertEqual(report['evidence'][0]['origin']['reason'], 'missing predecessor mapping')

    def test_ambiguous_mapping_stays_unresolved(self):
        h = self.history
        h.commit('flag = 1\nvalue = -1\n', 'Add behavior')
        shifted = h.commit('flag = 1\n# note\nvalue = -1\n', 'Add explanation')
        fix = h.commit('flag = 1\n# note\nvalue = 0\n', 'Fix value error')
        tracker = BugTracker(self.repo)
        original = tracker.mapping

        def mapping(parent, sha, old_path, new_path):
            return {1: [3], 2: [3]} if sha == shifted else original(parent, sha, old_path, new_path)

        with patch.object(tracker, 'mapping', side_effect=mapping):
            report = tracker.analyze_fix(fix)
        self.assertEqual(report['candidates'], [])
        self.assertEqual(report['evidence'][0]['origin']['reason'], 'ambiguous predecessor mapping')

    def test_pure_rename_has_zero_line_changes(self):
        h = self.history
        h.commit('value = -1\n', 'Add behavior')
        h.git('mv', 'app.py', 'new name.py')
        h.git('commit', '-qm', 'Fix module naming bug')
        report = BugTracker(self.repo).analyze_fix('HEAD')
        file = report['files'][0]
        self.assertTrue(file['status'].startswith('R'))
        self.assertEqual((file['lines_added'], file['lines_deleted']), (0, 0))
        self.assertEqual(file['altered_lines'], [])

    def test_unicode_separator_is_not_a_git_line_break(self):
        sha = self.history.commit('value = "a\u2028b"\n', 'Add text')
        self.assertEqual(len(self.repo.lines(sha, 'app.py')), 1)

    def test_separate_hunks_keep_both_sides_line_numbers(self):
        old = ''.join(f'value_{n} = {n}\n' for n in range(1, 11))
        self.history.commit(old, 'Initial values')
        new = '# explanation\n' + old.replace('value_2 = 2', 'value_2 = -2')
        new = new.replace('value_8 = 8', 'value_8 = -8')
        fix = self.history.commit(new, 'Fix two value errors')
        report = BugTracker(self.repo).analyze_fix(fix)
        rows = report['files'][0]['altered_lines']
        self.assertEqual({r['number'] for r in rows if r['side'] == 'old'}, {2, 8})
        self.assertEqual({r['number'] for r in rows if r['side'] == 'new'}, {1, 3, 9})
        self.assertEqual(report['summary']['lines_added'], 3)
        self.assertEqual(report['summary']['lines_deleted'], 2)


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.history = History(self.temp.name)
        self.repo = GitRepository(self.temp.name)
        self.command = [sys.executable, '-c',
                        "import runpy, sys; sys.exit(0 if runpy.run_path('app.py')['value'] == 0 else 1)"]

    def make_history(self):
        good = self.history.commit('value = 0\n', 'Initial behavior')
        bug = self.history.commit('value = -1\n', 'Change value')
        self.history.commit('helper = 1\n', 'Unrelated work', 'helper.py')
        fix = self.history.commit('value = 0\n', 'Fix value error')
        return good, bug, fix

    def test_first_failure_and_original_checkout_are_preserved(self):
        good, bug, fix = self.make_history()
        app = self.history.path / 'app.py'
        app.write_text('value = 999\n', encoding='utf-8')
        before = self.history.git('status', '--porcelain')
        report = verify_first_failure(self.repo, fix, good, self.command)
        self.assertEqual(report['status'], 'verified_first_failure')
        self.assertEqual(report['first_failing_commit'], bug)
        self.assertEqual(report['passing_parent'], good)
        self.assertEqual(self.history.git('status', '--porcelain'), before)
        self.assertEqual(self.history.git('rev-parse', 'HEAD'), fix)
        self.assertEqual(app.read_text(encoding='utf-8'), 'value = 999\n')

    def test_earlier_failure_is_found_after_reintroduction(self):
        h = self.history
        good = h.commit('value = 0\n', 'Initial behavior')
        first = h.commit('value = -1\n', 'First regression')
        h.commit('value = 0\n', 'Temporary repair')
        h.commit('value = -1\n', 'Reintroduce regression')
        fix = h.commit('value = 0\n', 'Fix value error')
        report = verify_first_failure(self.repo, fix, good, self.command)
        self.assertEqual(report['first_failing_commit'], first)

    def test_untestable_revision_prevents_an_exact_claim(self):
        h = self.history
        good = h.commit('value = 0\n', 'Initial behavior')
        unknown = h.commit('value = 0\nhelper = 1\n', 'Untestable revision')
        h.commit('value = -1\nhelper = 1\n', 'Introduce regression')
        fix = h.commit('value = 0\nhelper = 1\n', 'Fix value error')
        code = ("import os, runpy, sys; "
                f"sys.exit(125 if os.environ['BUG_HISTORY_REVISION'] == {unknown!r} "
                "else 0 if runpy.run_path('app.py')['value'] == 0 else 1)")
        report = verify_first_failure(self.repo, fix, good, [sys.executable, '-c', code])
        self.assertEqual(report['status'], 'unresolved')
        self.assertEqual(report['unverified_commits'], [unknown])
        self.assertNotIn('first_failing_commit', report)

    def test_range_limit_and_bad_baseline(self):
        good, bug, fix = self.make_history()
        limited = verify_first_failure(self.repo, fix, good, self.command, max_commits=1)
        self.assertEqual(limited['status'], 'unresolved')
        invalid = verify_first_failure(self.repo, fix, bug, self.command)
        self.assertEqual(invalid['status'], 'unresolved')
        self.assertIn('known-good', invalid['reason'])

    def test_cli_saves_the_verified_report(self):
        good, bug, fix = self.make_history()
        destination = self.history.path / 'reports' / 'verified.json'
        result = main([
            str(self.history.path), '--fix', fix, '--verify-good', good,
            '--format', 'json', '--output', str(destination),
            '--test-command', *self.command,
        ])
        self.assertEqual(result, 0)
        report = json.loads(destination.read_text(encoding='utf-8'))
        self.assertEqual(report['schema_version'], 2)
        self.assertEqual(report['fixes'][0]['verification']['first_failing_commit'], bug)

    def test_merge_range_stays_unresolved(self):
        h = self.history
        good = h.commit('value = 0\n', 'Initial behavior')
        h.commit('value = -1\n', 'Introduce regression')
        branch = h.git('branch', '--show-current')
        h.git('checkout', '-qb', 'side')
        h.commit('side = 1\n', 'Side work', 'side.py')
        h.git('checkout', '-q', branch)
        h.commit('other = 1\n', 'Other work', 'other.py')
        h.git('merge', '--no-ff', '-qm', 'Merge side', 'side')
        fix = h.commit('value = 0\n', 'Fix value error')
        report = verify_first_failure(self.repo, fix, good, self.command)
        self.assertEqual(report['status'], 'unresolved')
        self.assertIn('merge', report['reason'])
        self.assertEqual(report['tests'], [])

    def test_test_errors_are_not_reported_as_bug_failures(self):
        good, _, fix = self.make_history()
        command = [sys.executable, '-c', 'raise SystemExit(2)']
        report = verify_first_failure(self.repo, fix, good, command)
        self.assertEqual(report['status'], 'unresolved')
        self.assertEqual(report['tests'][0]['outcome'], 'error')
        self.assertNotIn('first_failing_commit', report)


if __name__ == '__main__':
    unittest.main()
