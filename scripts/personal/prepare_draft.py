"""Prepare an own-repository draft only after exact-APK phone testing and source CI."""
import argparse
import json
from pathlib import Path
import sys
import urllib.error
if __package__ in (None,''): sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from scripts.personal.policy import PolicyError,config,require,validate_manifest,validate_device_receipt
from scripts.personal.evidence import read_json
from scripts.personal.sync_upstream import GitHub
from scripts.personal.promotion import (reverify_candidate,require_approval,require_source_ci,published_floor,
                                       ASSET_NAMES,upload_asset,validate_release_record,asset_record,
                                       require_stable_source,ensure_source_tag)
from scripts.personal.common import ROOT,run,source_dirty


def prepare(folder,approved,api,c,cli,sdk=None,java_home=None):
    require(not source_dirty(),'Commit reviewed source before preparing a draft')
    m,e=reverify_candidate(folder,c,cli,sdk,java_home)
    require_approval(m,approved)
    validate_device_receipt(read_json(folder/'device-attestation.json'),m)
    ci=require_source_ci(api,c,m['sourceCommit'])
    require_stable_source(c,m['sourceCommit'])
    require(api.request(f"/repos/{c['repository']}/commits/{m['sourceCommit']}").get('sha')==m['sourceCommit'],
            'Candidate source is not available in the personal repository')
    floor=published_floor(api,c)
    m['checks']['sourceCi']=True; m['checks']['device']=True
    validate_manifest(m,c,floor)
    # Persist true gates only after their independent proof succeeds.
    (folder/c['manifest_asset']).write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8')
    ensure_source_tag(api,c,m)
    try:
        release=api.request(f"/repos/{c['repository']}/releases/tags/{m['tag']}")
        validate_release_record(release,c,m['tag'],draft=True)
    except urllib.error.HTTPError as error:
        if error.code!=404: raise
        release=api.request(f"/repos/{c['repository']}/releases",'POST',{
            'tag_name':m['tag'],'target_commitish':m['sourceCommit'],'name':m['apk']['versionName'],
            'draft':True,'prerelease':False,'make_latest':'false',
            'body':f"Personal candidate from {m['sourceCommit']}. Upstream {m['upstream']['tag']} at {m['upstream']['commit']}.\n"
                   f"APK SHA256: {m['apk']['sha256']}\nExact-source CI: {ci['html_url']}\n"
                   "The owner attested all required device checks for these exact APK bytes. Publication requires the protected manual workflow.\n"})
    validate_release_record(release,c,m['tag'],draft=True)
    # Resume partial uploads; never replace an existing or published asset.
    for name in ASSET_NAMES:
        existing=[a for a in release.get('assets',[]) if a.get('name')==name]
        if existing:
            asset=asset_record(release,c,name)
            from scripts.personal.policy import sha256
            require(asset.get('digest')=='sha256:'+sha256(folder/name),'Existing draft asset differs; resolve manually')
        else:
            upload_asset(api,c,release,folder/name)
    return release['html_url']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate',type=Path,required=True)
    parser.add_argument('--approve',required=True,help='SHA256 of the exact APK personally tested')
    parser.add_argument('--cli',type=Path,default=ROOT/'tools/morphe-desktop-1.18.1-all.jar')
    parser.add_argument('--sdk',type=Path); parser.add_argument('--java-home',type=Path)
    args=parser.parse_args()
    print(prepare(args.candidate.resolve(),args.approve,GitHub(),config(),args.cli,args.sdk,args.java_home))


if __name__=='__main__':
    try: main()
    except (PolicyError,OSError,ValueError) as error:
        print(f'Draft preparation stopped: {error}',file=sys.stderr); sys.exit(1)
