"""Discover official releases and create merge candidates; stable source is never reset."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.personal.policy import PolicyError, SHA40, TAG, config, require


def git(root, *args, check=True):
    result = subprocess.run(['git', *args], cwd=root, text=True, capture_output=True, encoding='utf-8')
    if check and result.returncode:
        raise PolicyError(f"Git {args[0]} failed: {result.stderr.strip()}")
    return result


def validate_release(release):
    require(type(release.get('id')) is int and release['id'] > 0, 'Bad upstream release ID')
    require(isinstance(release.get('tag_name'),str) and TAG.fullmatch(release['tag_name']), 'Bad upstream release tag')
    require(isinstance(release.get('commit'),str) and SHA40.fullmatch(release['commit']), 'Bad upstream commit')


def classify_release(state, release):
    validate_release(release)
    if state and (state.get('release_id') == release['id'] or state.get('tag') == release['tag_name']):
        require(state.get('commit') == release['commit'], 'Previously processed release tag moved; manual review required')
        return 'already-processed'
    return 'new-release'


def prepare_candidate(root, base_ref, release, branch=None):
    root = Path(root)
    validate_release(release)
    require(not git(root,'status','--porcelain').stdout.strip(), 'Worktree is dirty; no candidate changes made')
    branch = branch or f"codex/upstream-{release['id']}"
    require(re.fullmatch(r'codex/upstream-[0-9]+(?:-moved-[0-9a-f]{8})?',branch), 'Unexpected candidate branch')
    stable = git(root,'rev-parse',base_ref).stdout.strip()
    git(root,'switch','-c',branch,base_ref)
    merged = git(root,'merge','--no-ff','--no-commit',release['commit'],check=False)
    conflicts = git(root,'diff','--name-only','--diff-filter=U').stdout.splitlines()
    status = 'merged'
    if merged.returncode:
        require(bool(conflicts), f'Non-conflict Git merge failure: {merged.stderr.strip()}')
        git(root,'merge','--abort')
        status = 'conflict'
    result = {'schema':1,'release_id':release['id'],'tag':release['tag_name'], 'commit':release['commit'],
              'previous_source_commit':stable,'branch':branch,'status':status,'conflicts':conflicts,
              'release_url':release.get('html_url',''),
              'comparison':git(root,'diff','--stat',stable,release['commit']).stdout.strip()}
    folder = root/'custom/updates'; folder.mkdir(parents=True,exist_ok=True)
    (folder/f"{release['id']}.json").write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    if status == 'merged':
        state = root/'custom/upstream-state.json'; state.parent.mkdir(parents=True,exist_ok=True)
        state.write_text(json.dumps({'schema':1,'release_id':release['id'],'tag':release['tag_name'],
                                    'commit':release['commit']},indent=2)+'\n',encoding='utf-8')
        git(root,'add','custom/upstream-state.json')
    git(root,'add',f"custom/updates/{release['id']}.json")
    git(root,'commit','-m',f"{'report conflict for' if conflicts else 'merge'} upstream {release['tag_name']}")
    result['candidate_commit'] = git(root,'rev-parse','HEAD').stdout.strip()
    return result


class GitHub:
    def __init__(self, token=None):
        self.token = token or os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')

    def request(self, route, method='GET', body=None):
        require(route.startswith('/repos/'), 'Only repository API routes are allowed')
        data = None if body is None else json.dumps(body).encode('utf-8')
        headers = {'Accept':'application/vnd.github+json','User-Agent':'Feurstagram-Personal-Maintenance',
                   'X-GitHub-Api-Version':'2022-11-28'}
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        request = urllib.request.Request('https://api.github.com'+route,data=data,headers=headers,method=method)
        with urllib.request.urlopen(request,timeout=30) as response:
            content = response.read()
        return json.loads(content) if content else None


def discover(root, api, c):
    release = api.request(f"/repos/{c['upstream_repository']}/releases/latest")
    require(not release.get('draft') and not release.get('prerelease'), 'Not a stable upstream release')
    tag = release['tag_name']
    require(isinstance(tag,str) and TAG.fullmatch(tag), 'Unsupported release tag; review it manually')
    remotes = git(root,'remote').stdout.splitlines()
    if 'upstream' not in remotes:
        git(root,'remote','add','upstream',f"https://github.com/{c['upstream_repository']}.git")
    remote_url = git(root,'remote','get-url','upstream').stdout.strip().removesuffix('.git').lower()
    require(remote_url == f"https://github.com/{c['upstream_repository']}".lower(), 'Unexpected upstream remote')
    # No target_commitish/main guess and no forced overwrite of an existing local tag.
    git(root,'fetch','upstream','--no-tags',f'refs/tags/{tag}')
    release['commit'] = git(root,'rev-parse','FETCH_HEAD^{commit}').stdout.strip()
    validate_release(release)
    return release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true',help='Create candidate branch, push and own-repository draft PR')
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    c = config(); api = GitHub()
    release = discover(args.root,api,c)
    state_file = args.root/'custom/upstream-state.json'
    state = json.loads(state_file.read_text(encoding='utf-8')) if state_file.exists() else None
    classification = classify_release(state,release)
    summary = {'release_id':release['id'],'tag':release['tag_name'],'commit':release['commit'],'status':classification}
    if classification == 'already-processed' or not args.apply:
        print(json.dumps(summary,indent=2)); return
    branch = f"codex/upstream-{release['id']}"
    try:
        existing = api.request(f"/repos/{c['repository']}/git/ref/heads/{branch}")
    except urllib.error.HTTPError as error:
        if error.code != 404: raise
        existing = None
    if existing:
        summary['status'] = 'existing-candidate'; print(json.dumps(summary,indent=2)); return
    git(args.root,'fetch','origin',c['stable_branch'])
    result = prepare_candidate(args.root,f"origin/{c['stable_branch']}",release,branch)
    git(args.root,'push','origin',f'HEAD:refs/heads/{branch}')
    title = f"{'Blocked: ' if result['status']=='conflict' else ''}upstream {release['tag_name']} — preserve personal Reel controls"
    body = f"""Upstream release: {release['html_url']}
Exact tag commit: {release['commit']}
Personal base: {result['previous_source_commit']}
Candidate: {result['candidate_commit']}
Status: {result['status']}

This PR never resets the personal branch or removes custom features to resolve a conflict.
Conflicts: {', '.join(result['conflicts']) or 'none'}

Source comparison:
\x60\x60\x60
{result['comparison']}
\x60\x60\x60

[ ] Source CI and compiled registration pass.
[ ] Actual APK fingerprint/application report and final DEX pass.
[ ] Same package, increasing versionCode and existing signature verified.
[ ] Exact APK manually tested on a phone; no device success inferred from CI.
[ ] Release environment approved by the owner.

APK release is a separate manual workflow; source CI cannot publish an APK.
"""
    pr = api.request(f"/repos/{c['repository']}/pulls",'POST',{'title':title,'body':body,'head':branch,
                    'base':c['stable_branch'],'draft':True,'maintainer_can_modify':True})
    # Explicit dispatch is required; token-created push/PR event behavior varies.
    api.request(f"/repos/{c['repository']}/actions/workflows/personal-ci.yml/dispatches",'POST',{'ref':branch})
    print(json.dumps(dict(result,pull_request=pr['html_url']),indent=2))


if __name__ == '__main__':
    try:
        main()
    except (PolicyError, urllib.error.HTTPError) as error:
        print(f'Maintenance stopped: {error}',file=sys.stderr); sys.exit(1)
