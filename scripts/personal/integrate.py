"""Advance main only after the owner approves the comparison on the protected environment."""
import json
import os
import re
from scripts.personal import policy
from scripts.personal.common import run, git_head
from scripts.personal.promotion import require_source_ci
from scripts.personal.sync_upstream import GitHub, discover
from scripts.personal.common import ROOT


def integrate():
    c = policy.config()
    api = GitHub()
    repo = '/repos/' + c['repository']
    source = os.environ['SOURCE']
    branch = os.environ['BRANCH']
    base = git_head()
    require = policy.require
    require(os.environ.get('GITHUB_REF')=='refs/heads/main' and os.environ['GITHUB_SHA']==base
            and os.environ['GITHUB_REPOSITORY']==c['repository'], 'Review must run on main')
    require(policy.SHA40.fullmatch(source) and re.fullmatch(r'codex/upstream-[0-9]+',branch), 'Unexpected source')
    require(api.request(repo+'/git/ref/heads/'+branch)['object']['sha']==source,'Candidate moved')
    require(api.request(repo+'/git/ref/heads/main')['object']['sha']==base,'Reviewed base changed')
    require_source_ci(api,c,source)
    run(['git','merge-base','--is-ancestor',base,source])
    release = discover(ROOT,api,c)
    require(branch=='codex/upstream-'+str(release['id']), 'Another upstream release is current')
    run(['git','merge-base','--is-ancestor',release['commit'],source])
    state = json.loads(run(['git','show',source+':custom/upstream-state.json']))
    record = json.loads(run(['git','show',source+':custom/updates/'+str(release['id'])+'.json']))
    for data in (state,record):
        require(data['commit']==release['commit'] and data['tag']==release['tag_name']
                and data['release_id']==release['id'],'Release metadata mismatch')
    require(record['status']=='merged' and not record['conflicts'] and record['previous_source_commit']==base,
            'Only clean candidates from this exact main commit are eligible')
    paths = ['.github/workflows','.github/actions','scripts/personal','custom/config.json','custom/public-build',
             'gradle','gradlew','gradlew.bat','tests/InspectPersonalDex.java','tests/InspectPersonalBundle.java',
             'extensions/extension/src/main/java/com/feurstagram/extension/personal']
    require(not run(['git','diff','--name-only',base,source,'--',*paths]).strip(),'Review controller changes separately')
    api.request(repo+'/git/refs/heads/main','PATCH',{'sha':source,'force':False})
    # GITHUB_TOKEN updates do not recursively start CI, so explicitly dispatch it.
    api.request(repo+'/actions/workflows/personal-ci.yml/dispatches','POST',{'ref':'main'})


if __name__=='__main__':
    integrate()
