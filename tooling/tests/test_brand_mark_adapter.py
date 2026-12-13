import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))

from yunxia.adapters import brand_mark
from yunxia.project.workflow import active_answer


class BrandMarkAdapter(unittest.TestCase):
    def setUp(self):
        self.path = 'artwork/round.svg'
        self.digest = 'a' * 64
        self.row = {
            'sha256': self.digest, 'variant': '主版', 'material_version': 'r2',
            'subject': '示例社', 'source': '图录 r2 第三页', 'scope': '如实介绍本社',
        }
        self.marks = {self.path: self.row}
        self.state = {
            'snapshot': {'files': {self.path: {'sha256': self.digest}}},
            'answers': {self.path: {'disposition': 'selected', 'sha256': self.digest}},
            'profile': {'brand_mark': self.marks},
        }

    def issues(self):
        return brand_mark.blockers(self.state, active_answer)

    def rendered(self, mode='adopt'):
        return '\n'.join(brand_mark.lines(self.state, mode, active_answer))

    def test_documented_input_matches_example_bytes(self):
        doc = ROOT / 'skills/yunxia/references/brand-mark.md'
        sample = json.loads(doc.read_text(encoding='utf-8').split('```json\n')[1].split('```')[0])
        marks = sample['brand_mark']
        brand_mark.validate(marks)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="1"/></svg>\n'
        self.assertEqual(marks[self.path]['sha256'], hashlib.sha256(svg).hexdigest())

    def test_missing_mark_and_each_missing_detail(self):
        del self.state['profile']['brand_mark']
        self.assertEqual(self.issues(), [{'code': 'BRAND_MARK_MISSING', 'paths': [self.path]}])
        self.assertNotIn(self.row['source'], self.rendered('draft'))
        for key in self.row:
            with self.subTest(key=key), self.assertRaises(ValueError):
                brand_mark.validate({self.path: {k: v for k, v in self.row.items() if k != key}})

    def test_invalid_shapes_and_private_fields_are_rejected(self):
        invalid = [None, [], {}, {self.path: []}, {self.path: None}, {'../x': self.row},
                   {'./a.svg': self.row}, {'/img.svg': self.row}, {'': self.row}]
        for bad in (False, 3, None, {}, [], '  ', '\0', ' \u200b\ufeff', 'a\ud800b'):
            invalid.append({self.path: dict(self.row, visual_standard=bad)})
        for bad in ('g' * 64, 'f' * 63, 'F' * 64, self.digest + '\n'):
            invalid.append({self.path: dict(self.row, sha256=bad)})
        invalid.append({self.path: dict(self.row, basis='PRIVATE')})
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, 'BRAND_MARK_INVALID'):
                    brand_mark.validate(value)
                self.state['profile']['brand_mark'] = value
                self.assertEqual(self.issues(), [{'code': 'BRAND_MARK_INVALID', 'paths': []}])
                self.assertNotIn('PRIVATE', self.rendered('draft'))

    def test_digest_change_requires_reconfirming_mark_even_after_asset_answer(self):
        self.state['snapshot']['files'][self.path]['sha256'] = 'b' * 64
        for sha in (self.digest, 'b' * 64):
            self.state['answers'][self.path]['sha256'] = sha
            self.assertEqual(self.issues(), [{'code': 'BRAND_MARK_STALE', 'paths': [self.path]}])
            self.assertNotIn(self.row['source'], self.rendered('draft'))
        self.row['sha256'] = 'b' * 64
        self.assertEqual(self.issues(), [])

    def test_unselected_and_removed_marks_are_not_disclosed(self):
        issue = [{'code': 'BRAND_MARK_UNSELECTED', 'paths': [self.path]}]
        for choice in ('exclude', 'preserve', 'pending'):
            self.state['answers'][self.path]['disposition'] = choice
            self.assertEqual(self.issues(), issue)
            self.assertNotIn(self.row['source'], self.rendered('draft'))
        self.state['snapshot']['files'].clear()
        self.assertEqual(self.issues(), issue)
        self.assertNotIn(self.row['source'], self.rendered())

    def test_file_rename_is_not_authorization_even_for_identical_bytes(self):
        other = 'artwork/alternate.svg'
        self.state['snapshot']['files'][other] = self.state['snapshot']['files'].pop(self.path)
        self.state['answers'][other] = self.state['answers'].pop(self.path)
        self.assertEqual(self.issues(), [
            {'code': 'BRAND_MARK_MISSING', 'paths': [other]},
            {'code': 'BRAND_MARK_UNSELECTED', 'paths': [self.path]},
        ])
        self.assertNotIn(self.row['subject'], self.rendered())

    def test_each_variant_has_its_own_permissions(self):
        self.assertEqual(self.issues(), [])
        self.assertNotIn('第三方共用头像', self.rendered())
        self.assertNotIn('官方发行主体', self.rendered())
        alternate = 'artwork/white.svg'
        self.state['snapshot']['files'][alternate] = {'sha256': 'c' * 64}
        self.state['answers'][alternate] = {'sha256': 'c' * 64, 'disposition': 'selected'}
        self.marks[alternate] = dict(self.row, sha256='c' * 64, variant='白色版',
                                     shared_avatar='仅社员', official_use='仅本社网站页首')
        before = copy.deepcopy(self.state)
        self.assertEqual(self.issues(), [])
        self.assertIn('拟采用', self.rendered('draft'))
        public = self.rendered()
        self.assertNotIn('拟采用', public)
        self.assertEqual(public.count('仅社员'), 1)
        self.assertIn('仅本社网站页首', public.split(alternate)[1])
        self.assertNotIn('第三方共用头像', public.split(alternate)[0])
        self.assertEqual(before, self.state)

    def test_mark_text_is_literal_and_keeps_designated_attribution(self):
        self.row.update(attribution='甲  乙', source='<b>来源</b> [示例](x)\n# x | y',
                        exceptions='另有 *说明*', avatar_accounts='@account')
        rendered = self.rendered()
        self.assertNotIn('<b>', rendered)
        self.assertNotIn('[示例](x)', rendered)
        self.assertNotIn('\n# x', rendered)
        self.assertNotIn('|', rendered)
        self.assertIn('<pre>甲  乙</pre>', rendered)
        self.assertIn('@account', rendered)

    def test_summary_does_not_publish_unchecked_inputs(self):
        self.row['basis'] = 'PRIVATE'
        for language in ('zh', 'en'):
            draft = brand_mark.readme_lines(self.state, 'draft', language)
            adopted = brand_mark.readme_lines(self.state, 'adopt', language)
            self.assertNotEqual(draft, adopted)
            self.assertNotIn('PRIVATE', ''.join(draft + adopted))
