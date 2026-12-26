"""Prepare a local candidate from a trusted APK, fresh source build and existing key."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.personal.common import ROOT, check_cli, git_head, java_tool, run, source_dirty
from scripts.personal import policy
from scripts.personal.policy import PolicyError, require, sha256
from scripts.personal.sync_upstream import GitHub
from scripts.personal.verify_apk import inspect_apk, sdk_tools
from scripts.personal.clone_overlay import prepare_overlay, verify_preserved_overlay


def validate_input(meta, state, c, version_code, published_floor, mode):
    require(mode in ('full', 'upstream-clone'), 'Unsupported candidate build mode')
    require(meta.get('package') in ('com.instagram.android', c['package_name']), 'Unrecognized input APK package')
    require(not meta.get('markers') and not meta.get('hasPersonalMetadata'), 'Input APK already has personal metadata')
    require(not meta.get('isSplit') and not meta.get('usesSplits'), 'Merge split input explicitly before candidate preparation')
    version = meta.get('versionName', '')
    require(isinstance(version, str) and re.fullmatch(r'[0-9]+(?:\.[0-9]+){4}', version),
            'Input must have an unmodified five-component base versionName')
    require(isinstance(state.get('tag'), str) and policy.TAG.fullmatch(state['tag']), 'Invalid recorded upstream tag')
    require(isinstance(state.get('commit'), str) and policy.SHA40.fullmatch(state['commit']), 'Unpinned recorded upstream commit')
    require('.'.join(state['tag'][1:].split('-')[:5]) == version,
            'Input base version does not match the recorded upstream source tag')
    require(type(meta.get('versionCode')) is int and meta['versionCode'] > 0, 'Invalid input versionCode')
    require(type(published_floor) is int and published_floor >= 0, 'Invalid published stable versionCode floor')
    floor = max(c['installed_version_code_floor'], published_floor, meta['versionCode'])
    require(type(version_code) is int and floor < version_code <= 2_100_000_000,
            'Candidate versionCode must exceed input, installed and published stable codes')
    if mode == 'upstream-clone':
        require(meta['package'] == c['package_name'], 'Overlay mode requires an official upstream clone input')
    else:
        require(meta['package'] == 'com.instagram.android', 'Full mode requires a stock APK; use verified overlay mode for an official clone')


def validate_output(out, root=ROOT):
    out, root = Path(out).resolve(), Path(root).resolve()
    local = (root / '.personal-local').resolve()
    require(local.is_relative_to(root) and out.is_relative_to(local) and out != local,
            'Candidate output must be a dedicated directory under this repository/.personal-local')
    require(not out.exists() or (out.is_dir() and not any(out.iterdir())),
            'Candidate directory is not empty; preserve it and choose a fresh output directory')
    return out


def verify_official_input(release, state, c, digest, provenance, size):
    require(type(release.get('id')) is int and release['id'] > 0, 'Missing official release ID')
    require(release.get('tag_name') == state['tag'] and not release.get('draft') and not release.get('prerelease'),
            'Input provenance does not describe the exact stable official upstream release')
    if 'release_id' in state:
        require(release['id'] == state['release_id'], 'Official upstream release identity changed')
    matches = [asset for asset in release.get('assets', []) if asset.get('browser_download_url') == provenance]
    require(len(matches) == 1, 'Overlay provenance must be the exact official clone asset download URL')
    asset = matches[0]
    name = asset.get('name', '')
    require(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]*clone[A-Za-z0-9_.-]*\.apk', name, re.I),
            'Official input asset is not a clone APK')
    expected_url = f"https://github.com/{c['upstream_repository']}/releases/download/{state['tag']}/{name}"
    require(provenance == expected_url, 'Overlay APK asset is outside the exact official upstream release')
    require(asset.get('digest') == 'sha256:' + digest,
            'Official asset SHA256 digest is missing or does not match; no unverified overlay is allowed')
    require(type(asset.get('size')) is int and asset['size'] == size and size > 0, 'Official input asset size mismatch')
    return asset


def parse_dex_report(text):
    values = {}
    for line in text.splitlines():
        require('=' in line, 'Malformed actual DEX inspection report')
        name, value = line.split('=', 1)
        require(name not in values, 'Duplicate actual DEX inspection field')
        values[name] = value
    result = {}
    for name in ('reelsPager', 'reelsRefresh', 'responseFiltering', 'permissionReminders', 'personalUpdater'):
        require(values.get(name) == 'true', f'Final APK DEX verification failed: {name}')
        result[name] = True
    for name, floor in (('upstreamNetwork', 1), ('upstreamFilter', 1), ('personalCalls', 3)):
        require(bool(re.fullmatch(r'[0-9]+', values.get(name, ''))), f'Missing DEX hook count: {name}')
        result[name] = int(values[name])
        require(result[name] >= floor, f'Final APK DEX hook count too low: {name}')
    require(set(values) == set(result), 'Unexpected actual DEX inspection report fields')
    return result


def patch_command(cli, mpp, apk, out, mode, c, java_home=None):
    command = [java_tool('java', java_home), '-Xmx4g', '-jar', str(cli), 'patch', '--unsigned',
               '-p', str(mpp), '-r', str(out / 'patch-report.json'),
               '-o', str(out / 'unsigned.apk'), '-t', str(out / 'patch-tmp')]
    if mode == 'upstream-clone':
        command.append('--exclusive')
        for name in c['required_personal_patches']:
            command += ['-e', name]
    else:
        command += ['-e', 'Clone', '-O', 'packageName=' + c['package_name']]
    return command + [str(apk)]


def signing_command(tools, cli, keystore, alias, aligned, final, java_home=None):
    key_type = 'PKCS12' if Path(keystore).suffix.lower() in ('.p12', '.pfx', '.pkcs12') else 'BKS'
    command = [java_tool('java', java_home), '-cp', os.pathsep.join([str(tools['apksigner']), str(cli)]),
               'com.android.apksigner.ApkSignerTool', 'sign', '--ks', str(keystore), '--ks-type', key_type,
               '--ks-key-alias', alias, '--ks-pass', 'env:PERSONAL_KEYSTORE_PASSWORD',
               '--key-pass', 'env:PERSONAL_KEY_PASSWORD', '--v1-signing-enabled', 'true',
               '--v2-signing-enabled', 'true', '--out', str(final)]
    if key_type == 'BKS':
        command += ['--ks-provider-class', 'org.bouncycastle.jce.provider.BouncyCastleProvider']
    return command + [str(aligned)]


def inspect_dex(apk, cli, out, source_commit, java_home=None):
    """Re-run the actual inspector; shared with draft/publish without trusting JSON."""
    apk, cli, out = Path(apk).resolve(), check_cli(cli), Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_suffix('.properties')
    tmp = out.parent / 'dex-tmp'; tmp.mkdir(exist_ok=True)
    output = run([java_tool('java', java_home), f'-Djava.io.tmpdir={tmp}', '-cp', str(cli),
                  ROOT / 'tests/InspectPersonalDex.java', apk, raw])
    result = {'schema': 1, 'sourceCommit': source_commit, 'apkSha256': sha256(apk),
              **parse_dex_report(raw.read_text(encoding='utf-8'))}
    out.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(output.strip())
    return result


def build_bundle(env, java_home=None):
    # A clean forced compilation prevents an old MPP from masquerading as this source.
    from scripts.personal.fetch_tools import fetch, fetch_library
    fetch()
    fetch_library()
    started = time.time_ns()
    gradle = ['cmd.exe', '/c', 'gradlew.bat'] if os.name == 'nt' else ['bash', str(ROOT / 'gradlew')]
    clean_env = {k:v for k,v in env.items() if k not in
                 ('PERSONAL_KEYSTORE_PASSWORD','PERSONAL_KEY_PASSWORD','GITHUB_TOKEN','GH_TOKEN')}
    output = run(gradle + ['-p', 'custom/public-build', '--no-daemon', 'clean', 'build', '--rerun-tasks'], env=clean_env)
    bundles = list((ROOT / 'custom/public-build/build/libs').glob('*.mpp'))
    require(len(bundles) == 1 and bundles[0].stat().st_mtime_ns >= started,
            'Gradle did not create exactly one fresh patch bundle')
    return bundles[0], output


def candidate_manifest(c, state, source, meta, apk, version_code):
    return {'schema': 1, 'repository': c['repository'],
            'tag': f"personal-{state['tag']}-r{version_code}", 'channel': 'stable',
            'apk': {'name': c['apk_asset'], 'sha256': sha256(apk), 'size': apk.stat().st_size,
                    'package': c['package_name'], 'versionCode': version_code,
                    'versionName': meta['versionName'] + '-personal.' + c['patch_version']},
            'signerSha256': c['signer_sha256'], 'customPatchVersion': c['patch_version'],
            'upstream': {'repository': c['upstream_repository'], 'tag': state['tag'], 'commit': state['commit']},
            'sourceCommit': source, 'features': c['required_features'][:],
            'checks': {'sourceCi': False, 'patches': True, 'dex': True, 'device': False}}


def prepare_candidate(args, api=None):
    return _build(args, api, inspection_bundle=None)


def _build(args, api, *, inspection_bundle):
    """Only the signed path can emit a manifest, attestation template or release evidence."""
    from scripts.personal.verify_source import inspect_bundle
    c = policy.config()
    apk = args.input.expanduser().resolve()
    require(apk.is_file() and apk.suffix.lower() == '.apk', 'Input must be a supplied single base/universal .apk')
    require(isinstance(args.input_sha256, str) and policy.SHA256.fullmatch(args.input_sha256), 'Declare lowercase input SHA256')
    require(sha256(apk) == args.input_sha256, 'Supplied input APK SHA256 mismatch')
    require(isinstance(args.input_provenance, str) and bool(args.input_provenance.strip()), 'Declare the trusted input APK provenance')
    out = validate_output(args.out)
    tools = sdk_tools(args.sdk)
    cli = check_cli(args.cli)
    if inspection_bundle is None:
        keystore = args.keystore.expanduser().resolve()
        require(keystore.is_file(), 'Existing personal signing key is required; no new key is generated')
        require(args.key_alias == 'Morphe', 'Use the existing personal key alias Morphe')
    else:
        require(args.mode == 'upstream-clone', 'Cloud checks only accept a verified upstream clone')
    state = json.loads((ROOT / 'custom/upstream-state.json').read_text(encoding='utf-8'))
    meta = inspect_apk(apk, args.sdk, args.java_home, verify_signature=False)
    # Local mismatch guard runs before any network call, compilation or output write.
    validate_input(meta, state, c, args.version_code, c['installed_version_code_floor'], args.mode)
    from scripts.personal.promotion import published_floor
    api = api or GitHub()
    floor = published_floor(api, c)
    validate_input(meta, state, c, args.version_code, floor, args.mode)
    official = None
    if args.mode == 'upstream-clone':
        release = api.request(f"/repos/{c['upstream_repository']}/releases/tags/{state['tag']}")
        official = verify_official_input(release, state, c, args.input_sha256, args.input_provenance, apk.stat().st_size)
    policy.check_personal_sources(ROOT)
    require(not source_dirty(), 'Commit source before building a publishable candidate')
    source = git_head()
    require(bool(policy.SHA40.fullmatch(source)), 'Source HEAD is not a pinned commit')
    recorded = run(['git', 'rev-parse', f"refs/tags/{state['tag']}^{{commit}}"], cwd=ROOT).strip()
    require(recorded == state['commit'], 'Recorded upstream tag commit does not match Git source')
    run(['git', 'merge-base', '--is-ancestor', state['commit'], source], cwd=ROOT)
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    if args.java_home:
        env['JAVA_HOME'] = str(args.java_home.resolve())
    if args.sdk:
        env['ANDROID_HOME'] = str(args.sdk.resolve())
    env.update(FEUR_PERSONAL_VERSION_CODE=str(args.version_code), FEUR_PERSONAL_SOURCE_COMMIT=source,
               FEUR_PERSONAL_UPSTREAM_COMMIT=state['commit'], FEUR_PERSONAL_UPSTREAM_TAG=state['tag'])
    env.setdefault('PERSONAL_KEYSTORE_PASSWORD', '')
    env.setdefault('PERSONAL_KEY_PASSWORD', '')
    if inspection_bundle is None:
        mpp, gradle_output = build_bundle(env, args.java_home)
        (out / 'gradle.log').write_text(gradle_output, encoding='utf-8')
    else:
        mpp = inspection_bundle
    bundle = out / 'personal-patches.mpp'; shutil.copyfile(mpp, bundle)
    inventory = inspect_bundle(bundle, cli, out / 'patch-inventory.json', args.java_home)
    require(inventory.get('sourceCommit') == source and inventory.get('mppSha256') == sha256(bundle)
            and inventory.get('sourceDirty') is False, 'Compiled inventory is stale or from dirty/different source')
    defaults = [p['name'] for p in inventory['patches'] if p['default'] is True]
    require('Debug bridge' not in defaults, 'Debug bridge may not be a default')
    patch_input = apk
    if args.mode == 'upstream-clone':
        patch_input = prepare_overlay(apk, args.input_sha256, cli, out / 'clone-overlay', args.java_home,
                                      upstream_commit=state['commit'])
    patch_output = run(patch_command(cli, bundle, patch_input, out, args.mode, c, args.java_home), env=env)
    (out / 'patch.log').write_text(patch_output, encoding='utf-8')
    report = json.loads((out / 'patch-report.json').read_text(encoding='utf-8'))
    policy.validate_patch_report(report, c, meta['package'], meta['versionName'], args.mode, defaults, cli_signing=False)
    unsigned, aligned, final = out / 'unsigned.apk', out / 'aligned.apk', out / c['apk_asset']
    require(unsigned.is_file() and unsigned.stat().st_size > 0, 'Patcher did not create a fresh unsigned APK')
    run([str(tools['zipalign']), '-P', '16', '4', str(unsigned), str(aligned)])
    if inspection_bundle is not None:
        run([str(tools['zipalign']), '-c', '-P', '16', '4', str(aligned)])
        expected = candidate_manifest(c, state, source, meta, aligned, args.version_code)
        actual = inspect_apk(aligned, args.sdk, args.java_home, verify_signature=False)
        policy.validate_apk_contents(actual, expected)
        inspect_dex(aligned, cli, out / 'dex-report.json', source, args.java_home)
        verify_preserved_overlay(apk, aligned, cli, out, args.java_home)
        require(sha256(apk) == args.input_sha256 and sha256(bundle) == inventory['mppSha256'],
                'Input or patch bundle changed during verification')
        require(git_head() == source and not source_dirty(), 'Cloud checkout changed')
        if getattr(args, 'stage_dir', None) is not None:
            stage = args.stage_dir
            stage.mkdir(parents=True, exist_ok=False)
            for name in ('aligned.apk', 'patch-report.json', 'patch-inventory.json', 'personal-patches.mpp'):
                shutil.copyfile(out/name, stage/name)
            receipt = dict(source=source, version=args.version_code, input=meta, tag=state['tag'],
                           asset={key: official[key] for key in ('name','size','digest','browser_download_url')},
                           hash=sha256(aligned))
            (stage/'inspection.json').write_text(json.dumps(receipt), encoding='utf-8')
        print('PASS: unsigned APK inspection only. Signing and phone verification are still required.')
        return None
    run(signing_command(tools, cli, keystore, args.key_alias, aligned, final, args.java_home), env=env)
    run([str(tools['zipalign']), '-c', '-P', '16', '4', str(final)])
    manifest = candidate_manifest(c, state, source, meta, final, args.version_code)
    actual = inspect_apk(final, args.sdk, args.java_home)
    policy.validate_apk_identity(actual, manifest)
    dex = inspect_dex(final, cli, out / 'dex-report.json', source, args.java_home)
    if official:
        verify_preserved_overlay(apk, final, cli, out, args.java_home)
    require(sha256(apk) == args.input_sha256 and sha256(bundle) == inventory['mppSha256'], 'Input or compiled bundle changed during patching')
    require(git_head() == source and not source_dirty(), 'Source changed during candidate preparation')
    policy.validate_candidate_manifest(manifest, c, floor)
    return save_candidate(out, manifest, c, args, inventory, defaults, official, meta, source)


def save_candidate(out, manifest, c, args, inventory, defaults, official, meta, source):
    artifacts = {name: sha256(out / name) for name in ('patch-report.json', 'patch-inventory.json', 'dex-report.json', 'personal-patches.mpp')}
    evidence = {'schema': 1, 'sourceCommit': source, 'upstream': manifest['upstream'], 'mode': args.mode,
                'input': {'package': meta['package'], 'versionName': meta['versionName'],
                          'versionCode': meta['versionCode'], 'sha256': args.input_sha256,
                          'provenance': args.input_provenance}, 'apkSha256': manifest['apk']['sha256'],
                'mppSha256': inventory['mppSha256'], 'versionCode': args.version_code, 'cliSigning': False,
                'artifacts': artifacts, 'requiredDefaults': defaults, 'officialInputVerified': official is not None}
    if official:
        evidence['input']['officialAsset'] = {key: official[key] for key in ('name', 'size', 'digest', 'browser_download_url')}
    for name, item in (('candidate-evidence.json', evidence), ('personal-release.json', manifest),
                       ('device-attestation.json', policy.device_receipt_template(manifest))):
        (out / name).write_text(json.dumps(item, indent=2) + '\n', encoding='utf-8')
    from scripts.personal.evidence import validate_evidence
    validate_evidence(out, c)
    print(json.dumps({'candidate': str(out), 'apkSha256': manifest['apk']['sha256'],
                      'checks': manifest['checks']}, indent=2))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--input-sha256', required=True)
    parser.add_argument('--input-provenance', required=True)
    parser.add_argument('--version-code', type=int, required=True)
    parser.add_argument('--keystore', type=Path, required=True)
    parser.add_argument('--key-alias', required=True)
    parser.add_argument('--cli', type=Path, required=True)
    parser.add_argument('--out', type=Path, default=ROOT / '.personal-local/candidate')
    parser.add_argument('--mode', choices=('full', 'upstream-clone'), default='full')
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--java-home', type=Path)
    prepare_candidate(parser.parse_args())


if __name__ == '__main__':
    try:
        main()
    except (PolicyError, OSError, ValueError, KeyError) as error:
        print(f'Candidate preparation stopped: {error}', file=sys.stderr)
        sys.exit(1)
