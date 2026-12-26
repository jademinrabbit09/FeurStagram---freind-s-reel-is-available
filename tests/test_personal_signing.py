import unittest
from unittest.mock import Mock
from scripts.personal.policy import PolicyError
from scripts.personal import phone, promotion


class PhoneTests(unittest.TestCase):
    def test_github_private_paths_are_bound_to_draft_and_pinned_commit(self):
        source = 'a'*40
        for tag, name in [('ci-unsigned-'+source, 'inspection.zip'), ('phone-test-400000000', phone.C['apk_asset'])]:
            path = 'untagged-'+'a2'*10
            base = 'https://github.com/'+phone.REPO+'/releases/'
            asset = dict(id=42, name=name, state='uploaded', size=10,
                         url='https://api.github.com'+phone.BASE+'/releases/assets/42',
                         browser_download_url=base+'download/'+path+'/'+name)
            item = dict(id=15, tag_name=tag, target_commitish=source, draft=True, prerelease=True,
                        html_url=base+'tag/'+path, assets=[asset])
            api = Mock()
            api.request.side_effect = [[item], {'object':{'type':'commit','sha':source}}]
            found = phone.draft(api,tag,source)
            self.assertEqual(promotion.asset_record(found,phone.C,name)['id'],42)
            for change in [dict(draft=False),dict(prerelease=False),dict(target_commitish='b'*40),
                           dict(html_url=base+'tag/'+path+'?x'),dict(html_url=base+'tag/../'+path),
                           dict(html_url=item['html_url'].replace(phone.REPO,phone.C['upstream_repository']))]:
                api.request.side_effect = [[dict(item,**change)], {'object':{'type':'commit','sha':source}}]
                with self.assertRaises(PolicyError):
                    phone.draft(api,tag,source)
            api.request.side_effect = [[item], {'object':{'type':'commit','sha':'c'*40}}]
            with self.assertRaises(PolicyError):
                phone.draft(api,tag,source)
            asset['browser_download_url'] = base+'download/untagged-'+'d'*20+'/'+name
            with self.assertRaises(PolicyError):
                promotion.asset_record(item,phone.C,name)

    def test_confirmation_is_specific_to_one_download_and_requires_every_group(self):
        m = dict(apk=dict(sha256='a'*64, versionCode=386421782, package='app'), sourceCommit='b'*40)
        form = dict(approved='a'*64, reels='true', surfaces='true', reminders='true')
        result = phone.attest(m, form, 'tester')
        self.assertTrue(all(result['results'].values()))
        for k in form:
            with self.assertRaises(PolicyError):
                phone.attest(m, dict(form, **{k:'false'}), 'tester')

    def test_archive_is_closed_to_extra_duplicate_or_traversal_paths(self):
        names = list(phone.STAGE_FILES)
        phone.check_names(names)
        for extra in [['../evil'], names[:1], ['.env'], ['key.p12']]:
            with self.assertRaises(PolicyError):
                phone.check_names(names + extra)
        with self.assertRaises(PolicyError):
            phone.check_names(names[:-1])

    def test_codes_increase_past_test_builds_and_signed_bootstrap(self):
        self.assertEqual(phone.next_code(386421780, 385611395, []), 386421782)
        self.assertEqual(phone.next_code(1, 100, ['phone-test-400000000','unrelated']), 400000001)
        with self.assertRaises(PolicyError):
            phone.next_code(1, 2100000000, [])
