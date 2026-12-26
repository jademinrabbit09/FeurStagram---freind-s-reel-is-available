"""Own-repository promotion boundaries; CI never invents device success."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request
from scripts.personal.common import ROOT, check_cli, java_tool, run
from scripts.personal.policy import (require, SHA256, SHA40, config, validate_manifest,
                                    validate_asset_url, validate_apk_identity, sha256)
from scripts.personal.evidence import ARTIFACTS, validate_dex_hooks, validate_evidence
from scripts.personal.verify_apk import inspect_apk
from scripts.personal.verify_source import inspect_bundle

PERSONAL_TAG=re.compile(r'personal-v[0-9]+(?:-[0-9]+){4}(?:-[0-9]+)?-r[0-9]+')
ASSET_NAMES=ARTIFACTS+('candidate-evidence.json','device-attestation.json','personal-release.json',
                      'feurstagram-personal-clone.apk')


def require_approval(manifest, approved):
    require(isinstance(approved,str) and SHA256.fullmatch(approved)
            and approved==manifest['apk']['sha256'], 'Explicit approval must identify the exact tested APK SHA256')


def ensure_source_tag(api,c,m):
    """Draft releases may not create their tag yet. Pin it separately without overwrites."""
    route=f"/repos/{c['repository']}/git/ref/tags/{m['tag']}"
    try:
        ref=api.request(route)
    except urllib.error.HTTPError as error:
        if error.code!=404: raise
        ref=api.request(f"/repos/{c['repository']}/git/refs",'POST',
                        {'ref':'refs/tags/'+m['tag'],'sha':m['sourceCommit']})
    obj=ref.get('object',{})
    for _ in range(4):
        if obj.get('type')!='tag': break
        ident=obj.get('sha'); require(isinstance(ident,str) and SHA40.fullmatch(ident),'Invalid annotated tag SHA')
        obj=api.request(f"/repos/{c['repository']}/git/tags/{ident}").get('object',{})
    require(obj.get('type')=='commit' and obj.get('sha')==m['sourceCommit'],
            'Personal release tag already identifies another source; do not overwrite it')


def require_stable_source(c,source):
    run(['git','fetch','origin','--no-tags',c['stable_branch']])
    # FETCH_HEAD identifies the reviewed stable source; no local branch is reset.
    run(['git','merge-base','--is-ancestor',source,'FETCH_HEAD'])


def require_source_ci(api,c,source):
    require(isinstance(source,str) and SHA40.fullmatch(source),'Source CI needs an exact source SHA')
    response=api.request(f"/repos/{c['repository']}/actions/workflows/personal-ci.yml/runs?head_sha={source}&per_page=100")
    matching=[r for r in response.get('workflow_runs',[]) if r.get('head_sha')==source
              and r.get('path')=='.github/workflows/personal-ci.yml']
    require(bool(matching),'No personal source CI for the exact candidate commit')
    latest=max(matching,key=lambda r:(r.get('id',0),r.get('run_attempt',0)))
    require(latest.get('status')=='completed' and latest.get('conclusion')=='success',
            'Latest exact-commit source CI is pending or failed')
    require(str(latest.get('html_url','')).startswith(f"https://github.com/{c['repository']}/actions/runs/"),
            'Source CI belongs to another repository')
    run_id, attempt = latest.get('id'), latest.get('run_attempt')
    require(type(run_id) is int and run_id > 0 and type(attempt) is int and attempt > 0,
            'Cannot identify exact source CI attempt')
    details = api.request(f"/repos/{c['repository']}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    for name in ('Personal source tests', 'Personal compiled patches'):
        jobs = [job for job in details.get('jobs', []) if job.get('name') == name]
        require(len(jobs) == 1 and jobs[0].get('head_sha') == source
                and jobs[0].get('status') == 'completed' and jobs[0].get('conclusion') == 'success',
                f'Exact source CI did not complete a successful {name} job')
    return latest


def require_environment(api,c):
    response=api.request(f"/repos/{c['repository']}/environments/personal-release")
    owner=c['repository'].split('/')[0].lower()
    reviewers=[entry for rule in response.get('protection_rules',[]) if rule.get('type')=='required_reviewers'
               for entry in rule.get('reviewers',[]) if entry.get('type')=='User'
               and str(entry.get('reviewer',{}).get('login','')).lower()==owner]
    require(bool(reviewers),'personal-release environment needs the repository owner as required reviewer')
    require(response.get('can_admins_bypass') is False,'Disable administrator bypass for personal-release')


def releases(api,c):
    # GitHub's by-tag endpoint can return 404 for an existing unpublished draft.
    for page in range(1,101):
        items=api.request(f"/repos/{c['repository']}/releases?per_page=100&page={page}")
        require(isinstance(items,list),'Malformed personal releases API response')
        yield from items
        if len(items)<100:
            return
    raise ValueError('Too many releases; review the release ledger before publishing')


def find_release(api,c,tag):
    matches=[r for r in releases(api,c) if r['tag_name']==tag]
    require(len(matches)<=1,'Ambiguous release tag')
    return matches[0] if matches else None


def release_path(release,c):
    """Keep the pinned git tag separate from GitHub's temporary draft URL."""
    require(type(release.get('id')) is int and release['id']>0,'Malformed release ID')
    prefix=f"https://github.com/{c['repository']}/releases/tag/"
    url=release.get('html_url')
    require(isinstance(url,str) and url.startswith(prefix),'Release is outside the personal repository')
    path=url[len(prefix):]
    if path!=release['tag_name']:
        require(release.get('draft') is True and re.fullmatch(r'untagged-[0-9a-f]{20}',path),
                'Unexpected release path')
    return path


