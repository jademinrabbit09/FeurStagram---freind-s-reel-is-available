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
import urllib.parse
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
                                    'commit':release['commit'],'source_baseline_commit':stable},indent=2)+'\n',encoding='utf-8')
        git(root,'add','custom/upstream-state.json')
    git(root,'add',f"custom/updates/{release['id']}.json")
    git(root,'commit','-m',f"{'report conflict for' if conflicts else 'merge'} upstream {release['tag_name']}")
    result['candidate_commit'] = git(root,'rev-parse','HEAD').stdout.strip()
    return result


def moved_tag(state, release):
    return bool(state and (state.get('release_id') == release['id'] or state.get('tag') == release['tag_name'])
                and state.get('commit') != release['commit'])


def candidate_record_path(release, branch):
    normal = f"codex/upstream-{release['id']}"
    moved = f"{normal}-moved-{release['commit'][:8]}"
    require(branch in (normal, moved), 'Unexpected candidate branch')
    suffix = '' if branch == normal else f"-moved-{release['commit'][:8]}"
    return f"custom/updates/{release['id']}{suffix}.json"


def prepare_moved_tag_report(root, base_ref, release, state, branch):
    """Record a changed previously observed tag without merging any tag content."""
    root = Path(root)
    validate_release(release)
    require(moved_tag(state, release), 'A moved-tag report needs a previously recorded different commit')
    previous = state.get('commit')
    require(isinstance(previous, str) and SHA40.fullmatch(previous), 'Invalid previously recorded tag commit')
    require(branch == f"codex/upstream-{release['id']}-moved-{release['commit'][:8]}", 'Unexpected moved-tag branch')
    require(not git(root, 'status', '--porcelain').stdout.strip(), 'Worktree is dirty; no report changes made')
    stable = git(root, 'rev-parse', base_ref).stdout.strip()
    original_source = state.get('source_baseline_commit', stable)
    require(isinstance(original_source, str) and SHA40.fullmatch(original_source), 'Invalid original source commit')
    comparison = git(root, 'diff', '--stat', previous, release['commit']).stdout.strip()
    source_comparison = git(root, 'diff', '--stat', stable, release['commit']).stdout.strip()
    record_path = candidate_record_path(release, branch)
    result = {'schema': 1, 'release_id': release['id'], 'tag': release['tag_name'],
              'commit': release['commit'], 'previous_upstream_commit': previous,
              'observed_upstream_commit': release['commit'],
              'previous_release_id': state.get('release_id'), 'previous_tag': state.get('tag'),
              'original_source_commit': original_source, 'previous_source_commit': stable,
              'branch': branch, 'status': 'blocked', 'conflicts': [],
              'reason': 'Previously processed upstream release tag moved; manual review required',
              'release_url': release.get('html_url', ''), 'comparison': comparison,
              'source_comparison': source_comparison}
    git(root, 'switch', '-c', branch, base_ref)
    target = root/record_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    git(root, 'add', record_path)
    git(root, 'commit', '-m', f"report moved upstream tag {release['tag_name']}")
    result['candidate_commit'] = git(root, 'rev-parse', 'HEAD').stdout.strip()
    return result


def remote_candidate(api, c, branch):
    try:
        existing = api.request(f"/repos/{c['repository']}/git/ref/heads/{branch}")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        return None
    require(isinstance(existing, dict) and existing.get('ref') == f'refs/heads/{branch}',
            'Candidate API returned another ref')
    head = existing.get('object', {})
    require(head.get('type') == 'commit' and isinstance(head.get('sha'), str) and SHA40.fullmatch(head['sha']),
            'Candidate branch is not pinned to a commit')
    return head['sha']


