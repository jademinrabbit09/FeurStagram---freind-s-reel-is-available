"""A cloud run must never guess the APK, tag, or personalized archive identity."""
import copy
import unittest

from scripts.personal import cloud_apk, policy


class CloudBuildTest(unittest.TestCase):
    def setUp(self):
        self.c = policy.config()
        self.state = dict(tag='v458-0-0-58-163', release_id=55, commit='f'*40)
        url = 'https://github.com/jean-voila/FeurStagram/releases/download/v458-0-0-58-163/clone.apk'
        self.asset = dict(name='clone.apk', browser_download_url=url, state='uploaded',
                          size=450, digest='sha256:'+'a'*64)
        self.release = dict(id=55, tag_name=self.state['tag'], draft=False, prerelease=False,
                            assets=[self.asset])

    def test_exact_official_input_only(self):
        select = lambda r: cloud_apk.select_asset(r, self.state, self.c)
        self.assertEqual(select(self.release), self.asset)
        for change in [dict(assets=[]), dict(assets=[self.asset]*2), dict(id=56),
                       dict(draft=True), dict(prerelease=True), dict(tag_name='v459-0-0-0-0')]:
            with self.assertRaises(policy.PolicyError):
                select(dict(self.release, **change))
        for change in [dict(state='starter'), dict(size=0), dict(size=2**33),
                       dict(browser_download_url='https://example.org/clone.apk'),
                       dict(digest=None), dict(digest='sha256:bad')]:
            with self.assertRaises(policy.PolicyError):
                select(dict(self.release, assets=[dict(self.asset, **change)]))

    def test_unsigned_inspection_never_counts_as_verified_signature(self):
        m = dict(apk=dict(package=self.c['package_name'], versionCode=400000001, versionName='demo'),
                 repository=self.c['repository'], customPatchVersion='2.0.0', sourceCommit='1'*40,
                 upstream=self.state, features=self.c['required_features'], signerSha256=self.c['signer_sha256'])
        meta = dict(m['apk'], markers=policy.expected_markers(m), signerSha256=None)
        policy.validate_apk_contents(meta, m)
        with self.assertRaises(policy.PolicyError):
            policy.validate_apk_identity(meta, m)
        for key in list(meta['markers']):
            changed = copy.deepcopy(meta)
            del changed['markers'][key]
            with self.assertRaises(policy.PolicyError):
                policy.validate_apk_contents(changed, m)
        for change in [dict(package='other'), dict(versionCode=9), dict(usesSplits=True), dict(isSplit=True)]:
            with self.assertRaises(policy.PolicyError):
                policy.validate_apk_contents(dict(meta, **change), m)
