"""Validate linked candidate receipts. Human device assertions are not automated device tests."""
import json
from pathlib import Path
from scripts.personal.policy import (config, require, validate_candidate_manifest, validate_manifest,
                                    validate_patch_report, validate_device_receipt, verify_file, sha256, SHA256)

ARTIFACTS=('personal-patches.mpp','patch-report.json','patch-inventory.json','dex-report.json')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def validate_dex_hooks(dex):
    for name in ('reelsPager','reelsRefresh','responseFiltering','permissionReminders','personalUpdater'):
        require(dex.get(name) is True,f'Final APK hook unverified: {name}')
    for name,minimum in [('upstreamNetwork',1),('upstreamFilter',1),('personalCalls',3)]:
        require(type(dex.get(name)) is int and dex[name]>=minimum,f'Final APK hook missing: {name}')


def validate_evidence(folder, c=None, released=False):
    folder=Path(folder); c=c or config()
    m=read_json(folder/c['manifest_asset']); e=read_json(folder/'candidate-evidence.json')
    (validate_manifest if released else validate_candidate_manifest)(m,c)
    require(e.get('schema')==1 and type(e.get('schema')) is int,'Malformed candidate evidence')
    require(e.get('sourceCommit')==m['sourceCommit'] and e.get('upstream')==m['upstream'], 'Evidence source mismatch')
    require(e.get('apkSha256')==m['apk']['sha256'] and e.get('versionCode')==m['apk']['versionCode'], 'Evidence APK mismatch')
    verify_file(folder/c['apk_asset'],m['apk'])
    for name in ARTIFACTS:
        digest=e.get('artifacts',{}).get(name)
        require(isinstance(digest,str) and SHA256.fullmatch(digest),f'Missing evidence digest: {name}')
        require((folder/name).is_file() and sha256(folder/name)==digest,f'Evidence asset altered: {name}')
    require(e.get('mppSha256')==e['artifacts']['personal-patches.mpp'],'Bundle digest mismatch')
    inventory=read_json(folder/'patch-inventory.json')
    require(inventory.get('sourceCommit')==m['sourceCommit'] and inventory.get('sourceDirty') is False,
            'Bundle source is stale or dirty')
    require(inventory.get('mppSha256')==e['mppSha256'] and inventory.get('personalExtension') is True,
            'Compiled extension/bundle mismatch')
    defaults=[p['name'] for p in inventory['patches'] if p.get('default') is True]
    for name in c['required_personal_patches']+c['required_upstream_patches']:
        require(defaults.count(name)==1,f'Mandatory compiled default missing: {name}')
    require(set(defaults)==set(e.get('requiredDefaults',[])), 'Evidence omitted compiled default patches')
    require(e.get('mode') in ('full','upstream-clone'), 'Unknown APK build mode')
    input_info=e['input']
    require(isinstance(input_info.get('sha256'),str) and SHA256.fullmatch(input_info['sha256']), 'Input hash missing')
    require(isinstance(input_info.get('provenance'),str) and input_info['provenance'].strip(), 'Input provenance missing')
    base_version = '.'.join(m['upstream']['tag'][1:].split('-')[:5])
    require(input_info.get('versionName')==base_version
            and m['apk']['versionName']==base_version+'-personal.'+m['customPatchVersion'],
            'APK and input versions must match the recorded upstream tag')
    input_code = input_info.get('versionCode')
    require(type(input_code) is int and 0 < input_code < m['apk']['versionCode'],
            'Candidate version must be higher than actual input version')
    if e['mode']=='upstream-clone':
        require(input_info['package']==c['package_name'] and e.get('officialInputVerified') is True,
                'Overlay base was not a verified official clone')
    else:
        require(input_info['package']=='com.instagram.android','Full build input must be stock Instagram')
    require(type(e.get('cliSigning')) is bool,'Signing provenance missing')
    validate_patch_report(read_json(folder/'patch-report.json'),c,input_info['package'],input_info['versionName'],
                          mode=e['mode'],required_defaults=defaults,cli_signing=e['cliSigning'])
    dex=read_json(folder/'dex-report.json')
    require(dex.get('sourceCommit')==m['sourceCommit'] and dex.get('apkSha256')==m['apk']['sha256'], 'DEX report is stale')
    validate_dex_hooks(dex)
    require(m['checks']['patches'] is True and m['checks']['dex'] is True, 'Candidate application gates are pending')
    if released:
        validate_device_receipt(read_json(folder/'device-attestation.json'),m)
    return m,e