def read_candidate(root, release, branch, head):
    """Use committed evidence at the observed remote head, never the local checkout."""
    if git(root, 'cat-file', '-e', f'{head}^{{commit}}', check=False).returncode:
        git(root, 'fetch', 'origin', '--no-tags', f'refs/heads/{branch}')
        require(git(root, 'rev-parse', 'FETCH_HEAD^{commit}').stdout.strip() == head,
                'Candidate head changed while fetching; rerun synchronization')
    try:
        result = json.loads(git(root, 'show', f'{head}:{candidate_record_path(release, branch)}').stdout)
    except json.JSONDecodeError as error:
        raise PolicyError('Candidate has malformed committed evidence') from error
    require(isinstance(result, dict) and type(result.get('schema')) is int and result['schema'] == 1,
            'Candidate evidence schema is unsupported')
    require(result.get('release_id') == release['id'] and result.get('tag') == release['tag_name']
            and result.get('branch') == branch, 'Candidate evidence belongs to another release/ref')
    require(isinstance(result.get('commit'), str) and SHA40.fullmatch(result['commit']),
            'Candidate upstream commit is invalid')
    require(isinstance(result.get('previous_source_commit'), str) and SHA40.fullmatch(result['previous_source_commit']),
            'Candidate original source commit is invalid')
    require(result.get('status') in ('merged', 'conflict', 'blocked', 'resolved'), 'Candidate status is unsupported')
    result['candidate_commit'] = head
    return result


def find_candidate_pr(api, c, branch):
    owner = c['repository'].split('/')[0]
    matches = []
    page = 1
    while True:
        query = urllib.parse.urlencode({'state': 'all', 'head': f'{owner}:{branch}',
                                        'base': c['stable_branch'], 'per_page': 100, 'page': page})
        pulls = api.request(f"/repos/{c['repository']}/pulls?{query}")
        require(isinstance(pulls, list), 'Candidate PR list is malformed')
        for pr in pulls:
            head, base = pr.get('head', {}), pr.get('base', {})
            if (head.get('ref') == branch and head.get('repo', {}).get('full_name') == c['repository']
                    and base.get('ref') == c['stable_branch']
                    and base.get('repo', {}).get('full_name') == c['repository']):
                require(pr.get('state') in ('open', 'closed'), 'Candidate PR state is unsupported')
                matches.append(pr)
        if len(pulls) < 100:
            break
        page += 1
    opened = [pr for pr in matches if pr['state'] == 'open']
    require(len(opened) <= 1, 'Multiple open own candidate PRs need manual review')
    return opened[0] if opened else (matches[0] if matches else None)


def candidate_pr_body(result):
    moved = ''
    if result.get('previous_upstream_commit'):
        moved = f"""
Moved upstream tag: {result['tag']}
Original personal source: {result['original_source_commit']}
Previously recorded tag commit: {result['previous_upstream_commit']}
Newly observed tag commit: {result['commit']}
Reason: {result['reason']}
This is a report-only branch. No changed tag content was merged, and the stable state remains unchanged.

Upstream old/new comparison:
\x60\x60\x60
{result['comparison']}
\x60\x60\x60
"""
    return f"""Upstream release: {result['release_url']}
Exact tag commit: {result['commit']}
Personal base: {result['previous_source_commit']}
Candidate: {result['candidate_commit']}
Status: {result['status']}
{moved}
This PR never resets the personal branch or removes custom features to resolve a conflict.
Conflicts: {', '.join(result['conflicts']) or 'none'}

Source comparison:
\x60\x60\x60
{result.get('source_comparison', result['comparison'])}
\x60\x60\x60

[ ] Source CI and compiled registration pass.
[ ] Actual APK fingerprint/application report and final DEX pass.
[ ] Same package, increasing versionCode and existing signature verified.
[ ] Exact APK manually tested on a phone; no device success inferred from CI.
[ ] Release environment approved by the owner.

APK release is a separate manual workflow; source CI cannot publish an APK.
"""


