import unittest
from scripts.personal.policy import PolicyError
from scripts.personal import phone


class PhoneTests(unittest.TestCase):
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
