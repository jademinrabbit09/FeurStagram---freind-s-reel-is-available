"""Build and inspect a disposable APK on a GitHub-hosted runner without a signing key."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import urllib.parse
import urllib.request

from scripts.personal import policy
from scripts.personal.build_candidate import _build, verify_official_input
from scripts.personal.common import ROOT, git_head, run
from scripts.personal.policy import require
from scripts.personal.promotion import published_floor
from scripts.personal.sync_upstream import GitHub
from scripts.personal.verify_apk import inspect_apk


def select_asset(release, state, c):
    clones = [a for a in release.get('assets', []) if a.get('name', '').lower().endswith('clone.apk')]
    require(len(clones) == 1, 'Need one official clone APK')
    asset = clones[0]
    digest = str(asset.get('digest')).removeprefix('sha256:')
    require(asset.get('state') == 'uploaded' and policy.SHA256.fullmatch(digest),
            'Official clone is incomplete or missing a SHA256 digest')
    size = asset.get('size')
    require(type(size) is int and 0 < size < 2**31, 'Unexpected official clone size')
    return verify_official_input(release, state, c, digest, asset.get('browser_download_url'), size)


def download(asset, target):
    size = 0
    with urllib.request.urlopen(asset['browser_download_url'], timeout=120) as src, target.open('xb') as dst:
        url = urllib.parse.urlsplit(src.geturl())
        require(url.scheme == 'https' and url.hostname in ('github.com', 'release-assets.githubusercontent.com',
                'objects.githubusercontent.com'), 'Unexpected GitHub asset origin')
        while chunk := src.read(1024 * 1024):
            size += len(chunk)
            require(size <= asset['size'], 'Oversized download')
            dst.write(chunk)
    require(size == asset['size'] and 'sha256:' + policy.sha256(target) == asset['digest'],
            'Official APK size or SHA256 mismatch')


def main(stage_dir=None, code_floor=0):
    c = policy.config()
    require(os.environ.get('GITHUB_REPOSITORY') == c['repository'] and
            os.environ.get('GITHUB_SHA') == git_head(), 'Wrong cloud checkout')
    require(not any(os.environ.get(k) for k in ('PERSONAL_KEYSTORE_PASSWORD', 'PERSONAL_KEY_PASSWORD',
                                               'PERSONAL_KEYSTORE_BASE64')), 'Do not expose signing secrets to CI')
    state = json.loads((ROOT/'custom/upstream-state.json').read_text(encoding='utf-8'))
    tag = state['tag']
    require(policy.TAG.fullmatch(tag) and policy.SHA40.fullmatch(state['commit']), 'Bad upstream identity')
    repo = c['upstream_repository']
    require(repo == 'jean-voila/FeurStagram', 'Wrong upstream')
    ref = 'refs/tags/' + tag
    run(['git', 'fetch', '--no-tags', f'https://github.com/{repo}.git', f'{ref}:{ref}'])
    require(run(['git', 'rev-parse', ref + '^{commit}']).strip() == state['commit'], 'Upstream tag moved')
    run(['git', 'merge-base', '--is-ancestor', state['commit'], 'HEAD'])
    api = GitHub()
    release = api.request(f'/repos/{repo}/releases/tags/{tag}')
    asset = select_asset(release, state, c)
    scratch = ROOT/'.personal-local'
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        apk = Path(tmp)/'official.apk'
        download(asset, apk)
        meta = inspect_apk(apk, verify_signature=False)
        # Disposable codes are never reserved for publication or offered to a phone.
        code = 1 + max(published_floor(api, c), meta['versionCode'], code_floor)
        args = SimpleNamespace(input=apk, input_sha256=policy.sha256(apk),
                               input_provenance=asset['browser_download_url'], version_code=code,
                               cli=ROOT/'tools/morphe-desktop-1.18.1-all.jar', out=Path(tmp)/'inspection',
                               sdk=None, java_home=None, mode='upstream-clone', stage_dir=stage_dir)
        _build(args, api, inspection_bundle=ROOT/'custom/public-build/build/libs/patches-personal.mpp')


if __name__ == '__main__':
    main()
