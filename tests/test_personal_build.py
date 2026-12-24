"""SDK output parsing and fail-closed candidate preparation regression fixtures."""
import copy
import json
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import ExitStack, redirect_stdout

from scripts.personal import policy
try:
    from scripts.personal import verify_apk, build_candidate
except ImportError:
    verify_apk = build_candidate = None

ROOT = Path(__file__).resolve().parents[1]
TMP = (ROOT / 'build/policy-tests').resolve()
assert TMP.is_relative_to(ROOT.resolve())
TMP.mkdir(parents=True, exist_ok=True)
CONFIG = policy.config()
BADGING = """package: name='com.instagram.android.feurstagram' versionCode='385611396' versionName='451.0.0.20.80-personal.2.0.0' platformBuildVersionName='16'
sdkVersion:'24'
targetSdkVersion:'36'
application-label:'Feurstagram'
"""
XML = """N: android=http://schemas.android.com/apk/res/android (line=1)
  E: manifest (line=1)
    A: android:versionCode(0x0101021b)=(type 0x10)0x16fcf264
    E: application (line=4)
      E: meta-data (line=5)
        A: android:name(0x01010003)=\"feur.personal.repository\" (Raw: \"feur.personal.repository\")
        A: android:value(0x01010024)=\"jademinrabbit09/FeurStagram---freind-s-reel-is-available\" (Raw: \"jademinrabbit09/FeurStagram---freind-s-reel-is-available\")
      E: meta-data (line=6)
        A: android:name(0x01010003)=\"feur.personal.sourceCommit\" (Raw: \"feur.personal.sourceCommit\")
        A: android:value(0x01010024)=\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\" (Raw: \"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\")
      E: activity (line=7)
        E: meta-data (line=8)
          A: android:name(0x01010003)=\"feur.personal.repository\" (Raw: \"feur.personal.repository\")
          A: android:value(0x01010024)=\"activity value must not replace application value\" (Raw: \"activity value must not replace application value\")
"""
SIGNING = """Verifies
Verified using v1 scheme (JAR signing): true
Verified using v2 scheme (APK Signature Scheme v2): true
Verified using v3 scheme (APK Signature Scheme v3): false
Verified using v3.1 scheme (APK Signature Scheme v3.1): false
Verified using v4 scheme (APK Signature Scheme v4): false
Verified for SourceStamp: false
Number of signers: 1
Signer #1 certificate DN: CN=Morphe
Signer #1 certificate SHA-256 digest: 301f3f08b064fc151841e701bfc49c5b2855cefe69b71143c0b8e1d6fc269e54
Signer #1 certificate SHA-1 digest: 0123456789012345678901234567890123456789
Signer #1 certificate MD5 digest: 01234567890123456789012345678901
"""


class ApkOutputTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(verify_apk, 'APK verifier implementation missing')

    def test_sdk_badging_retains_exact_package_and_versions(self):
        self.assertEqual(verify_apk.parse_badging(BADGING), {
            'package': CONFIG['package_name'], 'versionCode': 385611396,
            'versionName': '451.0.0.20.80-personal.2.0.0', 'isSplit': False})

    def test_missing_ambiguous_and_non_integer_package_badging_fails(self):
        for text in ['', BADGING + BADGING, BADGING.replace("385611396", "invalid")]:
            with self.subTest(text=text), self.assertRaises(policy.PolicyError):
                verify_apk.parse_badging(text)

    def test_only_application_string_metadata_is_authoritative(self):
        self.assertEqual(verify_apk.parse_manifest_markers(XML), {
            'feur.personal.repository': CONFIG['repository'],
            'feur.personal.sourceCommit': 'a' * 40})

    def test_aapt2_full_namespace_uri_preserves_personal_markers(self):
        full_uri = XML.replace('A: android:', 'A: http://schemas.android.com/apk/res/android:')
        self.assertEqual(verify_apk.parse_manifest_markers(full_uri),
                         verify_apk.parse_manifest_markers(XML))

    def test_duplicate_non_string_and_incomplete_personal_metadata_fail(self):
        duplicate = XML.replace('feur.personal.sourceCommit', 'feur.personal.repository')
        wrong_type = XML.replace('"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" (Raw: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")', '(type 0x10)0x1')
        incomplete = XML.replace('        A: android:value(0x01010024)="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" (Raw: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")', '')
        for text in [duplicate, wrong_type, incomplete]:
            with self.subTest(text=text), self.assertRaises(policy.PolicyError):
                verify_apk.parse_manifest_markers(text)

    def test_exact_one_sdk_v2_signer_required(self):
        self.assertEqual(verify_apk.parse_signer_output(SIGNING, CONFIG['signer_sha256']), CONFIG['signer_sha256'])
        for text in ['', SIGNING.replace('v2): true', 'v2): false'),
                     SIGNING + 'Signer #2 certificate SHA-256 digest: ' + 'b' * 64 + '\n',
                     SIGNING.replace('Number of signers: 1', 'Number of signers: 2'),
                     SIGNING.replace(CONFIG['signer_sha256'], 'b' * 64)]:
            with self.subTest(text=text), self.assertRaises(policy.PolicyError):
                verify_apk.parse_signer_output(text, CONFIG['signer_sha256'])

    def test_public_signature_verifier_rejects_signed_split_archives(self):
        with tempfile.TemporaryDirectory(dir=TMP) as folder:
            apk = Path(folder) / 'split.apk'; apk.write_bytes(b'SDK boundary APK fixture')
            cases = [(BADGING.replace(" platformBuildVersionName", " split='config.en' platformBuildVersionName"), XML),
                     (BADGING, XML.replace('    E: application', '    E: uses-split (line=3)\n    E: application'))]
            for badging, xml in cases:
                with self.subTest(badging=badging, xml=xml), \
                     patch('scripts.personal.verify_apk.sdk_tools', return_value={'aapt2': 'aapt2', 'apksigner': 'apksigner.jar'}), \
                     patch('scripts.personal.common.java_tool', return_value='java'), \
                     patch('scripts.personal.common.run', side_effect=[badging, xml, SIGNING]):
                    with self.assertRaises(policy.PolicyError):
                        verify_apk.inspect_apk(apk)


class CandidateGuardTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(build_candidate, 'candidate preparation implementation missing')
        self.meta = {'package': 'com.instagram.android', 'versionCode': 385611395,
                     'versionName': '451.0.0.20.80', 'markers': {}, 'isSplit': False}
        self.state = {'schema': 1, 'tag': 'v451-0-0-20-80', 'commit': 'b' * 40}

    def test_valid_original_base_and_monotonic_version_code(self):
        build_candidate.validate_input(self.meta, self.state, CONFIG, 385611397, 385611396, 'full')

    def test_mismatched_personalized_split_or_non_increasing_base_fails(self):
        edits = [('versionName', '450.0.0.50.77'), ('versionName', '451.0.0.20.80-personal.2.0.0'),
                 ('markers', {'feur.personal.repository': CONFIG['repository']}), ('isSplit', True),
                 ('usesSplits', True), ('package', 'another.app')]
        for field, value in edits:
            meta = copy.deepcopy(self.meta); meta[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(policy.PolicyError):
                build_candidate.validate_input(meta, self.state, CONFIG, 385611397, 385611396, 'full')
        for code in [385611395, 385611396, 2100000001, True]:
            with self.subTest(code=code), self.assertRaises(policy.PolicyError):
                build_candidate.validate_input(self.meta, self.state, CONFIG, code, 385611396, 'full')

    def test_overlay_accepts_only_official_matching_clone_asset_digest(self):
        release = {'id': 123, 'tag_name': self.state['tag'], 'draft': False, 'prerelease': False,
                   'assets': [{'name': 'feurstagram-clone.apk', 'size': 5, 'digest': 'sha256:' + 'c' * 64,
                               'browser_download_url': 'https://github.com/' + CONFIG['upstream_repository'] + '/releases/download/' + self.state['tag'] + '/feurstagram-clone.apk'}]}
        url = release['assets'][0]['browser_download_url']
        self.assertEqual(build_candidate.verify_official_input(release, self.state, CONFIG, 'c' * 64, url, 5)['name'], 'feurstagram-clone.apk')
        for key, value in [('digest', None), ('digest', 'sha256:' + 'd' * 64), ('size', 6),
                           ('browser_download_url', url.replace(CONFIG['upstream_repository'], CONFIG['repository']))]:
            broken = copy.deepcopy(release); broken['assets'][0][key] = value
            with self.subTest(key=key), self.assertRaises(policy.PolicyError):
                build_candidate.verify_official_input(broken, self.state, CONFIG, 'c' * 64, url, 5)
        with self.assertRaises(policy.PolicyError):
            build_candidate.validate_input(self.meta, self.state, CONFIG, 385611397, 385611396, 'upstream-clone')

    def test_output_must_be_fresh_and_below_personal_local(self):
        with tempfile.TemporaryDirectory(dir=TMP) as folder:
            root = Path(folder)
            local = root / '.personal-local'; local.mkdir()
            out = local / 'candidate'; out.mkdir()
            build_candidate.validate_output(out, root)
            (out / 'do-not-delete.apk').write_bytes(b'stable')
            with self.assertRaises(policy.PolicyError):
                build_candidate.validate_output(out, root)
            self.assertEqual((out / 'do-not-delete.apk').read_bytes(), b'stable')
            with self.assertRaises(policy.PolicyError):
                build_candidate.validate_output(root / 'elsewhere', root)

    def test_dex_receipt_requires_every_actual_hook(self):
        text = 'reelsPager=true\nreelsRefresh=true\nresponseFiltering=true\npermissionReminders=true\nupstreamNetwork=2\nupstreamFilter=1\npersonalUpdater=true\npersonalCalls=3\n'
        self.assertEqual(build_candidate.parse_dex_report(text)['upstreamNetwork'], 2)
        for broken in [text.replace('reelsPager=true', 'reelsPager=false'),
                       text.replace('responseFiltering=true', 'responseFiltering=false'),
                       text.replace('permissionReminders=true\n', ''),
                       text.replace('upstreamFilter=1', 'upstreamFilter=0'),
                       text.replace('personalCalls=3', 'personalCalls=2'), text + 'reelsPager=true\n']:
            with self.subTest(text=broken), self.assertRaises(policy.PolicyError):
                build_candidate.parse_dex_report(broken)


class CandidatePipelineTests(unittest.TestCase):
    def test_overlay_evidence_is_accepted_by_the_publication_validator(self):
        self.run_candidate_case('upstream-clone')

    def test_full_build_applies_every_compiled_default_and_clone(self):
        self.run_candidate_case('full')

    def test_failed_native_patch_never_produces_a_signed_candidate_receipt(self):
        self.run_candidate_case('full', fail_patch=True)

    def test_old_bundle_cannot_be_reused_after_a_no_output_gradle_run(self):
        with tempfile.TemporaryDirectory(dir=TMP) as folder:
            root = Path(folder); libs = root / 'custom/public-build/build/libs'; libs.mkdir(parents=True)
            (libs / 'stale.mpp').write_bytes(b'previous source bundle')
            os.utime(libs / 'stale.mpp', (1, 1))
            with patch('scripts.personal.build_candidate.ROOT', root), patch('scripts.personal.build_candidate.run', return_value='no bundle created'), patch('scripts.personal.fetch_tools.fetch'), patch('scripts.personal.fetch_tools.fetch_library'):
                with self.assertRaises(policy.PolicyError):
                    build_candidate.build_bundle({})

    def run_candidate_case(self, mode, fail_patch=False):
        # SDK/Gradle boundaries are slow and external. The real pipeline still
        # writes receipts and applies the real publication policy to their bytes.
        self.assertIsNotNone(build_candidate)
        from scripts.personal import evidence
        local = (ROOT / '.personal-local').resolve()
        assert local.is_relative_to(ROOT.resolve())
        local.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=local) as folder, ExitStack() as mocks:
            temp = Path(folder); out = temp / 'candidate'
            source = 'a' * 40
            state = json.loads((ROOT / 'custom/upstream-state.json').read_text())
            base = '.'.join(state['tag'][1:].split('-')[:5])
            apk = temp / 'official-clone.apk'; apk.write_bytes(b'official APK')
            key = temp / 'existing.bks'; key.write_bytes(b'existing key boundary')
            bundle = temp / 'fresh.mpp'; bundle.write_bytes(b'fresh compiled bundle')
            cli = temp / 'cli.jar'; cli.write_bytes(b'pinned CLI boundary')
            official_url = f"https://github.com/{CONFIG['upstream_repository']}/releases/download/{state['tag']}/feurstagram-clone.apk"
            release = {'id': state['release_id'], 'tag_name': state['tag'], 'draft': False, 'prerelease': False,
                       'assets': [{'name': 'feurstagram-clone.apk', 'size': apk.stat().st_size,
                                   'digest': 'sha256:' + policy.sha256(apk), 'browser_download_url': official_url}]}
            args = SimpleNamespace(input=apk, input_sha256=policy.sha256(apk), input_provenance=official_url,
                                   version_code=385611397, keystore=key, key_alias='Morphe', cli=cli, out=out,
                                   mode=mode, sdk=None, java_home=None)
            input_package = CONFIG['package_name'] if mode == 'upstream-clone' else 'com.instagram.android'
            meta = {'package': input_package, 'versionName': base, 'versionCode': 385611395,
                    'markers': {}, 'isSplit': False}
            inventory = {'schema': 1, 'sourceCommit': source, 'sourceDirty': False,
                         'mppSha256': policy.sha256(bundle), 'personalExtension': True,
                         'patches': [{'name': name, 'default': True, 'packages': ['com.instagram.android', CONFIG['package_name']]}
                                     for name in CONFIG['required_personal_patches'] + CONFIG['required_upstream_patches']]}

            def inspect_fake(apk_path, sdk=None, java_home=None, verify_signature=True):
                if not verify_signature:
                    return copy.deepcopy(meta)
                return {'package': CONFIG['package_name'], 'versionCode': 385611397,
                        'versionName': base + '-personal.2.0.0', 'signerSha256': CONFIG['signer_sha256'],
                        'markers': {'feur.personal.repository': CONFIG['repository'],
                                    'feur.personal.patchVersion': '2.0.0', 'feur.personal.sourceCommit': source,
                                    'feur.personal.upstreamTag': state['tag'], 'feur.personal.upstreamCommit': state['commit'],
                                    'feur.personal.features': ','.join(CONFIG['required_features'])}}

            def inventory_fake(mpp, cli_path, receipt, java_home=None):
                Path(receipt).write_text(json.dumps(inventory))
                return copy.deepcopy(inventory)

            def run_fake(command, cwd=None, env=None):
                if command[0] == 'git':
                    return state['commit'] if command[1] == 'rev-parse' else ''
                if 'patch' in command:
                    names = [command[index + 1] for index, arg in enumerate(command[:-1]) if arg == '-e']
                    if mode == 'upstream-clone':
                        self.assertEqual(names, ['Disable Reels scrolling', 'Personal update safety', 'Personal build identity', 'Hide permission reminders'])
                        self.assertIn('--exclusive', command)
                    else:
                        self.assertEqual(names, ['Clone'])
                        self.assertNotIn('--exclusive', command)
                        self.assertIn('packageName=com.instagram.android.feurstagram', command)
                        names = [item['name'] for item in inventory['patches']] + ['Clone']
                    self.assertIn('--unsigned', command)
                    self.assertNotIn('--continue-on-error', command)
                    self.assertNotIn('-f', command)
                    self.assertEqual(env['FEUR_PERSONAL_VERSION_CODE'], '385611397')
                    (out / 'unsigned.apk').write_bytes(b'unsigned APK')
                    report = {'packageName': input_package, 'packageVersion': base,
                              'appliedPatches': [{'name': name} for name in names],
                              'failedPatches': [{'name': 'Disable Reels scrolling'}] if fail_patch else [],
                              'patchingSteps': [{'step': step, 'success': True} for step in ('PATCHING', 'REBUILDING')]}
                    (out / 'patch-report.json').write_text(json.dumps(report))
                elif 'sign' in command:
                    self.assertIn('org.bouncycastle.jce.provider.BouncyCastleProvider', command)
                    self.assertIn('env:PERSONAL_KEYSTORE_PASSWORD', command)
                    self.assertIn('env:PERSONAL_KEY_PASSWORD', command)
                    self.assertNotIn('secret-value', command)
                    (out / CONFIG['apk_asset']).write_bytes(b'signed APK')
                elif 'zipalign' in str(command[0]) and '-c' not in command:
                    (out / 'aligned.apk').write_bytes(b'aligned APK')
                return 'actual external tool boundary fixture'

            def dex_fake(apk_path, cli_path, receipt, commit, java_home=None):
                result = {'schema': 1, 'sourceCommit': commit, 'apkSha256': policy.sha256(apk_path),
                          'reelsPager': True, 'reelsRefresh': True, 'responseFiltering': True, 'permissionReminders': True, 'upstreamNetwork': 2,
                          'upstreamFilter': 1, 'personalUpdater': True, 'personalCalls': 3}
                Path(receipt).write_text(json.dumps(result))
                return result

            for module, name, replacement in [('scripts.personal.build_candidate', 'inspect_apk', inspect_fake),
                    ('scripts.personal.build_candidate', 'sdk_tools', lambda sdk: {'apksigner': Path('sdk/apksigner.jar'), 'zipalign': 'zipalign'}),
                    ('scripts.personal.build_candidate', 'check_cli', lambda path: path),
                    ('scripts.personal.build_candidate', 'java_tool', lambda *args: 'java'),
                    ('scripts.personal.build_candidate', 'source_dirty', lambda: False),
                    ('scripts.personal.build_candidate', 'git_head', lambda: source),
                    ('scripts.personal.build_candidate', 'run', run_fake),
                    ('scripts.personal.build_candidate', 'build_bundle', lambda *args: (bundle, 'Gradle fixture output')),
                    ('scripts.personal.build_candidate', 'prepare_overlay', lambda *args, **kwargs: apk),
                    ('scripts.personal.build_candidate', 'verify_preserved_overlay', lambda *args: None),
                    ('scripts.personal.verify_source', 'inspect_bundle', inventory_fake),
                    ('scripts.personal.build_candidate', 'inspect_dex', dex_fake),
                    ('scripts.personal.promotion', 'published_floor', lambda *args: 385611396)]:
                mocks.enter_context(patch(module + '.' + name, replacement))
            mocks.enter_context(patch.dict('os.environ', {'PERSONAL_KEYSTORE_PASSWORD': 'secret-value', 'PERSONAL_KEY_PASSWORD': 'secret-value'}))
            api = SimpleNamespace(request=lambda route: release)
            if fail_patch:
                with self.assertRaises(policy.PolicyError):
                    build_candidate.prepare_candidate(args, api)
                self.assertFalse((out / CONFIG['apk_asset']).exists())
                self.assertFalse((out / 'personal-release.json').exists())
                self.assertEqual(key.read_bytes(), b'existing key boundary')
                return
            with redirect_stdout(io.StringIO()):
                manifest = build_candidate.prepare_candidate(args, api)
            checked, linked = evidence.validate_evidence(out)
            self.assertEqual(checked['apk']['sha256'], policy.sha256(out / CONFIG['apk_asset']))
            self.assertEqual(linked['sourceCommit'], source)
            self.assertEqual(manifest['checks'], {'sourceCi': False, 'patches': True, 'dex': True, 'device': False})
            device = json.loads((out / 'device-attestation.json').read_text())
            self.assertEqual(device['results'], dict.fromkeys(policy.DEVICE_CHECKS, None))


if __name__ == '__main__':
    unittest.main()