def recover_pr_and_ci(api, c, result, allow_create=True):
    branch = result['branch']
    pr = find_candidate_pr(api, c, branch)
    if pr and pr['state'] == 'closed':
        return dict(result, pull_request=pr['html_url'], pull_request_state='closed', recovery='closed-candidate')
    if pr is None and allow_create:
        title = f"{'Blocked: ' if result['status'] in ('conflict','blocked') else ''}upstream {result['tag']} — preserve personal Reel controls"
        pr = api.request(f"/repos/{c['repository']}/pulls", 'POST',
                         {'title': title, 'body': candidate_pr_body(result), 'head': branch,
                          'base': c['stable_branch'], 'draft': True, 'maintainer_can_modify': True})
    if pr is not None:
        require(pr.get('head', {}).get('sha') == result['candidate_commit'],
                'Candidate PR head changed; rerun synchronization')
    page = 1
    found = False
    while True:
        query = urllib.parse.urlencode({'head_sha': result['candidate_commit'], 'per_page': 100, 'page': page})
        runs = api.request(f"/repos/{c['repository']}/actions/workflows/personal-ci.yml/runs?{query}")
        require(isinstance(runs, dict) and isinstance(runs.get('workflow_runs'), list), 'Candidate CI list is malformed')
        entries = runs['workflow_runs']
        if any(run.get('head_sha') == result['candidate_commit'] for run in entries):
            found = True
            break
        if len(entries) < 100:
            break
        page += 1
    if not found:
        require(remote_candidate(api, c, branch) == result['candidate_commit'],
                'Candidate branch changed before CI dispatch; rerun synchronization')
        # Token-created events may not trigger checks. Dispatch only missing exact-head CI.
        api.request(f"/repos/{c['repository']}/actions/workflows/personal-ci.yml/dispatches", 'POST', {'ref': branch})
    compare = f"https://github.com/{c['repository']}/compare/{c['stable_branch']}...{branch}"
    return dict(result, pull_request=pr['html_url'] if pr else compare,
                pull_request_state='open' if pr else 'comparison',
                ci_dispatch='already-present' if found else 'dispatched')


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
    parser.add_argument('--compare-only',action='store_true',help='Use a comparison link instead of requesting PR write access')
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    c = config(); api = GitHub()
    release = discover(args.root,api,c)
    state_file = args.root/'custom/upstream-state.json'
    state = json.loads(state_file.read_text(encoding='utf-8')) if state_file.exists() else None
    changed_tag = moved_tag(state, release)
    classification = 'blocked' if changed_tag else classify_release(state,release)
    summary = {'release_id':release['id'],'tag':release['tag_name'],'commit':release['commit'],'status':classification}
    if not args.apply:
        if changed_tag:
            summary.update(previous_upstream_commit=state['commit'], reason='Previously processed release tag moved')
        print(json.dumps(summary,indent=2)); return
    branch = f"codex/upstream-{release['id']}" + (f"-moved-{release['commit'][:8]}" if changed_tag else '')
    head = remote_candidate(api, c, branch)
    result = read_candidate(args.root, release, branch, head) if head else None
    # An existing unmerged candidate also records a seen tag; a moved tag must
    # not be silently accepted just because main still tracks the prior release.
    if result and not changed_tag and result['commit'] != release['commit']:
        state = {'release_id': result['release_id'], 'tag': result['tag'], 'commit': result['commit'],
                 'source_baseline_commit': result['previous_source_commit']}
        changed_tag = True
        branch = f"codex/upstream-{release['id']}-moved-{release['commit'][:8]}"
        head = remote_candidate(api, c, branch)
        result = read_candidate(args.root, release, branch, head) if head else None
    if result is None:
        if classification == 'already-processed' and not changed_tag:
            print(json.dumps(summary,indent=2)); return
        git(args.root,'fetch','origin',c['stable_branch'])
        result = (prepare_moved_tag_report(args.root, f"origin/{c['stable_branch']}", release, state, branch)
                  if changed_tag else prepare_candidate(args.root,f"origin/{c['stable_branch']}",release,branch))
        git(args.root,'push','origin',f'HEAD:refs/heads/{branch}')
    require(result['commit'] == release['commit'], 'Candidate does not describe the observed tag commit')
    outcome = recover_pr_and_ci(api, c, result, allow_create=not args.compare_only)
    if args.compare_only and os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary_file:
            summary_file.write(f"### {release['tag_name']} ({outcome['status']})\n\n")
            summary_file.write(f"[Review changes]({outcome['pull_request']}) · `{outcome['candidate_commit']}`\n\n")
            for path in outcome.get('conflicts', []):
                summary_file.write('    ' + ascii(path) + '\n')
    print(json.dumps(outcome,indent=2))


if __name__ == '__main__':
    try:
        main()
    except (PolicyError, urllib.error.HTTPError) as error:
        print(f'Maintenance stopped: {error}',file=sys.stderr); sys.exit(1)
