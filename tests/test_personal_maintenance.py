"""Maintenance safety tests: real Git merges and byte-bound release policy."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

try:
    from scripts.personal import policy
    from scripts.personal.sync_upstream import prepare_candidate, classify_release
except ImportError:
    policy = None
    prepare_candidate = classify_release = None

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'custom/config.json').read_text())
TMP_ROOT = (ROOT / 'build/policy-tests').resolve()
assert TMP_ROOT.is_relative_to(ROOT.resolve())
TMP_ROOT.mkdir(parents=True, exist_ok=True)
SHA = 'a' * 40
UPSTREAM_SHA = 'b' * 40


def manifest():
    return {
        'schema': 1, 'repository': CONFIG['repository'],
        'tag': 'personal-v451-0-0-20-80-r385611396', 'channel': 'stable',
        'apk': {'name': CONFIG['apk_asset'], 'sha256': hashlib.sha256(b'APK').hexdigest(),
                'size': 3, 'package': CONFIG['package_name'], 'versionCode': 385611396,
                'versionName': '451.0.0.20.80-personal.2.0.0'},
        'signerSha256': CONFIG['signer_sha256'], 'customPatchVersion': CONFIG['patch_version'],
        'upstream': {'repository': CONFIG['upstream_repository'], 'tag': 'v451-0-0-20-80',
                     'commit': UPSTREAM_SHA}, 'sourceCommit': SHA,
        'features': CONFIG['required_features'][:],
        'checks': dict.fromkeys(['sourceCi', 'patches', 'dex', 'device'], True),
    }


def report(names=None):
    return {'packageName': 'com.instagram.android', 'packageVersion': '451.0.0.20.80',
            'appliedPatches': [{'name': n} for n in (names if names is not None else CONFIG['required_personal_patches'] + CONFIG['required_upstream_patches'] + ['Clone'])],
            'failedPatches': [],
            'patchingSteps': [{'step': s, 'success': True} for s in ['PATCHING', 'REBUILDING', 'SIGNING']]}


class ReleasePolicyTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(policy, 'release safety implementation missing')

    def test_valid_personal_manifest(self):
        policy.validate_manifest(manifest(), CONFIG)

    def test_wrong_repository_package_signer_version_and_marker_fail(self):
        edits = [(['repository'], CONFIG['upstream_repository']), (['apk', 'package'], 'com.instagram.android'),
                 (['signerSha256'], 'c'*64), (['apk', 'versionCode'], 385611395),
                 (['apk', 'versionCode'], True), (['features'], []), (['customPatchVersion'], ''),
                 (['sourceCommit'], 'main'), (['upstream', 'commit'], 'HEAD'),
                 (['tag'], 'v451-0-0-20-80'), (['channel'], 'candidate'), (['schema'], True)]
        for keys, value in edits:
            with self.subTest(keys=keys):
                m = manifest()
                target = m
                for key in keys[:-1]:
                    target = target[key]
                target[keys[-1]] = value
                with self.assertRaises(policy.PolicyError):
                    policy.validate_manifest(m, CONFIG)

    def test_missing_or_non_boolean_verification_never_passes(self):
        for name in ['sourceCi', 'patches', 'dex', 'device']:
            for value in [False, None, 'true', 1]:
                with self.subTest(check=name, value=value):
                    m = manifest()
                    m['checks'][name] = value
                    with self.assertRaises(policy.PolicyError):
                        policy.validate_manifest(m, CONFIG)

    def test_zero_duplicate_missing_failed_patch_and_failed_stage_rejected(self):
        bad = []
        r = report(); r['appliedPatches'] = []; bad.append(r)
        r = report(); r['appliedPatches'].pop(); bad.append(r)
        r = report(); r['appliedPatches'].append(r['appliedPatches'][0]); bad.append(r)
        r = report(); r['failedPatches'] = [{'name': 'Feed item filtering'}]; bad.append(r)
        r = report(); r['patchingSteps'][-1]['success'] = False; bad.append(r)
        r = report(); r['appliedPatches'].append({'name': 'Debug bridge'}); bad.append(r)
        for r in bad:
            with self.subTest(report=r):
                with self.assertRaises(policy.PolicyError):
                    policy.validate_patch_report(r, CONFIG, 'com.instagram.android', '451.0.0.20.80')

    def test_valid_report_without_top_level_success(self):
        policy.validate_patch_report(report(), CONFIG, 'com.instagram.android', '451.0.0.20.80')

    def test_wrong_input_identity_rejected(self):
        with self.assertRaises(policy.PolicyError):
            policy.validate_patch_report(report(), CONFIG, CONFIG['package_name'], '450.0.0.50.77')

    def test_exact_download_url_only(self):
        m = manifest()
        valid = 'https://github.com/' + m['repository'] + '/releases/download/' + m['tag'] + '/' + m['apk']['name']
        policy.validate_asset_url(valid, m, m['apk']['name'])
        for url in [valid.replace(m['repository'], CONFIG['upstream_repository']), valid + '?token=1',
                    valid.replace('https:', 'http:'), valid.replace('github.com/', 'github.com.evil/'),
                    valid + '/anything', valid.replace(m['apk']['name'], '../upstream.apk')]:
            with self.subTest(url=url), self.assertRaises(policy.PolicyError):
                policy.validate_asset_url(url, m, m['apk']['name'])

    def test_downloaded_file_bound_to_sha_and_size(self):
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as tmp:
            apk = Path(tmp)/'candidate.apk'; apk.write_bytes(b'APK')
            policy.verify_file(apk, manifest()['apk'])
            apk.write_bytes(b'BAD')
            with self.assertRaises(policy.PolicyError):
                policy.verify_file(apk, manifest()['apk'])

    def test_manual_device_receipt_exact_bytes_commit_and_all_checks(self):
        m = manifest()
        receipt = {'schema': 1, 'apkSha256': m['apk']['sha256'], 'sourceCommit': SHA,
                   'package': CONFIG['package_name'], 'versionCode': m['apk']['versionCode'],
                   'tester': 'owner', 'testedAt': '2026-10-14T00:00:00+09:00',
                   'device': 'real Android phone',
                   'results': dict.fromkeys(policy.DEVICE_CHECKS, True)}
        policy.validate_device_receipt(receipt, m)
        missing = copy.deepcopy(receipt)
        missing['results'].pop('permission_reminders', None)
        with self.assertRaises(policy.PolicyError):
            policy.validate_device_receipt(missing, m)
        for key, value in [('apkSha256', 'c'*64), ('sourceCommit', 'd'*40), ('tester', ''),
                           ('testedAt', ''), ('device', 'emulator'), ('versionCode', 385611397)]:
            broken = copy.deepcopy(receipt); broken[key] = value
            with self.subTest(key=key), self.assertRaises(policy.PolicyError):
                policy.validate_device_receipt(broken, m)
        broken = copy.deepcopy(receipt); broken['results']['dm_swipe_up'] = 'pass'
        with self.assertRaises(policy.PolicyError):
            policy.validate_device_receipt(broken, m)

    def test_same_package_cert_version_marker_archive_identity(self):
        m = manifest()
        meta = {'package': m['apk']['package'], 'versionCode': m['apk']['versionCode'],
                'versionName': m['apk']['versionName'], 'signerSha256': m['signerSha256'],
                'markers': policy.expected_markers(m)}
        policy.validate_apk_identity(meta, m)
        for key, val in [('package','com.instagram.android'), ('signerSha256','c'*64),
                         ('versionName','450.0.0.50.77'), ('versionCode',385611395), ('markers',{})]:
            broken = copy.deepcopy(meta); broken[key] = val
            with self.subTest(key=key), self.assertRaises(policy.PolicyError):
                policy.validate_apk_identity(broken, m)
        meta['markers']['feur.personal.unexpected']='wrong build'
        with self.assertRaises(policy.PolicyError): policy.validate_apk_identity(meta,m)


class GitSynchronizationTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(prepare_candidate, 'safe Git synchronization missing')
        self.tmp = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git('init', '-b', 'main')
        self.git('config','user.name','Test'); self.git('config','user.email','test@example.invalid')
        (self.root/'original.txt').write_text('base\n')
        self.commit('base')
        self.base = self.git('rev-parse','HEAD')
        self.git('switch','-c','upstream-release')
        (self.root/'original.txt').write_text('upstream improvement\n')
        self.commit('upstream')
        self.upstream = self.git('rev-parse','HEAD')
        self.git('tag','v452-0-0-1-1')
        self.git('switch','main')
        (self.root/'custom.txt').write_text('keep personal patch\n')
        self.commit('personal')
        self.stable = self.git('rev-parse','HEAD')
        self.release = {'id': 12, 'tag_name': 'v452-0-0-1-1', 'commit': self.upstream,
                        'html_url': 'https://github.com/jean-voila/FeurStagram/releases/tag/v452-0-0-1-1'}

    def git(self,*args):
        return subprocess.check_output(['git',*args],cwd=self.root,text=True,stderr=subprocess.DEVNULL).strip()

    def commit(self, message):
        self.git('add','.'); self.git('commit','-m',message)

    def test_three_way_candidate_keeps_custom_and_stable_branch(self):
        result = prepare_candidate(self.root, 'main', self.release)
        self.assertEqual(result['status'], 'merged')
        self.assertEqual(self.git('rev-parse','main'), self.stable)
        self.assertEqual((self.root/'custom.txt').read_text(),'keep personal patch\n')
        self.assertEqual((self.root/'original.txt').read_text(),'upstream improvement\n')
        self.assertEqual(self.git('merge-base', 'HEAD', self.upstream),self.upstream)
        state = json.loads((self.root/'custom/upstream-state.json').read_text())
        self.assertEqual(state['commit'],self.upstream)

    def test_conflict_aborts_merge_and_commits_only_report(self):
        (self.root/'original.txt').write_text('personal behavior\n'); self.commit('conflicting personal edit')
        stable = self.git('rev-parse','HEAD')
        result = prepare_candidate(self.root,'main',self.release)
        self.assertEqual(result['status'],'conflict')
        self.assertIn('original.txt',result['conflicts'])
        self.assertEqual(self.git('rev-parse','main'),stable)
        self.assertEqual((self.root/'original.txt').read_text(),'personal behavior\n')
        self.assertEqual((self.root/'custom.txt').read_text(),'keep personal patch\n')
        changed = self.git('diff','--name-only',stable,'HEAD').splitlines()
        self.assertTrue(changed and all(x.startswith('custom/updates/') for x in changed))
        self.assertFalse((self.root/'.git/MERGE_HEAD').exists())

    def test_duplicate_release_and_moved_tag(self):
        state = {'release_id':12,'tag':self.release['tag_name'],'commit':self.upstream}
        self.assertEqual(classify_release(state,self.release),'already-processed')
        moved = dict(self.release,commit='c'*40)
        with self.assertRaises(policy.PolicyError):
            classify_release(state,moved)

    def test_dirty_worktree_rejected_without_wiping_edit(self):
        (self.root/'custom.txt').write_text('unsaved user edit\n')
        with self.assertRaises(policy.PolicyError):
            prepare_candidate(self.root,'main',self.release)
        self.assertEqual((self.root/'custom.txt').read_text(),'unsaved user edit\n')
        self.assertEqual(self.git('branch','--show-current'),'main')

    def test_bad_tag_and_sha_never_reach_git_as_options(self):
        for edit in [{'tag_name':'--upload-pack=evil'}, {'id':True}, {'commit':'HEAD;anything'}]:
            with self.subTest(edit=edit), self.assertRaises(policy.PolicyError):
                prepare_candidate(self.root,'main',dict(self.release,**edit))


if __name__ == '__main__':
    unittest.main()
