"""Exercise README edits and final scope hashes through the standalone Skill CLI."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.distribution import source_snapshot, write_files


class StandaloneReadme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle = tempfile.TemporaryDirectory()
        cls.addClassCleanup(bundle.cleanup)
        directory = Path(bundle.name)
        write_files(directory, source_snapshot(ROOT)['files'])
        cls.engine = directory / 'scripts/yunxia.py'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()
        self.answer_file = Path(tmp.name) / 'answer.json'

    def cli(self, *args, unit='main', success=True):
        run = subprocess.run([sys.executable, '-B', str(self.engine), 'project',
                              '--root', str(self.root), '--unit', unit, *args],
                             capture_output=True, text=True)
        if success:
            self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        else:
            self.assertNotEqual(run.returncode, 0, run.stdout)
        return json.loads(run.stdout)

    def select(self, unit='main'):
        return self.cli('select', '--agreement', 'yunxia-license', '--version', '2026.11.29',
                        unit=unit)['selected_agreement']

    def confirm(self, ref, snapshot, assets, unit='main'):
        facts = {
            'confirmed_by': 'Example editor', 'basis': 'Test fixture',
            'identity': {'project_name': 'Sample', 'licensor': 'Example editor', 'role': 'author'},
            'delivery': {'audience': 'readers', 'description': 'source tree'},
            'assets': assets,
            'adoption': {'authorized': True, 'accept_draft': False, 'date': '2026-11-30',
                         'snapshot_id': snapshot['snapshot_id'], 'agreement': ref},
        }
        self.answer_file.write_text(json.dumps(facts), encoding='utf-8')
        self.cli('answer', '--input', str(self.answer_file), unit=unit)
        self.cli('generate', '--mode', 'adopt', '--write', unit=unit)

    def test_existing_license_draft_to_adoption_and_final_delivered_readme_hash(self):
        readme = self.root / 'README.md'
        initial = ('# 示例\n\n项目简介。\n\n## 用法\n\n示例。\n\n'
                   '## 许可与声明\n\n旧模块继续适用[原许可](LICENSE.md)。\n')
        readme.write_bytes(initial.replace('\n', '\r\n').encode())
        readme.chmod(0o640)
        origin = b'Existing terms for the legacy module.\n'
        (self.root / 'LICENSE.md').write_bytes(origin)
        ref = self.select()
        args = ['--language', 'zh', '--scope-text', '本项目原创说明']
        before = readme.read_bytes()
        self.cli('readme', '--mode', 'adopt', *args, '--write', success=False)
        self.cli('readme', '--mode', 'draft', *args)
        self.assertEqual(readme.read_bytes(), before)
        self.cli('readme', '--mode', 'draft', *args, '--write')
        draft = readme.read_text(encoding='utf-8')
        self.assertIn('拟采用', draft)
        self.assertNotIn('.yunxia/', draft)
        self.assertNotIn('(PROJECT-RIGHTS.md)', draft)
        self.assertFalse(self.cli('readme', '--mode', 'draft', *args, '--write')['changed'])

        source = {'paths': ['README.md'], 'disposition': 'selected',
                  'origin': 'human', 'basis': 'Original example documentation'}
        upstream = {'paths': ['LICENSE.md'], 'disposition': 'preserve',
                    'origin': 'third_party', 'basis': 'Legacy module terms', 'license_files': ['LICENSE.md']}
        self.confirm(ref, self.cli('scan'), [source, upstream])
        self.cli('readme', '--mode', 'adopt', *args, '--write')
        final = readme.read_bytes()
        content = final.decode()
        self.assertNotIn('拟采用', content)
        self.assertIn('已采用', content)
        self.assertIn('2026.11.29', content)
        self.assertIn('本项目原创说明', content)
        self.assertEqual(content.count('## 许可与声明'), 1)
        self.assertLess(content.index('## 用法'), content.index('## 许可与声明'))
        self.assertIn('[原许可](LICENSE.md)', content)
        self.assertIn('(LICENSE.yunxia-2026.11.29.md)', content)
        self.assertIn('(PROJECT-RIGHTS.md)', content)
        self.assertEqual((self.root / 'LICENSE.md').read_bytes(), origin)
        for path in re.findall(r'\]\(([^)]+)\)', content):
            self.assertTrue((self.root / path).is_file(), path)
        self.assertEqual(readme.stat().st_mode & 0o777, 0o640)
        self.assertNotIn(b'\n', final.replace(b'\r\n', b''))

        retry = self.cli('readme', '--mode', 'adopt', *args, '--write')
        self.assertFalse(retry['changed'])
        self.assertFalse(retry['written'])
        self.assertTrue(retry['scope_refresh_pending'])
        self.assertEqual(readme.read_bytes(), final)
        altered = self.cli('readme', '--mode', 'adopt', '--language', 'zh',
                           '--scope-text', '其他范围', '--write', success=False)
        self.assertEqual(altered['error'], 'SCAN_STALE')
        self.assertEqual(readme.read_bytes(), final)
        self.cli('verify-all', success=False)
        snapshot = self.cli('scan')
        self.assertEqual(snapshot['changes']['changed'], ['README.md'])
        self.confirm(ref, snapshot, [source])
        self.assertFalse(self.cli('readme', '--mode', 'adopt', *args, '--write')['changed'])
        self.assertEqual(readme.read_bytes(), final)
        self.assertIn('| README.md | ' + hashlib.sha256(final).hexdigest() + ' |',
                      (self.root / 'PROJECT-RIGHTS.md').read_text(encoding='utf-8'))
        delivery = self.root.parent / 'delivery.zip'
        with zipfile.ZipFile(delivery, 'w') as package:
            for file in self.root.iterdir():
                if file.is_file():
                    package.write(file, file.name)
        self.assertTrue(self.cli('verify-all', '--artifact', str(delivery))['all_units_ready'])

        refused = self.cli('readme', '--mode', 'draft', *args, '--write', success=False)
        self.assertEqual(refused['error'], 'README_ADOPTION_EXISTS')
        (self.root / 'LICENSE.yunxia-2026.11.29.md').write_text('Different text\n', encoding='utf-8')
        self.cli('readme', '--mode', 'adopt', *args, '--write', success=False)
        self.assertEqual(readme.read_bytes(), final)

        # Recipients receive the public statements and README, without the
        # private generation record that normally prevents a downgrade.
        self.root = self.root.parent / 'recipient'
        with zipfile.ZipFile(delivery) as package:
            package.extractall(self.root)
        self.assertFalse((self.root / '.yunxia').exists())
        received = self.root / 'README.md'
        self.select()
        for language in ('zh', 'en'):
            refused = self.cli('readme', '--mode', 'draft', '--language', language,
                               '--scope-text', 'another scope', '--write', success=False)
            self.assertEqual(refused['error'], 'README_ADOPTION_EXISTS')
            self.assertEqual(received.read_bytes(), final)

        # An independent unit may start and revise its own proposal here.
        self.select('docs')
        for scope in ('the manual', 'the revised manual'):
            self.cli('readme', '--mode', 'draft', '--language', 'en', '--scope-text', scope,
                     '--write', unit='docs')
            updated = received.read_text(encoding='utf-8')
            self.assertIn('for ' + scope + '.', updated)
            self.assertIn(next(line for line in content.splitlines() if '本项目已采用' in line), updated)

    def test_named_unit_links_from_localized_readme_resolve_to_its_own_files(self):
        docs = self.root / 'docs'
        docs.mkdir()
        readme = docs / 'README.en.md'
        readme.write_text('# Manual\n\nIntro.\n\n## Usage\n\nExample.\n', encoding='utf-8')
        self.cli('scope', '--path', 'docs', unit='docs')
        ref = self.select('docs')
        asset = {'paths': ['docs/README.en.md'], 'disposition': 'selected',
                 'origin': 'human', 'basis': 'Original manual'}
        self.confirm(ref, self.cli('scan', unit='docs'), [asset], unit='docs')
        self.cli('readme', '--path', 'docs/README.en.md', '--mode', 'adopt', '--language', 'en',
                 '--scope-text', 'the original manual', '--write', unit='docs')
        text = readme.read_text(encoding='utf-8')
        self.assertIn('the original manual', text)
        self.assertLess(text.index('## License'), text.index('## Usage'))
        for name in ('LICENSE.md', 'PROJECT-RIGHTS.md'):
            target = '../licenses/docs/' + name
            self.assertIn('](' + target + ')', text)
            self.assertTrue((readme.parent / target).is_file())