def validate_release_record(release,c,tag,draft):
    require(isinstance(tag,str) and PERSONAL_TAG.fullmatch(tag),'Unsupported personal release tag')
    require(isinstance(release,dict),'Missing personal release')
    require(release.get('tag_name')==tag and release.get('draft') is draft
            and release.get('prerelease') is False,'Wrong release tag/channel/state')
    release_path(release,c)


def asset_record(release,c,name):
    require(name in ASSET_NAMES or (name=='inspection.zip' and release.get('draft') is True
            and re.fullmatch(r'ci-unsigned-[0-9a-f]{40}',release['tag_name'])), 'Unsupported release asset')
    matches=[a for a in release.get('assets',[]) if a.get('name')==name]
    require(len(matches)==1,f'Missing/ambiguous release asset: {name}')
    asset=matches[0]; ident=asset.get('id')
    require(type(ident) is int and ident>0 and asset.get('state')=='uploaded','Asset upload incomplete')
    require(type(asset.get('size')) is int and asset['size']>0,'Empty release asset')
    require(asset.get('url')==f"https://api.github.com/repos/{c['repository']}/releases/assets/{ident}",
            'Asset API points outside the personal repository')
    validate_asset_url(asset.get('browser_download_url'),
                       {'repository':c['repository'],'tag':release_path(release,c)},name)
    return asset


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,request,fp,code,msg,headers,newurl): return None


def download_asset(api,c,release,name,destination):
    """Handle GitHub's 200/302 asset API without forwarding tokens to storage."""
    asset=asset_record(release,c,name)
    limit=1024*1024*1024 if name.endswith(('.apk','.mpp','.zip')) else 8*1024*1024
    require(asset['size']<=limit,'Asset exceeds allowed size')
    destination=Path(destination); destination.parent.mkdir(parents=True,exist_ok=True)
    url=asset['url']; opener=urllib.request.build_opener(NoRedirect)
    headers={'Accept':'application/octet-stream','User-Agent':'Feurstagram-Personal-Maintenance'}
    if api.token: headers['Authorization']='Bearer '+api.token
    response=None
    for _ in range(4):
        request=urllib.request.Request(url,headers=headers)
        try:
            response=opener.open(request,timeout=30); break
        except urllib.error.HTTPError as error:
            if error.code not in (301,302,303,307,308): raise
            target=urllib.parse.urljoin(url,error.headers.get('Location',''))
            parsed=urllib.parse.urlsplit(target)
            require(parsed.scheme=='https' and parsed.hostname in ('github.com','release-assets.githubusercontent.com',
                    'objects.githubusercontent.com') and parsed.port in (None,443) and not parsed.username
                    and not parsed.password,'Untrusted release asset redirect')
            headers.pop('Authorization',None); url=target
    require(response is not None,'Too many asset redirects')
    try:
        size=0
        with response, destination.open('xb') as stream:
            while block:=response.read(131072):
                size+=len(block); require(size<=asset['size'],'Release asset exceeds declared size'); stream.write(block)
        require(size==asset['size'],'Truncated release asset')
        digest=asset.get('digest')
        if digest is not None:
            require(digest=='sha256:'+sha256(destination),'GitHub asset digest mismatch')
    except Exception:
        destination.unlink(missing_ok=True); raise
    return asset


