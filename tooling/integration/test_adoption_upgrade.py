"""Offline adoption using the four released references and fictional project facts."""
from copy import deepcopy
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.catalog import Catalog, reference
from yunxia.common import sha256
from yunxia.distribution import source_snapshot, write_files
from yunxia.project import workflow

LICENSE = 'yunxia-license'
MARK = 'yunxia-brand-mark-display-license'
CURRENT = '2026.12.12'


class AdoptionUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        package = tempfile.TemporaryDirectory()
        cls.addClassCleanup(package.cleanup)
        cls.package = Path(package.name)
        write_files(cls.package, source_snapshot(ROOT)['files'])
        cls.engine = cls.package / 'scripts/yunxia.py'
        cls.catalog = Catalog(cls.package / 'assets/catalog')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'example'
        self.root.mkdir()
        self.asset = self.root / 'example.svg'
        self.asset.write_bytes(b'<svg/>')
        self.readme = self.root / 'README.md'
        self.readme.write_text('# Example\n\nExample project.\n')
        self.rights = self.root / 'PROJECT-RIGHTS.md'

    def cli(self, *args, answer=None, error=None):
        cmd = [sys.executable, '-B', str(self.engine), 'project', '--root', str(self.root), *args]
        if answer is not None:
            file = self.root.parent / 'answer.json'
            file.write_text(json.dumps(answer))
            cmd += ['answer', '--input', str(file)]
        run = subprocess.run(cmd, capture_output=True, text=True, cwd=self.root.parent)
        self.assertEqual(run.returncode, 2 if error else 0, run.stdout + run.stderr)
        data = json.loads(run.stdout)
        if error:
            self.assertEqual(data['error'], error)
        return data

    def select(self, aid, version):
        return self.cli('select', '--agreement', aid, '--version', version)['selected_agreement']

    def facts(self, ref, scan, *, strategy=False):
        answer = {
            'confirmed_by': 'Test user', 'basis': 'PRIVATE-EVIDENCE',
            'identity': {'project_name': 'Sample', 'licensor': 'Example author', 'role': 'illustrator',
                         'public_attribution': '测试 CèShì'},
            'delivery': {'audience': 'readers', 'description': 'files'},
            'assets': [{'paths': [self.asset.name], 'disposition': 'selected', 'origin': 'human', 'basis': 'fixture'},
                       {'paths': ['README.md'], 'disposition': 'exclude', 'origin': 'human', 'basis': 'outside'}],
            'adoption': {'authorized': True, 'accept_draft': False, 'date': '2026-12-12',
                         'snapshot_id': scan['snapshot_id'], 'agreement': ref}}
        if strategy:
            answer['adoption']['version_choice'] = {
                'policy': 'follow', 'base': ref,
                'statement': '示例作者授权接收者就该图样完整选用基准版或同一协议任一后续正式版。'}
        return answer

    def generate(self):
        self.cli('generate', '--mode', 'adopt', '--write')
        self.assertTrue(self.cli('verify-all')['all_units_ready'])

    def test_update_check_is_read_only_and_switch_archives_exact_previous_bytes(self):
        self.cli('updates', error='AGREEMENT_NOT_SELECTED')
        self.assertFalse((self.root / '.yunxia').exists())
        old = self.select(LICENSE, '2026.11.29')
        scan = self.cli('scan')
        payload = self.facts(old, scan, strategy=True)
        self.cli(answer=payload, error='VERSION_CHOICE_FOLLOW_UNAVAILABLE')
        payload['adoption'].pop('version_choice')
        self.cli(answer=payload)
        self.generate()
        original = self.rights.read_bytes()
        state = self.root / '.yunxia/state.json'
        before = state.read_bytes()
        info = self.cli('updates')
        self.assertEqual(state.read_bytes(), before)
        self.assertEqual(info['selected'], old)
        self.assertTrue(info['current_scope_confirmed'])
        self.assertEqual(len(info['updates']), 1)
        change = info['updates'][0]
        self.assertEqual(change['authorization'], 'separate_authorization_required')
        self.assertIn('LICENSE.md', change['changed_files'])
        self.assertTrue(change['notes'])
        new = self.select(LICENSE, CURRENT)
        self.assertEqual(new, change['agreement'])
        self.assertEqual(self.cli('updates')['pending_selection'], new)
        self.cli('generate', '--mode', 'adopt', '--write', error='ADOPTION_NOT_CONFIRMED')
        self.assertEqual(self.rights.read_bytes(), original)
        payload = self.facts(new, scan, strategy=True)
        self.cli(answer=payload)
        self.generate()
        self.assertEqual(sha256((self.root/'LICENSE.md').read_bytes()), new['sha256'])
        statement = self.rights.read_text()
        self.assertIn('明示跟随后续版本', statement)
        self.assertNotIn('按上述固定版本授权', statement)
        self.assertNotIn('PRIVATE-EVIDENCE', statement)
        self.assertIn('测试 CèShì', statement)
        self.assertIn('基准版', self.cli('readme', '--mode', 'adopt', '--language', 'zh',
                                      '--scope-text', '示例图样', '--write')['summary'])
        scan = self.cli('scan')
        self.cli(answer=self.facts(new, scan), error='VERSION_CHOICE_REQUIRED')
        self.cli(answer=self.facts(new, scan, strategy=True))
        self.generate()
        self.assertIn(sha256(self.readme.read_bytes()), self.rights.read_text())
        events = json.loads(state.read_bytes())['history']
        saved = next(e for e in events if e['event'] == 'superseded_generation')
        self.assertEqual(base64.b64decode(saved['content_base64']['PROJECT-RIGHTS.md']), original)
        self.assertTrue(self.cli('verify')['structure_valid'])

    def test_both_mark_versions_require_current_mark_facts_and_disallow_scope_adapter(self):
        old = self.select(MARK, '2026.11.30')
        scan = self.cli('scan')
        payload = self.facts(old, scan)
        self.cli(answer=payload, error='ADOPTION_BLOCKED')
        mark = {'sha256': sha256(self.asset.read_bytes()), 'variant': 'mono', 'material_version': 'r1',
                'source': 'Example author r1', 'subject': 'Example', 'scope': '专用于介绍示例项目',
                'official_use': '无权代表示例项目发行软件'}
        payload['brand_mark'] = {self.asset.name: mark}
        self.cli(answer=payload)
        self.generate()
        self.assertIn(mark['scope'], self.rights.read_text())
        self.assertEqual(self.cli('verify')['adapter']['id'], 'brand-mark-v1')
        changed = dict(payload['identity'], licensor='Another author')
        self.cli(answer={'identity': changed, 'confirmed_by': 'Test user', 'basis': 'fixture'},
                 error='BRAND_MARK_RECONFIRM_REQUIRED')
        self.cli('select', '--agreement', LICENSE, '--version', CURRENT, error='SEPARATE_BRAND_UNIT_REQUIRED')
        change, = self.cli('updates')['updates']
        self.assertEqual(change['authorization'], 'separate_authorization_required')
        new = self.select(MARK, CURRENT)
        payload = self.facts(new, scan, strategy=True)
        payload['adoption']['date'] = '2026-11-30'
        self.cli(answer=payload, error='ADOPTION_PREDATES_RELEASE')
        payload['adoption']['date'] = '2026-12-12'
        self.cli(answer=payload)
        self.generate()
        self.assertEqual(sha256((self.root/'LICENSE.md').read_bytes()), new['sha256'])
        summary = self.cli('readme', '--mode', 'adopt', '--language', 'en', '--scope-text', 'example.svg')
        self.assertIn('software', summary['summary'])
        self.assertIn('2026.12.12', summary['summary'])
        self.asset.write_bytes(b'<svg>different</svg>')
        self.assertFalse(self.cli('updates')['current_scope_confirmed'])
        self.cli('scan')
        issues = {item['code'] for item in self.cli('questions')['blockers']}
        self.assertIn('BRAND_MARK_STALE', issues)
        self.cli('generate', '--mode', 'adopt', '--write', error='ADOPTION_BLOCKED')

    def test_implicit_fixed_version_and_independent_brand_unit(self):
        self.cli('scope', '--path', 'README.md')
        ref = self.select(LICENSE, CURRENT)
        scan = self.cli('scan')
        facts = self.facts(ref, scan)
        facts['assets'] = [dict(facts['assets'][0], paths=['README.md'])]
        facts['adoption']['date'] = '2026-11-29'
        self.cli(answer=facts, error='ADOPTION_PREDATES_RELEASE')
        facts['adoption']['date'] = '2026-12-12'
        self.cli(answer=facts)
        self.generate()
        self.assertIn('按上述固定版本授权', self.rights.read_text())
        self.assertEqual(self.cli('updates')['policy_status'], 'default_fixed')
        main = self.rights.read_bytes()
        unit = ['--unit', 'marks']
        self.cli(*unit, 'scope', '--path', self.asset.name)
        mark = self.cli(*unit, 'select', '--agreement', MARK, '--version', CURRENT)['selected_agreement']
        data = self.facts(mark, self.cli(*unit, 'scan'))
        data['assets'] = data['assets'][:1]
        data['brand_mark'] = {self.asset.name: {
            'sha256': sha256(self.asset.read_bytes()), 'variant': 'r1', 'material_version': 'r1',
            'subject': 'Example', 'source': 'Example author', 'scope': 'identify the project'}}
        data['adoption']['version_choice'] = {'policy': 'fixed', 'base': mark, 'statement': '仅限基准版。'}
        self.cli(*unit, answer=data)
        self.cli(*unit, 'generate', '--mode', 'adopt', '--write')
        self.assertTrue(self.cli('verify-all')['all_units_ready'])
        self.assertEqual(self.rights.read_bytes(), main)
        self.assertIn('仅限基准版', (self.root/'licenses/marks/PROJECT-RIGHTS.md').read_text())

    def catalog_with_later_release(self):
        # No such release exists. Model a later validated catalog entry in memory only.
        catalog = deepcopy(self.catalog)
        entry = deepcopy(catalog.select(LICENSE, CURRENT))
        entry.update(version='2027.01.02', _text=b'Fictional later license for testing only.')
        entry['sha256'] = entry['files']['LICENSE.md'] = sha256(entry['_text'])
        entry['source']['tag'] = LICENSE + '/v' + entry['version']
        receipt = entry['publication']['receipt']
        receipt['delivered_at'] = '2027-01-02T02:03:04Z'
        receipt['url'] = receipt['url'].replace(CURRENT, entry['version'])
        catalog.entries.append(entry)
        return catalog, entry

    def test_protected_readme_cannot_lose_its_link_to_the_previous_license(self):
        catalog, later = self.catalog_with_later_release()
        with workflow.using_unit('main'), patch.object(workflow, 'catalog', return_value=catalog):
            project = self.root
            (project/'LICENSE.md').write_bytes(b'Unrelated existing license.')
            name = catalog.select(LICENSE, CURRENT)['output_name']
            self.readme.write_text(f'# Example\n\n[Original license](./{name}#terms)\n')
            base = workflow.select_agreement(project, LICENSE, CURRENT)['selected_agreement']
            facts = self.facts(base, workflow.scan(project), strategy=True)
            facts['assets'][1]['disposition'] = 'selected'
            facts['assets'].append(dict(facts['assets'][1], paths=['LICENSE.md'], disposition='exclude'))
            workflow.answer(project, facts)
            workflow.generate(project, 'adopt', write=True)
            before = self.rights.read_bytes()
            facts['adoption']['agreement'] = workflow.select_agreement(
                project, LICENSE, later['version'])['selected_agreement']
            workflow.answer(project, facts)
            for write in (False, True):
                with self.assertRaisesRegex(workflow.WorkflowError, 'README_ORIGINAL_GRANT_REQUIRED'):
                    workflow.generate(project, 'adopt', write=write)
            self.assertEqual(self.rights.read_bytes(), before)
            self.assertEqual(sha256((project/name).read_bytes()), base['sha256'])

    def test_other_unit_cannot_edit_protected_readme_while_reselection_pending(self):
        catalog, later = self.catalog_with_later_release()
        with workflow.using_unit('main'), patch.object(workflow, 'catalog', return_value=catalog):
            project = self.root
            workflow.set_scope(project, ['README.md'])
            base = workflow.select_agreement(project, LICENSE, CURRENT)['selected_agreement']
            facts = self.facts(base, workflow.scan(project), strategy=True)
            facts['assets'] = [dict(facts['assets'][0], paths=['README.md'])]
            workflow.answer(project, facts)
            workflow.generate(project, 'adopt', write=True)
            facts['adoption']['agreement'] = workflow.select_agreement(
                project, LICENSE, later['version'])['selected_agreement']
            workflow.answer(project, facts)
            workflow.generate(project, 'adopt', write=True)
            workflow.select_agreement(project, LICENSE, CURRENT)
            before = self.readme.read_bytes()
            with workflow.using_unit('marks'):
                workflow.set_scope(project, [self.asset.name])
                mark = workflow.select_agreement(project, MARK, CURRENT)['selected_agreement']
                data = self.facts(mark, workflow.scan(project))
                data['assets'] = data['assets'][:1]
                data['brand_mark'] = {self.asset.name: {
                    'sha256': sha256(self.asset.read_bytes()), 'variant': 'mono', 'material_version': 'r1',
                    'subject': 'Example', 'source': 'Example author', 'scope': 'introduce the project'}}
                for mode in ('draft', 'adopt'):
                    if mode == 'adopt':
                        workflow.answer(project, data)
                        workflow.generate(project, mode, write=True)
                    result = workflow.readme_notice(project, mode, 'zh', '示例图样', write=True)
                    self.assertEqual(result['error'], 'README_ORIGINAL_GRANT_REQUIRED')
                    self.assertFalse(result['written'])
                    self.assertEqual(self.readme.read_bytes(), before)

    def test_future_option_preserves_base_and_checks_delivered_copy(self):
        catalog, entry = self.catalog_with_later_release()
        with workflow.using_unit('main'), patch.object(workflow, 'catalog', return_value=catalog):
            project = self.root
            base = workflow.select_agreement(project, LICENSE, CURRENT)['selected_agreement']
            scan = workflow.scan(project)
            facts = self.facts(base, scan, strategy=True)
            facts['assets'][1]['disposition'] = 'selected'
            workflow.answer(project, facts)
            self.assertEqual(workflow.updates(project)['materials'], 'not_generated')
            workflow.generate(project, 'adopt', write=True)
            report = workflow.updates(project)
            option, = report['updates']
            self.assertEqual(report['version_choice'], facts['adoption']['version_choice'])
            self.assertNotIn('PRIVATE-EVIDENCE', json.dumps(report))
            self.assertEqual(option['authorization'], 'within_declared_policy')
            original = self.rights.read_bytes()
            self.rights.write_bytes(b'Edited manually')
            pending = workflow.updates(project)
            self.assertFalse(pending['current_scope_confirmed'])
            self.assertEqual(pending['updates'][0]['authorization'], 'review_required')
            self.rights.write_bytes(original)
            chosen = workflow.select_agreement(project, LICENSE, entry['version'])['selected_agreement']
            facts['adoption']['agreement'] = chosen
            modified = deepcopy(facts)
            modified['delivery']['audience'] = 'Other recipients'
            with self.assertRaisesRegex(workflow.WorkflowError, 'ORIGINAL_GRANT_REQUIRED'):
                workflow.answer(project, modified)
            workflow.answer(project, facts)
            workflow.generate(project, 'adopt', write=True)
            self.assertEqual(sha256((project/'BASE-LICENSE.md').read_bytes()), base['sha256'])
            self.assertEqual((project/'LICENSE.md').read_bytes(), entry['_text'])
            self.assertTrue(workflow.verify(project)['structure_valid'])
            self.assertEqual(workflow.updates(project)['base'], base)
            old = self.readme.read_bytes()
            plan = workflow.readme_notice(project, 'adopt', 'zh', '示例图样', write=True)
            self.assertEqual(plan['error'], 'README_ORIGINAL_GRANT_REQUIRED')
            self.assertEqual(plan['links']['base'], 'BASE-LICENSE.md')
            self.assertIn('本次交付选用', plan['summary'])
            self.assertEqual(self.readme.read_bytes(), old)
            package = project.parent/'delivery.zip'
            with zipfile.ZipFile(package, 'w') as archive:
                for p in project.iterdir():
                    if p.is_file() and p.name != 'BASE-LICENSE.md':
                        archive.write(p, p.name)
            self.assertFalse(workflow.verify(project, artifact=package)['structure_valid'])
            with zipfile.ZipFile(package, 'a') as archive:
                archive.write(project/'BASE-LICENSE.md', 'BASE-LICENSE.md')
            self.assertTrue(workflow.verify(project, artifact=package)['structure_valid'])
            workflow.select_agreement(project, LICENSE, CURRENT)
            modified['adoption']['agreement'] = base
            for day, suffix in [('2026-12-12', ''), ('20261212', ''), ('2026-12-12', '\n'), ('2026-12-13', '')]:
                widened = deepcopy(modified)
                widened['adoption']['date'] = day
                widened['adoption']['version_choice']['statement'] += suffix
                with self.subTest(day=day, suffix=suffix), self.assertRaisesRegex(
                        workflow.WorkflowError, 'ORIGINAL_GRANT_REQUIRED'):
                    workflow.answer(project, widened)
            facts['adoption']['agreement'] = base
            workflow.answer(project, facts)
            # Interrupt after the base copy is retired but before the new generation is saved.
            real_atomic = workflow.atomic
            def interrupt(path, *args, **kwargs):
                if path == project / workflow.STATE:
                    raise KeyboardInterrupt
                return real_atomic(path, *args, **kwargs)
            with patch.object(workflow, 'atomic', side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
                workflow.generate(project, 'adopt', write=True)
            self.assertFalse((project/'BASE-LICENSE.md').exists())
            self.assertTrue(workflow.restore(project))
            self.assertEqual(sha256((project/'BASE-LICENSE.md').read_bytes()), base['sha256'])
            self.assertEqual((project/'LICENSE.md').read_bytes(), entry['_text'])
            workflow.generate(project, 'adopt', write=True)
            self.assertFalse((project/'BASE-LICENSE.md').exists())
            self.assertTrue(workflow.verify(project)['structure_valid'])
            modified['adoption']['confirm_new_scope'] = True
            workflow.answer(project, modified)
            workflow.generate(project, 'adopt', write=True)
            self.assertTrue(workflow.verify(project)['structure_valid'])
