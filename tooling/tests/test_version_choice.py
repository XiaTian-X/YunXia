"""Version choice logic on fictional entries shaped like a validated Catalog."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from yunxia.catalog import Catalog, reference
from yunxia.common import CatalogError, sha256
from yunxia.project import version_choice as policy


LICENSE = 'yunxia-license'
MARK = 'yunxia-brand-mark-display-license'


def release(version, timestamp, aid=LICENSE):
    text = f'Fictional license {aid} {version}'.encode()
    assets = {'fixture.zip': sha256(b'fictional archive')}
    receipt = {'delivered_at': timestamp, 'verified_at': '2030-01-01T01:02:03+08:00',
               'url': f'https://github.com/{policy.OFFICIAL_REPOSITORY}/releases/tag/{aid}/v{version}',
               'tag_commit': 'a' * 40, 'assets': assets}
    return {
        'agreement_id': aid, 'version': version, 'sha256': sha256(text), '_text': text,
        'status': 'released', 'notes': f'Fictional change {version}',
        'capabilities': ['inspect', 'draft', 'adopt', 'verify'],
        'source': {'commit': receipt['tag_commit'], 'snapshot': {'files': {'templates/F.md': sha256(text)}}},
        'files': {'LICENSE.md': sha256(text), 'adoption.md': sha256(b'unchanged')},
        'publication': {'state': 'published', 'method': 'github-release', 'assets': assets,
                        'channel': policy.OFFICIAL_REPOSITORY, 'receipt': receipt},
    }


def declaration(entry, kind='follow'):
    return {'base': reference(entry), 'policy': kind, 'statement': 'Fictional public statement.'}


class VersionChoice(unittest.TestCase):
    def setUp(self):
        self.old = release('2026.11.29', '2026-11-29T14:40:52Z')
        self.base = release('2026.12.12', '2026-12-12T15:59:59Z')
        self.later = release('2026.12.13', '2026-12-12T16:00:00Z')
        self.mark = release('2026.12.12', '2026-12-12T14:53:49Z', MARK)
        self.catalog = object.__new__(Catalog)
        self.catalog.entries = [self.mark, self.later, self.old, self.base]
        self.catalog.recommended_by_agreement = {LICENSE: reference(self.later)}

    def reject(self, code, choice, actual):
        with self.assertRaises(CatalogError) as caught:
            policy.validate(choice, reference(actual), self.catalog)
        self.assertEqual(caught.exception.code, code)

    def test_default_and_explicit_fixed_keep_previous_binding(self):
        current = reference(self.old)
        self.assertIsNone(policy.validate(None, current, self.catalog))
        self.assertEqual(policy.lines(None, current, self.catalog), [])
        policy.validate(declaration(self.old, 'fixed'), current, self.catalog)
        self.reject('VERSION_CHOICE_FIXED_MISMATCH', declaration(self.old, 'fixed'), self.base)
        self.reject('VERSION_CHOICE_FOLLOW_UNAVAILABLE', declaration(self.old), self.base)
        report = policy.describe(self.catalog, current)
        self.assertEqual(report['policy'], 'fixed')
        self.assertTrue(report['snapshot_only'])
        self.assertEqual(report['selected'], current)
        self.assertEqual([e['agreement'] for e in report['updates']],
                         [reference(self.later), reference(self.base)])
        for change in report['updates']:
            self.assertEqual(change['authorization'], 'separate_authorization_required')
            self.assertEqual(change['changed_files'], ['LICENSE.md', 'templates/F.md'])
            self.assertIn('Fictional change', change['notes'])

    def test_follows_across_beijing_midnight_without_moving_base(self):
        choice = declaration(self.base)
        ref = reference(self.later)
        policy.validate(choice, reference(self.base), self.catalog)
        evidence = policy.validate(choice, ref, self.catalog)
        self.assertEqual(evidence['base']['beijing_day'], '2026.12.12')
        self.assertEqual(evidence['selected']['beijing_day'], '2026.12.13')
        self.assertEqual(choice['base'], reference(self.base))
        future = release('2027.01.01', '2026-12-31T10:00:00-06:00')
        self.catalog.entries.append(future)
        before = deepcopy(self.catalog.entries)
        report = policy.describe(self.catalog, ref, choice)
        self.assertEqual(report['base'], reference(self.base))
        self.assertEqual([e['agreement'] for e in report['alternatives']], [reference(self.base)])
        change, = report['updates']
        self.assertEqual(change['agreement'], reference(future))
        self.assertEqual(change['authorization'], 'within_declared_policy')
        self.assertEqual(change['evidence']['beijing_day'], '2027.01.01')
        self.assertEqual(self.catalog.entries, before)

    def test_same_beijing_day_is_never_later_even_with_a_later_label(self):
        self.later['publication']['receipt']['delivered_at'] = '2026-12-12T23:59:59.900+08:00'
        self.reject('VERSION_CHOICE_NOT_LATER', declaration(self.base), self.later)
        self.reject('VERSION_CHOICE_NOT_LATER', declaration(self.base), self.old)
        self.assertFalse(policy.describe(self.catalog, reference(self.base), declaration(self.base))['updates'])

    def test_separate_protocols_and_same_name_forks(self):
        policy.validate(declaration(self.mark), reference(self.mark), self.catalog)
        self.reject('VERSION_CHOICE_AGREEMENT_MISMATCH', declaration(self.mark), self.later)
        self.later['publication']['channel'] = 'fixture/fork'
        self.reject('VERSION_CHOICE_OFFICIAL_RELEASE_REQUIRED', declaration(self.base), self.later)
        self.later['publication']['channel'] = policy.OFFICIAL_REPOSITORY
        self.later['publication']['receipt']['url'] = 'https://example.test/fork'
        self.reject('VERSION_CHOICE_OFFICIAL_RELEASE_REQUIRED', declaration(self.base), self.later)

    def test_incomplete_delivery_or_draft_is_not_an_option(self):
        for status in ('imported-draft', 'fixed-draft', 'candidate', 'prepared'):
            with self.subTest(status=status):
                self.later['status'] = status
                self.reject('VERSION_CHOICE_RELEASE_REQUIRED', declaration(self.base), self.later)
                self.assertFalse(policy.describe(self.catalog, reference(self.base))['updates'])
        self.later['status'] = 'released'
        publication = self.later['publication']
        publication['state'] = 'prepared'
        self.reject('VERSION_CHOICE_RELEASE_REQUIRED', declaration(self.base), self.later)
        publication['state'] = 'published'
        publication['receipt']['delivered_at'] = '2026-12-13T00:00:01'
        self.reject('VERSION_CHOICE_RECEIPT_REQUIRED', declaration(self.base), self.later)
        publication['receipt'].pop('delivered_at')
        self.reject('VERSION_CHOICE_RECEIPT_REQUIRED', declaration(self.base), self.later)
        self.assertFalse(policy.describe(self.catalog, reference(self.base))['updates'])
        publication.pop('receipt')
        self.reject('VERSION_CHOICE_RECEIPT_REQUIRED', declaration(self.base), self.later)

    def test_withdrawal_is_observable_and_blocks_new_selection(self):
        choice = declaration(self.base)
        self.later['withdrawal'] = {'reason': 'fictional withdrawal'}
        self.reject('VERSION_CHOICE_WITHDRAWN', choice, self.later)
        report = policy.describe(self.catalog, reference(self.base), choice)
        self.assertFalse(report['updates'])
        blocked, = report['blocked']
        self.assertEqual(blocked['withdrawal'], self.later['withdrawal'])
        self.base['withdrawal'] = self.later.pop('withdrawal')
        self.reject('VERSION_CHOICE_WITHDRAWN', choice, self.later)
        report = policy.describe(self.catalog, reference(self.base), choice)
        self.assertEqual(report['selected'], reference(self.base))
        self.assertEqual(report['policy_status'], 'review_required')
        self.assertEqual(report['updates'][0]['authorization'], 'review_required')

    def test_update_report_never_infers_a_follow_policy(self):
        ref = reference(self.base)
        for invalid in ({'policy': 'follow', 'base': ref}, dict(declaration(self.base), statement=' '),
                        dict(declaration(self.base), policy='automatic'), declaration(self.old)):
            with self.assertRaises(CatalogError):
                policy.describe(self.catalog, ref, invalid)
        self.base['withdrawal'] = {'reason': 'fictional withdrawal'}
        with self.assertRaisesRegex(CatalogError, 'VERSION_CHOICE_FOLLOW_UNAVAILABLE'):
            policy.describe(self.catalog, ref, declaration(self.old))
        result = policy.describe(self.catalog, ref)
        self.assertEqual(result['policy'], 'fixed')
        self.assertEqual(result['updates'][0]['authorization'], 'review_required')

    def test_only_exact_references_and_explicit_statements(self):
        choice = declaration(self.base)
        for malformed in (False, {}, dict(choice, policy='latest'), dict(choice, fallback=True)):
            self.reject('VERSION_CHOICE_FORMAT', malformed, self.base)
        for text in ('  ', '\u200b', '\x00', '最新版', 'latest', 5, '\ud800'):
            self.reject('VERSION_CHOICE_STATEMENT_REQUIRED', dict(choice, statement=text), self.base)
        choice['base']['extra'] = 'latest'
        self.reject('AGREEMENT_REFERENCE_FORMAT', choice, self.base)
        choice['base'] = dict(reference(self.base), sha256='0' * 64)
        self.reject('AGREEMENT_PIN_MISMATCH', choice, self.base)
        self.base['_text'] += b' not approved'
        self.reject('AGREEMENT_TEXT_HASH_MISMATCH', declaration(self.base), self.later)

    def test_public_text_is_escaped_and_both_references_and_dates_visible(self):
        choice = declaration(self.base)
        choice['statement'] = '  假想声明\n</pre><img src=x>\n\n# 假标题\n&'
        output = '\n'.join(policy.lines(choice, reference(self.later), self.catalog))
        self.assertNotIn('<img', output)
        self.assertEqual(output.count('</pre>'), 1)
        self.assertIn('&lt;/pre&gt;&lt;img src=x&gt;', output)
        self.assertIn('&#10;&#10;# 假标题', output)
        for version in (self.base, self.later):
            self.assertIn(version['sha256'], output)
            self.assertIn(version['version'], output)
            self.assertIn(version['publication']['receipt']['url'], output)


if __name__ == '__main__':
    unittest.main()