def release_manifest(api,c,release):
    import tempfile
    root=ROOT/'build/personal/downloads'; root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        file=Path(tmp)/c['manifest_asset']; download_asset(api,c,release,c['manifest_asset'],file)
        return json.loads(file.read_text(encoding='utf-8'))


def published_floor(api,c):
    floor=c['installed_version_code_floor']
    for release in releases(api,c):
        if release.get('draft') or release.get('prerelease') or not str(release.get('tag_name','')).startswith('personal-'):
            continue
        validate_release_record(release,c,release['tag_name'],draft=False)
        m=release_manifest(api,c,release)
        history=dict(c,patch_version=m.get('customPatchVersion'))
        validate_manifest(m,history)
        require(m['tag']==release['tag_name'],'Published manifest tag mismatch')
        floor=max(floor,m['apk']['versionCode'])
    return floor


def inspect_dex(apk,cli,out,java_home=None):
    cli=check_cli(cli); apk=Path(apk).resolve(); out=Path(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    scratch=ROOT/'build/personal/tmp'; scratch.mkdir(parents=True,exist_ok=True)
    run([java_tool('java',java_home),f'-Djava.io.tmpdir={scratch}','-cp',cli,
                ROOT/'tests/InspectPersonalDex.java',apk,out])
    return {key:(value=='true' if value in ('true','false') else int(value))
            for line in out.read_text(encoding='utf-8').splitlines() for key,value in [line.split('=',1)]}


def reverify_candidate(folder,c,cli,sdk=None,java_home=None,released=False):
    """Re-read actual signer/manifest/DEX and production MPP, not only JSON receipts."""
    folder=Path(folder); m,e=validate_evidence(folder,c,released=released)
    validate_apk_identity(inspect_apk(folder/c['apk_asset'],sdk,java_home),m)
    scratch=ROOT/'build/personal/reverification'; scratch.mkdir(parents=True,exist_ok=True)
    inventory=inspect_bundle(folder/'personal-patches.mpp',cli,scratch/'patch-inventory.json',java_home)
    original=json.loads((folder/'patch-inventory.json').read_text(encoding='utf-8'))
    require(inventory['patches']==original['patches'],'Compiled inventory differs from candidate receipt')
    dex=inspect_dex(folder/c['apk_asset'],cli,scratch/'dex.properties',java_home)
    validate_dex_hooks(dex)
    original=json.loads((folder/'dex-report.json').read_text(encoding='utf-8'))
    require(all(original.get(k)==v for k,v in dex.items()),'Actual APK DEX differs from candidate receipt')
    return m,e


def upload_asset(api,c,release,file):
    file=Path(file); name=file.name
    require(name in ASSET_NAMES or (name=='inspection.zip' and release.get('draft') is True
            and re.fullmatch(r'ci-unsigned-[0-9a-f]{40}',release['tag_name'])), 'Unsupported upload asset')
    upload=f"https://uploads.github.com/repos/{c['repository']}/releases/{release['id']}/assets"
    require(release.get('upload_url')==upload+'{?name,label}','Unexpected GitHub upload host/repository')
    require(api.token,'Authenticated own-repository token required for draft assets')
    headers={'Accept':'application/vnd.github+json','Content-Type':'application/octet-stream',
             'Authorization':'Bearer '+api.token,'User-Agent':'Feurstagram-Personal-Maintenance'}
    request=urllib.request.Request(upload+'?name='+urllib.parse.quote(name,safe=''),
                                  data=file.read_bytes(),headers=headers,method='POST')
    with urllib.request.build_opener(NoRedirect).open(request,timeout=120) as response:
        result=json.loads(response.read(1024*1024))
    require(result.get('state')=='uploaded' and result.get('size')==file.stat().st_size,'Draft upload incomplete')
    require(result.get('digest')=='sha256:'+sha256(file),'Uploaded asset digest mismatch')
    return result
