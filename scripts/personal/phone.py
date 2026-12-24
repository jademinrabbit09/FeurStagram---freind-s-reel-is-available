"""Transport an inspected main build via a draft. No APK goes to public Actions artifacts."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from types import SimpleNamespace
from zipfile import ZipFile

from scripts.personal import cloud_apk, policy
from scripts.personal.build_candidate import (candidate_manifest, inspect_dex, save_candidate,
    signing_command, validate_input, verify_official_input)
from scripts.personal.common import ROOT, check_cli, git_head, run
from scripts.personal.evidence import read_json, validate_evidence
from scripts.personal.policy import require, sha256
from scripts.personal.promotion import (ASSET_NAMES, asset_record, download_asset, ensure_source_tag,
    published_floor, require_source_ci, upload_asset)
from scripts.personal.sync_upstream import GitHub
from scripts.personal.verify_apk import inspect_apk, sdk_tools

STAGE_FILES = ('inspection.json','aligned.apk','patch-report.json','patch-inventory.json','personal-patches.mpp')
C = policy.config()
REPO = C['repository']
BASE = '/repos/' + REPO
WORK = ROOT/'.personal-local'/'phone'
CLI = ROOT/'tools/morphe-desktop-1.18.1-all.jar'


def next_code(base, stable, tags):
    previous = [int(t[11:]) for t in tags if re.fullmatch(r'phone-test-[1-9][0-9]{0,9}', t)]
    code = max([386421781, base, stable] + previous) + 1
    require(code <= 2100000000, 'Version space exhausted')
    return code


def attest(m, form, owner):
    require(form['approved'] == m['apk']['sha256'], 'Confirm the exact downloaded APK')
    require(all(form.get(k) == 'true' for k in ('reels','surfaces','reminders')), 'Complete the phone checklist')
    result = policy.device_receipt_template(m)
    result.update(tester=owner, device='Owner-confirmed physical Android phone',
                  testedAt=datetime.now(timezone.utc).isoformat(),
                  results=dict.fromkeys(policy.DEVICE_CHECKS, True))
    policy.validate_device_receipt(result, m)
    return result


def check_names(names):
    require(sorted(names)==sorted(STAGE_FILES), 'Unexpected, missing or duplicate stage files')


def verify_main(api):
    require(os.environ.get('GITHUB_REPOSITORY') == REPO and os.environ.get('GITHUB_REF') == 'refs/heads/main'
            and os.environ.get('GITHUB_SHA') == git_head(), 'Only reviewed main can prepare a phone test')
    require(api.request(BASE+'/git/ref/heads/main')['object']['sha']==git_head(), 'Source superseded')
    require_source_ci(api, C, git_head())


def releases(api):
    for page in range(1, 101):
        items = api.request(BASE+f'/releases?per_page=100&page={page}')
        require(isinstance(items,list),'Invalid release history')
        yield from items
        if len(items)<100:
            return
    raise policy.PolicyError('Review release history size')


def draft(api, tag, source, title=None):
    require(re.fullmatch('ci-unsigned-[0-9a-f]{40}|phone-test-[1-9][0-9]{0,9}',tag), 'Unsupported private tag')
    matches = [r for r in releases(api) if r['tag_name']==tag]
    require(len(matches)<=1, 'Ambiguous draft')
    if not matches:
        require(title is not None, 'Missing private build')
        ensure_source_tag(api,C,dict(tag=tag,sourceCommit=source))
        release = api.request(BASE+'/releases','POST',dict(tag_name=tag, target_commitish=source,
            name=title, draft=True, prerelease=True, make_latest='false',
            body='Private staging only. Do not publish this draft.'))
    else:
        release = matches[0]
    require(release['draft'] is True and release['prerelease'] is True and release['tag_name']==tag
            and release['target_commitish']==source and
            release['html_url']==f'https://github.com/{REPO}/releases/tag/{tag}', 'Unexpected draft identity')
    require(api.request(BASE+'/git/ref/tags/'+tag)['object']['sha']==source,'Draft source changed')
    return release


def output(key,value):
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as out:
        print(f'{key}={value}',file=out)


def plan(api):
    verify_main(api)
    history = list(releases(api))
    for r in history:
        if (r['target_commitish']==git_head() and re.fullmatch('phone-test-[0-9]+',r['tag_name'])
                and r.get('body') and 'Phone test ready' in r['body']):
            ready = 'phone-ready-'+r['tag_name'][11:]
            require(api.request(BASE+'/git/ref/tags/'+ready)['object']['sha']==git_head(),
                    'Phone hint missing or moved')
            print('Phone build already delivered for this source')
            return
    tags = [r['tag_name'] for r in history if r['target_commitish']!=git_head()]
    floor = next_code(0,published_floor(api,C),tags)-1
    output('floor',floor)
    output('needed','yes')


def build():
    cloud_apk.main(WORK/'stage', int(os.environ['BUILD_FLOOR']))
    with ZipFile(WORK/'inspection.zip','x') as archive:
        for name in STAGE_FILES:
            archive.write(WORK/'stage'/name,name)


def stage(api):
    verify_main(api)
    tag = 'ci-unsigned-'+git_head()
    item = draft(api,tag,git_head(),'CI internal · unsigned · do not install or publish')
    file = WORK/'inspection.zip'
    if not item['assets']:
        upload_asset(api,C,item,file)
        item = draft(api,tag,git_head())
    asset = asset_record(item,C,file.name)
    digest = asset['digest'].removeprefix('sha256:')
    require(policy.SHA256.fullmatch(digest),'No upload checksum')
    if sha256(file)!=digest:
        # Resume a previous upload only when the actual APK and provenance match.
        original = WORK/'previous.zip'
        download_asset(api,C,item,file.name,original)
        with ZipFile(original) as z:
            check_names(z.namelist())
            require(z.getinfo('inspection.json').file_size < 65536 and
                    json.loads(z.read('inspection.json')) == read_json(WORK/'stage/inspection.json'),
                    'Previous stage differs. Do not sign a stale candidate.')
    output('digest',digest)
    print('Review source',git_head(),'and inspection archive',digest)


def receive(api):
    verify_main(api)
    item = draft(api,'ci-unsigned-'+git_head(),git_head())
    WORK.mkdir(parents=True,exist_ok=False)
    file = WORK/'inspection.zip'
    download_asset(api,C,item,file.name,file)
    require(sha256(file)==os.environ['APPROVED_ARCHIVE'], 'Stage changed after review')
    with ZipFile(file) as z:
        check_names(z.namelist())
        for name in STAGE_FILES:
            info = z.getinfo(name)
            limit = 1024**3 if name=='aligned.apk' else 16*1024**2
            require(0 < info.file_size <= limit and info.compress_type==0, 'Unrecognized stage member')
            with z.open(name) as src, (WORK/name).open('xb') as dest:
                shutil.copyfileobj(src,dest)
    receipt = read_json(WORK/'inspection.json')
    code = receipt['version']
    state = read_json(ROOT/'custom/upstream-state.json')
    require(receipt['source']==git_head() and receipt['tag']==state['tag'] and
            sha256(WORK/'aligned.apk')==receipt['hash'], 'Inspection source or input mismatch')
    info = receipt['asset']
    official = api.request('/repos/'+C['upstream_repository']+'/releases/tags/'+state['tag'])
    verify_official_input(official,state,C,info['digest'].removeprefix('sha256:'),
                          info['browser_download_url'],info['size'])
    validate_input(receipt['input'],state,C,code,published_floor(api,C),'upstream-clone')
    other = [r['tag_name'] for r in releases(api) if r['target_commitish']!=git_head()]
    require(code >= next_code(0,0,other),'Newer phone candidate exists')
    manifest = candidate_manifest(C,state,git_head(),receipt['input'],WORK/'aligned.apk',code)
    policy.validate_apk_contents(inspect_apk(WORK/'aligned.apk',verify_signature=False),manifest)
    policy.validate_patch_report(read_json(WORK/'patch-report.json'),C,C['package_name'],
        receipt['input']['versionName'],'upstream-clone',cli_signing=False)
    inspect_dex(WORK/'aligned.apk',check_cli(CLI),WORK/'before-signing.json',git_head())


def sign():
    # No Gradle, candidate code, network token or extra tools in the secret-bearing step.
    require(os.environ.get('GITHUB_REF')=='refs/heads/main' and os.environ.get('GITHUB_REPOSITORY')==REPO,
            'Unexpected signing context')
    secret = os.environ.pop('SIGNING_PASSWORD')
    p12 = base64.b64decode(os.environ.pop('SIGNING_P12'),validate=True)
    require(len(secret)>=32 and len(p12)>100,'Signing secrets unavailable')
    env = dict(os.environ, PERSONAL_KEYSTORE_PASSWORD=secret, PERSONAL_KEY_PASSWORD=secret)
    require(sha256(WORK/'aligned.apk')==read_json(WORK/'inspection.json')['hash'],'Signing input changed')
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        key = Path(tmp)/'key.p12'
        key.write_bytes(p12)
        run(signing_command(sdk_tools(),check_cli(CLI),key,'Morphe',WORK/'aligned.apk',WORK/C['apk_asset']),env=env)


def verify():
    r = read_json(WORK/'inspection.json')
    state = read_json(ROOT/'custom/upstream-state.json')
    apk = WORK/C['apk_asset']
    run([sdk_tools()['zipalign'],'-c','-P','16','4',apk])
    manifest = candidate_manifest(C,state,git_head(),r['input'],apk,r['version'])
    policy.validate_apk_identity(inspect_apk(apk),manifest)
    inspect_dex(apk,check_cli(CLI),WORK/'dex-report.json',git_head())
    inventory = read_json(WORK/'patch-inventory.json')
    defaults = [p['name'] for p in inventory['patches'] if p['default']]
    args = SimpleNamespace(mode='upstream-clone',input_sha256=r['asset']['digest'][7:],
        input_provenance=r['asset']['browser_download_url'],version_code=r['version'])
    manifest['checks']['sourceCi']=True
    save_candidate(WORK,manifest,C,args,inventory,defaults,r['asset'],r['input'],git_head())


def deliver(api):
    verify_main(api)
    m,_ = validate_evidence(WORK,C)
    require(m['sourceCommit']==git_head() and not m['checks']['device'],'Unexpected release state')
    code = m['apk']['versionCode']
    tag = f'phone-test-{code}'
    item = draft(api,tag,git_head(),f'FeurStagram {code} · 기기 확인용 · 공개 금지')
    for name in ASSET_NAMES:
        if not any(a['name']==name for a in item['assets']):
            upload_asset(api,C,item,WORK/name)
    item = draft(api,tag,git_head())
    for name in ASSET_NAMES:
        require(asset_record(item,C,name)['digest']=='sha256:'+sha256(WORK/name),'Draft upload mismatch')
    message = (f"Phone test ready · 기기 확인용입니다. Publish release를 누르지 마세요.\n\n"
               f"[APK 다운로드]({asset_record(item,C,C['apk_asset'])['browser_download_url']})\n\n"
               f"SHA-256 \x60{m['apk']['sha256']}\x60\n\n"
               f"[기기 확인 후 정식 배포 승인](https://github.com/{REPO}/actions/workflows/publish-personal-release.yml)")
    ensure_source_tag(api,C,dict(tag=f'phone-ready-{code}',sourceCommit=git_head()))
    api.request(BASE+f"/releases/{item['id']}",'PATCH',{'body':message})
    print(item['html_url'])
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as out:
        print(message,file=out)


def promote(api):
    from scripts.personal.prepare_draft import prepare
    from scripts.personal.publish_release import publish
    owner = REPO.split('/')[0]
    require(os.environ.get('GITHUB_ACTOR')==owner and os.environ.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and os.environ.get('GITHUB_REF')=='refs/heads/main','Owner confirmation on main required')
    tag = os.environ['PHONE_TAG']
    require(re.fullmatch(r'phone-test-[1-9][0-9]{0,9}',tag),'Not a phone test')
    source = api.request(BASE+'/git/ref/tags/'+tag)['object']['sha']
    item = draft(api,tag,source)
    WORK.mkdir(parents=True,exist_ok=False)
    for name in ASSET_NAMES:
        download_asset(api,C,item,name,WORK/name)
    m,_ = validate_evidence(WORK,C)
    require(m['sourceCommit']==source and tag=='phone-test-'+str(m['apk']['versionCode']),'Test mismatch')
    form = {k:os.environ[k.upper()] for k in ('approved','reels','surfaces','reminders')}
    receipt = attest(m,form,owner)
    (WORK/'device-attestation.json').write_text(json.dumps(receipt),encoding='utf-8')
    prepare(WORK,form['approved'],api,C,CLI)
    print(publish(api,C,m['tag'],form['approved'],CLI,publish=True))


if __name__=='__main__':
    action = sys.argv[1]
    if action in ('build','sign','verify'):
        {'build':build,'sign':sign,'verify':verify}[action]()
    else:
        {'plan':plan,'stage':stage,'receive':receive,'deliver':deliver,'promote':promote}[action](GitHub())
