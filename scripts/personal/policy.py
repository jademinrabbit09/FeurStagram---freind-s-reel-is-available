"""Fail-closed policy shared by local candidate preparation and publication."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SHA40 = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')
TAG = re.compile(r'v[0-9]+(?:-[0-9]+){4}(?:-[0-9]+)?')
SEMVER = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
DEVICE_CHECKS = ('dm_video', 'dm_audio', 'dm_swipe_up', 'dm_swipe_down', 'dm_return',
                 'separate_dm_reel', 'playback_end', 'stories', 'notes', 'account_search',
                 'profile', 'notifications', 'reels_tab_block', 'explore_block', 'ads_block',
                 'permission_reminders')


class PolicyError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise PolicyError(message)


def config():
    return json.loads((ROOT / 'custom/config.json').read_text(encoding='utf-8'))


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def validate_manifest(m, c, minimum_version_code=None):
    try:
        require(type(m['schema']) is int and m['schema'] == 1, 'Unsupported manifest schema')
        require(m['repository'] == c['repository'], 'Wrong release repository')
        require(m['channel'] == 'stable', 'Only verified stable releases can update')
        a = m['apk']
        require(a['name'] == c['apk_asset'], 'Wrong APK asset')
        require(a['package'] == c['package_name'], 'Wrong clone package')
        floor = c['installed_version_code_floor']
        if minimum_version_code is not None:
            floor = max(floor, minimum_version_code)
        require(type(a['versionCode']) is int and floor < a['versionCode'] <= 2_100_000_000,
                'versionCode must increase and remain in Android range')
        require(type(a['size']) is int and a['size'] > 0, 'Missing APK length')
        require(isinstance(a['sha256'], str) and SHA256.fullmatch(a['sha256']), 'Invalid APK SHA256')
        require(m['signerSha256'] == c['signer_sha256'], 'Signing certificate changed')
        require(m['customPatchVersion'] == c['patch_version'] and SEMVER.fullmatch(m['customPatchVersion']),
                'Manifest does not describe this personal patch version')
        require(re.fullmatch(r'[0-9]+(?:\.[0-9]+){4}-personal\.' + re.escape(m['customPatchVersion']), a['versionName']),
                'Missing personal/base versionName')
        u = m['upstream']
        require(u['repository'] == c['upstream_repository'], 'Wrong upstream repository')
        require(isinstance(u['tag'], str) and TAG.fullmatch(u['tag']), 'Invalid upstream tag')
        require(isinstance(u['commit'], str) and SHA40.fullmatch(u['commit']), 'Unpinned upstream commit')
        require(isinstance(m['sourceCommit'], str) and SHA40.fullmatch(m['sourceCommit']), 'Unpinned source commit')
        require(m['tag'] == f"personal-{u['tag']}-r{a['versionCode']}", 'Release tag/version mismatch')
        require(isinstance(m['features'], list) and set(c['required_features']).issubset(m['features']),
                'A mandatory personal feature is missing')
        require(len(m['features']) == len(set(m['features'])), 'Duplicate feature identifiers')
        for check in ('sourceCi', 'patches', 'dex', 'device'):
            require(m['checks'].get(check) is True, f'Unverified gate: {check}')
    except (KeyError, TypeError, AttributeError) as error:
        raise PolicyError(f'Malformed personal release manifest: {error}') from error


def validate_asset_url(url, m, name):
    expected = f"https://github.com/{m['repository']}/releases/download/{m['tag']}/{name}"
    require(url == expected, 'Asset URL is outside the exact personal release')


def verify_file(path, asset):
    require(Path(path).is_file(), 'Release asset is missing')
    require(Path(path).stat().st_size == asset['size'], 'APK size mismatch')
    require(sha256(path) == asset['sha256'], 'APK SHA256 mismatch')


def validate_patch_report(r, c, input_package, input_version, mode='full', required_defaults=(), cli_signing=True):
    try:
        require(r['packageName'] == input_package and r['packageVersion'] == input_version,
                'Patching report is for another input APK')
        counts = Counter(x['name'] for x in r['appliedPatches'])
        required = list(c['required_personal_patches'])
        if mode == 'full':
            required += list(c['required_upstream_patches']) + list(required_defaults)
            if input_package == 'com.instagram.android':
                required += ['Clone']
        for name in set(required):
            require(counts[name] == 1, f'Mandatory patch not applied exactly once: {name}')
        require(not r.get('failedPatches'), 'One or more patches failed')
        require(not counts['Debug bridge'], 'Development bridge may not ship')
        # CLI can omit top-level success: actual stages, names and failures are authoritative.
        stages = r['patchingSteps']
        for name in (('PATCHING', 'REBUILDING', 'SIGNING') if cli_signing else ('PATCHING', 'REBUILDING')):
            matches = [x for x in stages if x.get('step') == name]
            require(len(matches) == 1 and matches[0].get('success') is True, f'Failed/missing APK stage: {name}')
    except (KeyError, TypeError) as error:
        raise PolicyError(f'Malformed patching report: {error}') from error


def expected_markers(m):
    return {'feur.personal.repository': m['repository'], 'feur.personal.patchVersion': m['customPatchVersion'],
            'feur.personal.sourceCommit': m['sourceCommit'], 'feur.personal.upstreamTag': m['upstream']['tag'],
            'feur.personal.upstreamCommit': m['upstream']['commit'],
            'feur.personal.features': ','.join(m['features'])}


def validate_apk_contents(meta, m):
    require(not meta.get('isSplit') and not meta.get('usesSplits'), 'Unexpected split archive')
    for key in ('package', 'versionCode', 'versionName'):
        require(meta.get(key) == m['apk'][key], f'Archive {key} mismatch')
    expected = expected_markers(m)
    require(set(meta.get('markers',{}))==set(expected), 'Archive personal metadata set differs from release identity')
    for key, value in expected.items():
        require(meta.get('markers', {}).get(key) == value, f'Missing/wrong APK marker: {key}')


def validate_apk_identity(meta, m):
    validate_apk_contents(meta, m)
    require(bool(m['signerSha256']) and meta.get('signerSha256') == m['signerSha256'],
            'Archive signer is incompatible')


def device_receipt_template(m):
    return {'schema': 1, 'apkSha256': m['apk']['sha256'], 'sourceCommit': m['sourceCommit'],
            'package': m['apk']['package'], 'versionCode': m['apk']['versionCode'], 'tester': '',
            'testedAt': '', 'device': '', 'results': dict.fromkeys(DEVICE_CHECKS, None)}


def validate_device_receipt(receipt, m):
    try:
        require(type(receipt['schema']) is int and receipt['schema'] == 1, 'Bad device receipt schema')
        for key, value in [('apkSha256', m['apk']['sha256']), ('sourceCommit', m['sourceCommit']),
                           ('package', m['apk']['package']), ('versionCode', m['apk']['versionCode'])]:
            require(type(receipt[key]) is type(value) and receipt[key] == value,
                    f'Device receipt belongs to another build: {key}')
        require(isinstance(receipt['tester'], str) and receipt['tester'].strip(), 'Human tester is required')
        require(isinstance(receipt['device'], str) and receipt['device'].strip()
                and 'emulator' not in receipt['device'].lower(), 'Real device identification is required')
        stamp = datetime.fromisoformat(receipt['testedAt'])
        require(stamp.tzinfo is not None and stamp <= datetime.now(timezone.utc) + timedelta(minutes=10),
                'Device test timestamp must include timezone and not be in the future')
        for check in DEVICE_CHECKS:
            require(receipt['results'].get(check) is True, f'Manual device verification incomplete: {check}')
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        if isinstance(error, PolicyError):
            raise
        raise PolicyError(f'Malformed device receipt: {error}') from error


def check_personal_sources(root):
    root = Path(root)
    for file in ('CUSTOM_FEATURES.md', 'custom/config.json',
                 'patches/src/main/kotlin/com/feurstagram/patches/reels/DisableReelsScrollingPatch.kt',
                 'patches/src/main/kotlin/com/feurstagram/patches/personal/PersonalBuildPatch.kt',
                 'patches/src/main/kotlin/com/feurstagram/patches/personal/PermissionRemindersPatch.kt',
                 'extensions/extension/src/main/java/com/feurstagram/extension/personal/PersonalUpdateChecker.java'):
        require((root/file).is_file(), f'Personal source missing: {file}')
    base = root/'extensions/extension/src/main/java/com/feurstagram/extension'
    for file in base.rglob('*.java'):
        if file.name == 'UpdateChecker.java':
            continue
        text = file.read_text(encoding='utf-8')
        require(not re.search(r'\bUpdateChecker\.[A-Za-z_$][\w$]*\s*\(',text),
                f'Official updater is still called from {file.relative_to(root)}')
    for record in (root/'custom/updates').glob('*.json') if (root/'custom/updates').exists() else ():
        item = json.loads(record.read_text(encoding='utf-8'))
        require(item.get('status') not in ('conflict', 'blocked'), f'Unresolved upstream candidate: {record.name}')
    return True


def validate_candidate_manifest(m, c, minimum_version_code=None):
    # Candidates can carry pending gates, but malformed or missing gate values still fail.
    import copy
    clone = copy.deepcopy(m)
    for name in ('sourceCi', 'patches', 'dex', 'device'):
        require(type(m.get('checks', {}).get(name)) is bool, f'Malformed candidate gate: {name}')
        clone['checks'][name] = True
    validate_manifest(clone, c, minimum_version_code)
