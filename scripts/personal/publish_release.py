"""Reverify a complete personal draft; publication requires a protected manual run."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
if __package__ in (None,''): sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from scripts.personal.policy import PolicyError,config,require,validate_manifest
from scripts.personal.sync_upstream import GitHub
from scripts.personal.common import ROOT,run
from scripts.personal.promotion import (PERSONAL_TAG,validate_release_record,ASSET_NAMES,download_asset,
    reverify_candidate,require_approval,require_source_ci,require_environment,published_floor)
from scripts.personal.promotion import find_release,require_stable_source


def publish(api,c,tag,approved,cli,publish=False,sdk=None,java_home=None):
    require(isinstance(tag,str) and PERSONAL_TAG.fullmatch(tag),'Malformed personal draft tag')
    release=find_release(api,c,tag)
    validate_release_record(release,c,tag,draft=True)
    root=ROOT/'build/personal/publication'; root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder=Path(tmp)
        for name in ASSET_NAMES: download_asset(api,c,release,name,folder/name)
        m,e=reverify_candidate(folder,c,cli,sdk,java_home,released=True)
        require(m['tag']==tag,'Downloaded manifest identifies another release')
        require(release.get('target_commitish')==m['sourceCommit'],'Draft source differs from tested source')
        require_approval(m,approved); require_source_ci(api,c,m['sourceCommit'])
        require_stable_source(c,m['sourceCommit'])
        require(api.request(f"/repos/{c['repository']}/commits/{m['sourceCommit']}").get('sha')==m['sourceCommit'],
                'Published source commit is unavailable')
        # Tag must point to source tested by CI, including annotated tags.
        run(['git','fetch','origin','--no-tags',f'refs/tags/{tag}'])
        require(run(['git','rev-parse','FETCH_HEAD^{commit}']).strip()==m['sourceCommit'],'Release tag source moved')
        validate_manifest(m,c,published_floor(api,c))
        require_environment(api,c)
        if publish:
            require(os.environ.get('GITHUB_ACTIONS')=='true'
                    and os.environ.get('GITHUB_REPOSITORY')==c['repository']
                    and os.environ.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
                    and os.environ.get('GITHUB_REF')==f"refs/heads/{c['stable_branch']}",
                    'Publication requires the protected main-branch manual GitHub Actions run')
            # Re-read state after validation. No overwrite of a concurrently published release.
            current=api.request(f"/repos/{c['repository']}/releases/{release['id']}")
            validate_release_record(current,c,tag,draft=True)
            require(current['id']==release['id'] and current['html_url']==release['html_url']
                    and current.get('target_commitish')==m['sourceCommit'],'Draft identity changed during verification')
            require(current.get('assets')==release.get('assets'),'Draft assets changed during verification')
            result=api.request(f"/repos/{c['repository']}/releases/{release['id']}",'PATCH',
                        {'draft':False,'prerelease':False,'make_latest':'true'})
            validate_release_record(result,c,tag,draft=False)
            require(result['id']==release['id'],'Unexpected published release ID')
            return result['html_url']
    return f"https://github.com/{c['repository']}/releases"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag',required=True); parser.add_argument('--apk-sha256',required=True)
    parser.add_argument('--publish',action='store_true'); parser.add_argument('--ci-required',action='store_true')
    parser.add_argument('--cli',type=Path,default=ROOT/'tools/morphe-desktop-1.18.1-all.jar')
    parser.add_argument('--sdk',type=Path); parser.add_argument('--java-home',type=Path)
    args=parser.parse_args()
    # Exact-source CI is mandatory in every mode; the flag is an explicit workflow reminder.
    print(publish(GitHub(),config(),args.tag,args.apk_sha256,args.cli,args.publish,args.sdk,args.java_home))


if __name__=='__main__':
    try: main()
    except (PolicyError,OSError,ValueError) as error:
        print(f'Publication stopped; previous stable release retained: {error}',file=sys.stderr); sys.exit(1)
