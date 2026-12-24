"""Real local Git plus fake GitHub transport for interrupted synchronization."""
import copy
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from scripts.personal import policy, sync_upstream as sync


ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / 'build/policy-tests'
TMP_ROOT.mkdir(parents=True, exist_ok=True)
CONFIG = {'repository': 'owner/personal', 'upstream_repository': 'upstream/project',
          'stable_branch': 'main'}


class FakeGitHub:
    """Only the synchronization controller's documented HTTP boundaries."""
    def __init__(self):
        self.branches = {}
        self.pulls = []
        self.runs = []
        self.calls = []
        self.fail_pr_once = False
        self.fail_dispatch_once = False

    def pull(self, branch, sha, state='open', repository='owner/personal'):
        number = len(self.pulls) + 1
        item = {'number': number, 'html_url': f'https://github.com/owner/personal/pull/{number}',
                'state': state, 'draft': True, 'merged_at': None,
                'head': {'ref': branch, 'sha': sha, 'repo': {'full_name': repository}},
                'base': {'ref': 'main', 'repo': {'full_name': 'owner/personal'}}}
        self.pulls.append(item)
        return item

    def request(self, route, method='GET', body=None):
        self.calls.append((route, method, copy.deepcopy(body)))
        parts = urlsplit(route)
        query = parse_qs(parts.query)
        prefix = '/repos/owner/personal'
        if not parts.path.startswith(prefix + '/'):
            raise AssertionError('An unexpected repository/API route reached the fake')
        endpoint = parts.path[len(prefix):]
        if endpoint.startswith('/git/ref/heads/') and method == 'GET':
            branch = endpoint.removeprefix('/git/ref/heads/')
            if branch not in self.branches:
                raise HTTPError(route, 404, 'Not found', None, None)
            return {'ref': 'refs/heads/' + branch,
                    'object': {'sha': self.branches[branch], 'type': 'commit'}}
        if endpoint == '/pulls' and method == 'GET':
            if query.get('state') != ['all'] or query.get('head') is None:
                raise AssertionError('Recovery must search closed as well as open PRs by head')
            page = int(query.get('page', ['1'])[0])
            return copy.deepcopy(self.pulls[(page-1)*100:page*100])
        if endpoint == '/pulls' and method == 'POST':
            if self.fail_pr_once:
                self.fail_pr_once = False
                raise HTTPError(route, 503, 'Simulated PR failure after branch push', None, None)
            if body.get('draft') is not True or body.get('base') != 'main':
                raise AssertionError('The controller may only create draft PRs into main')
            result = self.pull(body['head'], self.branches[body['head']])
            result.update({'title': body['title'], 'body': body['body']})
            return copy.deepcopy(result)
        if endpoint == '/actions/workflows/personal-ci.yml/runs' and method == 'GET':
            if query.get('head_sha') is None:
                raise AssertionError('Recovery must query the exact candidate SHA')
            page = int(query.get('page', ['1'])[0])
            # Include unrelated fixture results to exercise response validation.
            return {'total_count': len(self.runs),
                    'workflow_runs': copy.deepcopy(self.runs[(page-1)*100:page*100])}
        if endpoint == '/actions/workflows/personal-ci.yml/dispatches' and method == 'POST':
            if self.fail_dispatch_once:
                self.fail_dispatch_once = False
                raise HTTPError(route, 503, 'Simulated dispatch failure', None, None)
            self.runs.append({'id': len(self.runs)+1, 'head_sha': self.branches[body['ref']],
                              'head_branch': body['ref'], 'status': 'queued',
                              'conclusion': None, 'path': '.github/workflows/personal-ci.yml',
                              'head_repository': {'full_name': 'owner/personal'}})
            return None
        raise AssertionError(f'Unexpected mutation/route: {method} {route}')

    def posts(self, endpoint):
        return [body for route, method, body in self.calls
                if method == 'POST' and urlsplit(route).path.endswith(endpoint)]


class SyncRecoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        cls.addClassCleanup(cls.fixture_tmp.cleanup)
        fixture = cls()
        fixture.root = Path(cls.fixture_tmp.name)
        fixture.real_git = sync.git
        fixture.initialize_repository()
        cls.fixture = fixture

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.api = FakeGitHub()
        self.real_git = sync.git
        self.transports = []
        shutil.copytree(self.fixture.root, self.root, dirs_exist_ok=True)
        for name in ('old_upstream', 'new_upstream', 'state', 'stable', 'release'):
            setattr(self, name, copy.deepcopy(getattr(self.fixture, name)))

    def initialize_repository(self):
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Local fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        for name in ('CUSTOM_FEATURES.md', 'custom/config.json',
                     'patches/src/main/kotlin/com/feurstagram/patches/reels/DisableReelsScrollingPatch.kt',
                     'patches/src/main/kotlin/com/feurstagram/patches/personal/PersonalBuildPatch.kt',
                     'patches/src/main/kotlin/com/feurstagram/patches/personal/PermissionRemindersPatch.kt',
                     'extensions/extension/src/main/java/com/feurstagram/extension/personal/PersonalUpdateChecker.java'):
            target = self.root/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('{}' if name.endswith('.json') else 'fixture\n')
        (self.root/'original.txt').write_text('initial upstream\n')
        self.commit('initial')
        (self.root/'original.txt').write_text('recorded upstream\n')
        self.commit('old official release')
        self.old_upstream = self.git('rev-parse', 'HEAD')
        self.git('tag', 'v452-0-0-1-1')
        self.git('switch', '-c', 'official-next')
        (self.root/'original.txt').write_text('new official content\n')
        self.commit('next official release')
        self.new_upstream = self.git('rev-parse', 'HEAD')
        self.git('tag', 'v453-0-0-1-1')
        self.git('switch', 'main')
        (self.root/'personal.txt').write_text('preserve the personal behavior\n')
        self.state = {'schema': 1, 'release_id': 12, 'tag': 'v452-0-0-1-1',
                      'commit': self.old_upstream, 'source_baseline_commit': self.old_upstream}
        (self.root/'custom/upstream-state.json').write_text(json.dumps(self.state))
        self.commit('personal stable source')
        self.stable = self.git('rev-parse', 'HEAD')
        self.git('update-ref', 'refs/remotes/origin/main', self.stable)
        self.release = {'id': 13, 'tag_name': 'v453-0-0-1-1', 'commit': self.new_upstream,
                        'html_url': 'https://github.com/upstream/project/releases/tag/v453-0-0-1-1'}

    def git(self, *args):
        return self.real_git(self.root, *args).stdout.strip()

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-m', message)

    def transport_git(self, root, *args, check=True):
        if args[0] in ('fetch', 'push'):
            self.transports.append(args)
            if args[0] == 'push':
                branch = args[-1].removeprefix('HEAD:refs/heads/')
                self.api.branches[branch] = self.git('rev-parse', 'HEAD')
            elif args[-1].startswith('refs/heads/'):
                branch = args[-1].removeprefix('refs/heads/')
                self.git('update-ref', 'FETCH_HEAD', self.api.branches[branch])
            return subprocess.CompletedProcess(['git', *args], 0, '', '')
        return self.real_git(root, *args, check=check)

    def run_sync(self, release=None, apply=True):
        output = io.StringIO()
        args = ['sync_upstream.py', '--root', str(self.root)] + (['--apply'] if apply else [])
        with patch.object(sync, 'config', return_value=CONFIG), \
             patch.object(sync, 'GitHub', return_value=self.api), \
             patch.object(sync, 'discover', return_value=copy.deepcopy(release or self.release)), \
             patch.object(sync, 'git', side_effect=self.transport_git), \
             patch.object(sys, 'argv', args), redirect_stdout(output):
            sync.main()
        return json.loads(output.getvalue())

    def existing_candidate(self):
        result = sync.prepare_candidate(self.root, 'main', self.release)
        self.api.branches['codex/upstream-13'] = result['candidate_commit']
        self.git('switch', 'main')
        return result

    def test_existing_branch_recovers_missing_draft_and_exact_head_ci(self):
        candidate = self.existing_candidate()
        result = self.run_sync()
        self.assertEqual(len(self.api.pulls), 1, 'An existing branch needs its missing own draft PR')
        self.assertEqual(self.api.pulls[0]['head']['sha'], candidate['candidate_commit'])
        self.assertEqual(self.api.posts('/dispatches'), [{'ref': 'codex/upstream-13'}])
        self.assertEqual(result['candidate_commit'], candidate['candidate_commit'])
        self.assertEqual(self.git('rev-parse', 'main'), self.stable)
        self.assertFalse(any(args[0] == 'push' for args in self.transports))

    def test_existing_open_draft_recovers_only_missing_ci(self):
        candidate = self.existing_candidate()
        self.api.pull('codex/upstream-13', candidate['candidate_commit'])
        self.run_sync()
        self.assertEqual(len(self.api.pulls), 1)
        self.assertFalse(self.api.posts('/pulls'))
        self.assertEqual(self.api.posts('/dispatches'), [{'ref': 'codex/upstream-13'}])

    def test_read_only_pr_mode_runs_ci_once_and_links_to_the_candidate(self):
        candidate = self.existing_candidate()
        for _ in range(2):
            result = sync.recover_pr_and_ci(self.api, CONFIG, candidate, allow_create=False)
            self.assertEqual(result['pull_request_state'], 'comparison')
            self.assertEqual(result['pull_request'], 'https://github.com/owner/personal/compare/main...codex/upstream-13')
        self.assertFalse(self.api.posts('/pulls'))
        self.assertEqual(self.api.posts('/dispatches'), [{'ref': 'codex/upstream-13'}])

    def test_existing_exact_head_run_prevents_duplicate_dispatch(self):
        candidate = self.existing_candidate()
        self.api.pull('codex/upstream-13', candidate['candidate_commit'])
        self.api.runs.append({'head_sha': candidate['candidate_commit'], 'status': 'in_progress'})
        self.run_sync()
        self.run_sync()
        self.assertFalse(self.api.posts('/pulls'))
        self.assertFalse(self.api.posts('/dispatches'))
        self.assertTrue(any('head_sha=' + candidate['candidate_commit'] in route
                            for route, _, _ in self.api.calls), 'Exact SHA must be checked on reruns')

    def test_unrelated_head_run_does_not_suppress_candidate_ci(self):
        candidate = self.existing_candidate()
        self.api.pull('codex/upstream-13', candidate['candidate_commit'])
        self.api.runs.append({'head_sha': self.stable, 'status': 'completed', 'conclusion': 'success'})
        self.run_sync()
        self.assertEqual(self.api.posts('/dispatches'), [{'ref': 'codex/upstream-13'}])

    def test_closed_own_candidate_is_not_reopened_or_dispatched(self):
        candidate = self.existing_candidate()
        self.api.pull('codex/upstream-13', candidate['candidate_commit'], state='closed')
        result = self.run_sync()
        self.assertFalse(self.api.posts('/pulls'))
        self.assertFalse(self.api.posts('/dispatches'))
        self.assertEqual(result.get('pull_request_state'), 'closed')

    def test_foreign_head_cannot_stand_in_for_own_missing_draft(self):
        candidate = self.existing_candidate()
        self.api.pull('codex/upstream-13', candidate['candidate_commit'], repository='fork/personal')
        self.run_sync()
        self.assertEqual(len(self.api.posts('/pulls')), 1)
        self.assertEqual(self.api.pulls[-1]['head']['repo']['full_name'], 'owner/personal')

    def test_partial_pr_failure_recovers_existing_branch_without_push_or_duplicate(self):
        self.api.fail_pr_once = True
        with self.assertRaises(HTTPError):
            self.run_sync()
        candidate_sha = self.api.branches['codex/upstream-13']
        self.git('switch', 'main')
        self.run_sync()
        self.run_sync()
        self.assertEqual(len(self.api.pulls), 1)
        self.assertEqual(self.api.pulls[0]['head']['sha'], candidate_sha)
        self.assertEqual(self.api.posts('/dispatches'), [{'ref': 'codex/upstream-13'}])
        self.assertEqual(sum(args[0] == 'push' for args in self.transports), 1)

    def test_partial_dispatch_failure_recovers_existing_pr_without_duplicate(self):
        self.api.fail_dispatch_once = True
        with self.assertRaises(HTTPError):
            self.run_sync()
        self.git('switch', 'main')
        self.run_sync()
        self.run_sync()
        self.assertEqual(len(self.api.pulls), 1)
        self.assertEqual(len(self.api.posts('/pulls')), 1)
        self.assertEqual(len(self.api.runs), 1)
        self.assertEqual(sum(args[0] == 'push' for args in self.transports), 1)

    def test_moved_processed_tag_creates_blocked_report_without_merge(self):
        self.git('tag', '-f', 'v452-0-0-1-1', self.new_upstream)
        moved = dict(self.release, id=12, tag_name='v452-0-0-1-1')
        try:
            result = self.run_sync(moved)
        except policy.PolicyError as error:
            self.fail('A moved processed tag must create a blocked report before stopping: ' + str(error))
        branch = 'codex/upstream-12-moved-' + self.new_upstream[:8]
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['branch'], branch)
        self.assertEqual(result['original_source_commit'], self.old_upstream)
        self.assertEqual(result['previous_upstream_commit'], self.old_upstream)
        self.assertEqual(result['commit'], self.new_upstream)
        self.assertEqual(self.git('rev-parse', 'main'), self.stable)
        self.assertEqual(self.git('rev-parse', 'HEAD^'), self.stable)
        self.assertEqual((self.root/'original.txt').read_text(), 'recorded upstream\n')
        self.assertEqual((self.root/'personal.txt').read_text(), 'preserve the personal behavior\n')
        self.assertEqual(json.loads((self.root/'custom/upstream-state.json').read_text()), self.state)
        changes = self.git('diff', '--name-only', self.stable, 'HEAD').splitlines()
        self.assertEqual(changes, ['custom/updates/12-moved-' + self.new_upstream[:8] + '.json'])
        self.assertFalse((self.root/'.git/MERGE_HEAD').exists())
        ancestor = self.real_git(self.root, 'merge-base', '--is-ancestor', self.new_upstream, 'HEAD', check=False)
        self.assertEqual(ancestor.returncode, 1)
        self.assertEqual(len(self.api.pulls), 1)
        self.assertIn(self.old_upstream, self.api.pulls[0]['body'])
        self.assertIn(self.new_upstream, self.api.pulls[0]['body'])
        self.assertIn(self.stable, self.api.pulls[0]['body'])
        self.assertTrue(self.api.pulls[0]['draft'])
        with self.assertRaisesRegex(policy.PolicyError, 'Unresolved upstream candidate'):
            policy.check_personal_sources(self.root)
        self.git('switch', 'main')
        self.run_sync(moved)
        self.assertEqual(len(self.api.pulls), 1)
        self.assertEqual(self.api.posts('/dispatches'), [{'ref': branch}])

    def test_dry_run_moved_tag_does_not_change_git_or_create_pr(self):
        moved = dict(self.release, id=12, tag_name='v452-0-0-1-1')
        try:
            result = self.run_sync(moved, apply=False)
        except policy.PolicyError as error:
            self.fail('A dry run must report the moved tag: ' + str(error))
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.stable)
        self.assertFalse(self.api.posts('/pulls'))
        self.assertFalse(self.api.posts('/dispatches'))


if __name__ == '__main__':
    unittest.main()
