"""Promotion must bind approval, source CI, environment and APK bytes."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.personal import policy
from scripts.personal.evidence import ARTIFACTS, validate_evidence
from test_personal_maintenance import CONFIG, TMP_ROOT, manifest, report
try:
    from scripts.personal import promotion
except ImportError:
    promotion = None


class FakeAPI:
    def __init__(self, response): self.response=response; self.calls=[]
    def request(self, route, method='GET', body=None):
        self.calls.append((route,method,body))
        if '/attempts/2/jobs' in route:
            return copy.deepcopy(self.response.get('jobs', {}))
        return copy.deepcopy(self.response)


class PromotionPolicyTest(unittest.TestCase):
    def setUp(self): self.assertIsNotNone(promotion, 'Promotion controls missing')

    def test_source_ci_requires_exact_sha_latest_completed_success(self):
        sha='a'*40
        run={'id':20,'run_attempt':2,'head_sha':sha,'status':'completed','conclusion':'success',
             'path':'.github/workflows/personal-ci.yml','html_url':'https://github.com/'+CONFIG['repository']+'/actions/runs/20'}
        jobs=[dict(name=name, head_sha=sha, status='completed', conclusion='success')
              for name in ('Personal source tests','Personal compiled patches')]
        api=FakeAPI({'workflow_runs':[run], 'jobs':{'jobs':jobs}})
        self.assertEqual(promotion.require_source_ci(api,CONFIG,sha)['id'],20)
        self.assertTrue(any('/attempts/2/jobs' in route for route,_,_ in api.calls))
        for change in [{'head_sha':'b'*40},{'status':'queued'},{'conclusion':'failure'},
                       {'path':'.github/workflows/other.yml'}]:
            with self.subTest(change=change),self.assertRaises(policy.PolicyError):
                promotion.require_source_ci(FakeAPI({'workflow_runs':[dict(run,**change)]}),CONFIG,sha)
        with self.assertRaises(policy.PolicyError):
            promotion.require_source_ci(FakeAPI({'workflow_runs':[run,dict(run,id=21,conclusion='failure')]}),CONFIG,sha)
        for incomplete in [[], jobs[:1], [jobs[0],dict(jobs[1],conclusion='skipped')],
                           [jobs[0],dict(jobs[1],head_sha='b'*40)]]:
            with self.subTest(jobs=incomplete), self.assertRaises(policy.PolicyError):
                promotion.require_source_ci(FakeAPI({'workflow_runs':[run], 'jobs':{'jobs':incomplete}}),CONFIG,sha)

    def test_environment_requires_owner_as_reviewer_and_no_admin_bypass(self):
        valid={'protection_rules':[{'type':'required_reviewers','reviewers':[
            {'type':'User','reviewer':{'login':'jademinrabbit09'}}]}],'can_admins_bypass':False}
        promotion.require_environment(FakeAPI(valid),CONFIG)
        for item in [{},{'protection_rules':[]},dict(valid,can_admins_bypass=True),
                     {'protection_rules':[{'type':'required_reviewers','reviewers':[
                         {'type':'User','reviewer':{'login':'someone-else'}}]}],'can_admins_bypass':False}]:
            with self.subTest(item=item),self.assertRaises(policy.PolicyError):
                promotion.require_environment(FakeAPI(item),CONFIG)

    def test_approval_is_exact_hash_and_not_a_tag(self):
        m=manifest(); promotion.require_approval(m,m['apk']['sha256'])
        for value in [None,'a'*64,m['tag'],'--anything']:
            with self.subTest(value=value),self.assertRaises(policy.PolicyError):
                promotion.require_approval(m,value)

    def test_release_ownership_and_draft_asset_identity(self):
        m=manifest(); release={'id':1,'tag_name':m['tag'],'draft':True,'prerelease':False,
            'html_url':f"https://github.com/{CONFIG['repository']}/releases/tag/{m['tag']}"}
        promotion.validate_release_record(release,CONFIG,m['tag'],draft=True)
        for changes in [{'draft':False},{'prerelease':True},{'html_url':release['html_url'].replace(CONFIG['repository'],CONFIG['upstream_repository'])}]:
            with self.assertRaises(policy.PolicyError):
                promotion.validate_release_record(dict(release,**changes),CONFIG,m['tag'],draft=True)
        asset={'id':9,'name':CONFIG['apk_asset'],'size':3,'state':'uploaded',
               'url':f"https://api.github.com/repos/{CONFIG['repository']}/releases/assets/9",
               'browser_download_url':f"https://github.com/{CONFIG['repository']}/releases/download/{m['tag']}/{CONFIG['apk_asset']}"}
        release['assets']=[asset]
        self.assertEqual(promotion.asset_record(release,CONFIG,CONFIG['apk_asset'])['id'],9)
        release['assets'].append(asset)
        with self.assertRaises(policy.PolicyError): promotion.asset_record(release,CONFIG,CONFIG['apk_asset'])

    def test_draft_lookup_checks_all_pages_and_keeps_public_urls_canonical(self):
        m=manifest()
        draft=dict(id=7,tag_name=m['tag'],draft=True,prerelease=False,target_commitish=m['sourceCommit'],
                   html_url=f"https://github.com/{CONFIG['repository']}/releases/tag/untagged-0123456789abcdefabcd")
        class Pages:
            def request(self,route):
                prefix=f"/repos/{CONFIG['repository']}/releases?per_page=100&page="
                return {prefix+'1':[dict(tag_name='other')]*100,prefix+'2':[draft]}[route]
        self.assertEqual(promotion.find_release(Pages(),CONFIG,m['tag']),draft)
        promotion.validate_release_record(draft,CONFIG,m['tag'],draft=True)
        with self.assertRaises(policy.PolicyError):
            promotion.find_release(FakeAPI([draft,draft]),CONFIG,m['tag'])
        with self.assertRaises(policy.PolicyError):
            promotion.validate_release_record(dict(draft,draft=False),CONFIG,m['tag'],draft=False)

    def test_published_floor_reads_validated_personal_manifest(self):
        m=manifest(); m['customPatchVersion']='1.5.0'; m['apk']['versionName']='451.0.0.20.80-personal.1.5.0'
        releases=[{'id':1,'tag_name':m['tag'],'draft':False,'prerelease':False,
                   'html_url':f"https://github.com/{CONFIG['repository']}/releases/tag/{m['tag']}"}]
        with patch.object(promotion,'release_manifest',return_value=m):
            self.assertEqual(promotion.published_floor(FakeAPI(releases),CONFIG),m['apk']['versionCode'])
        bad=copy.deepcopy(m); bad['repository']=CONFIG['upstream_repository']
        with patch.object(promotion,'release_manifest',return_value=bad),self.assertRaises(policy.PolicyError):
            promotion.published_floor(FakeAPI(releases),CONFIG)

    def test_existing_personal_tag_is_never_overwritten(self):
        m=manifest(); api=FakeAPI({'object':{'type':'commit','sha':m['sourceCommit']}})
        promotion.ensure_source_tag(api,CONFIG,m)
        self.assertTrue(all(call[1]=='GET' for call in api.calls))
        wrong=FakeAPI({'object':{'type':'commit','sha':'d'*40}})
        with self.assertRaises(policy.PolicyError): promotion.ensure_source_tag(wrong,CONFIG,m)
        self.assertTrue(all(call[1]=='GET' for call in wrong.calls))

    def test_missing_draft_tag_is_created_at_exact_approved_source(self):
        import urllib.error
        m=manifest()
        class MissingTag(FakeAPI):
            def request(self,route,method='GET',body=None):
                self.calls.append((route,method,body))
                if method=='GET': raise urllib.error.HTTPError('https://api.github.com',404,'missing',{},None)
                return {'object':{'type':'commit','sha':body['sha']}}
        api=MissingTag(None); promotion.ensure_source_tag(api,CONFIG,m)
        self.assertEqual(api.calls[-1][2],{'ref':'refs/tags/'+m['tag'],'sha':m['sourceCommit']})


class LinkedEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=TMP_ROOT); self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name); m=manifest()
        m['checks']['sourceCi']=False; m['checks']['device']=False
        (self.folder/CONFIG['apk_asset']).write_bytes(b'APK')
        patches=[{'name':n,'default':True,'packages':['com.instagram.android',CONFIG['package_name']]}
                 for n in CONFIG['required_personal_patches']+CONFIG['required_upstream_patches']]
        inventory={'sourceCommit':m['sourceCommit'],'sourceDirty':False,'mppSha256':hashlib.sha256(b'MPP').hexdigest(),
                   'personalExtension':True,'patches':patches}
        dex={'sourceCommit':m['sourceCommit'],'apkSha256':m['apk']['sha256'],'reelsPager':True,
             'reelsRefresh':True,'responseFiltering':True,'permissionReminders':True,'personalUpdater':True,'upstreamNetwork':2,'upstreamFilter':2,'personalCalls':3}
        for name,data in [('personal-patches.mpp',b'MPP'),('patch-report.json',json.dumps(report()).encode()),
                          ('patch-inventory.json',json.dumps(inventory).encode()),('dex-report.json',json.dumps(dex).encode())]:
            (self.folder/name).write_bytes(data)
        e={'schema':1,'sourceCommit':m['sourceCommit'],'upstream':m['upstream'],'apkSha256':m['apk']['sha256'],
           'mppSha256':inventory['mppSha256'],'versionCode':m['apk']['versionCode'],'mode':'full','cliSigning':True,
           'input':{'package':'com.instagram.android','versionName':'451.0.0.20.80','versionCode':385611395,
                    'sha256':'f'*64,'provenance':'owner supplied original'},
           'requiredDefaults':[p['name'] for p in patches],
           'artifacts':{name:policy.sha256(self.folder/name) for name in ARTIFACTS}}
        self.write('personal-release.json',m); self.write('candidate-evidence.json',e)

    def write(self,name,value): (self.folder/name).write_text(json.dumps(value),encoding='utf-8')

    def test_candidate_can_have_pending_human_and_ci_gates(self):
        validate_evidence(self.folder,CONFIG)
        with self.assertRaises(policy.PolicyError): validate_evidence(self.folder,CONFIG,released=True)

    def test_altered_artifact_or_apk_never_promoted(self):
        for name in ARTIFACTS+(CONFIG['apk_asset'],):
            with self.subTest(name=name):
                target=self.folder/name; original=target.read_bytes(); target.write_bytes(b'tampered')
                with self.assertRaises(policy.PolicyError): validate_evidence(self.folder,CONFIG)
                target.write_bytes(original)

    def test_forged_receipt_cannot_skip_actual_patch_or_dex_gates(self):
        for file,key,value in [('patch-inventory.json','sourceDirty',True),('dex-report.json','reelsPager',False),
                               ('dex-report.json','responseFiltering',False), ('dex-report.json','permissionReminders',False),
                               ('dex-report.json','personalCalls',0)]:
            original=(self.folder/file).read_text(); data=json.loads(original); data[key]=value; self.write(file,data)
            e=json.loads((self.folder/'candidate-evidence.json').read_text()); e['artifacts'][file]=policy.sha256(self.folder/file)
            self.write('candidate-evidence.json',e)
            with self.subTest(file=file,key=key),self.assertRaises(policy.PolicyError): validate_evidence(self.folder,CONFIG)
            (self.folder/file).write_text(original); e['artifacts'][file]=policy.sha256(self.folder/file); self.write('candidate-evidence.json',e)

    def test_input_version_must_match_upstream_and_be_below_candidate(self):
        for change in [dict(versionCode=385611396),dict(versionCode=True),dict(versionName='450.0.0.50.77')]:
            name='candidate-evidence.json'
            original=json.loads((self.folder/name).read_text())
            forged=copy.deepcopy(original)
            forged['input'].update(change); self.write(name,forged)
            with self.subTest(input=change),self.assertRaises(policy.PolicyError):
                validate_evidence(self.folder,CONFIG)
            self.write(name,original)


if __name__=='__main__': unittest.main()
