"""Required integration acceptance against the explicitly locked real protocol source."""
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tooling/src'))
from yunxia.catalog import Catalog, reference
from yunxia.distribution import source_snapshot
from yunxia.gitstore import read_blob
from yunxia.project import workflow
from yunxia.sources import load_catalog, read_lock, source_path


class RealProtocolMigration(unittest.TestCase):
    def setUp(self):
        self.lock=read_lock(ROOT)
        self.source=next(row for row in self.lock['sources'] if 'yunxia-license' in row['agreements'])
        self.protocol=source_path(ROOT,self.source['id'])

    def test_original_draft_records_and_payloads_are_preserved(self):
        catalog=Catalog(self.protocol,commit=self.source['commit'])
        for version in ('0.9.2-draft.1','0.9.3-draft.1','0.9.3-draft.2'):
            with self.subTest(version=version):
                entry=catalog.select('yunxia-license',version)
                source=entry['source'];folder=Path(source['files']['text.txt']).parent
                original=json.loads(read_blob(self.protocol,source['commit'],(folder/'release.json').as_posix()))
                self.assertEqual(reference(entry),reference(original))
                for key in ('display_name','kind','status','publication','files'):
                    self.assertEqual(entry[key],original[key])
                self.assertEqual(entry['status'],'imported-draft')
                self.assertIsNone(entry['publication'])
                self.assertEqual(source['provenance'],original['source'])
                self.assertNotIn('review',entry)
                for name,digest in original['files'].items():
                    self.assertEqual(entry['_payload'][name],read_blob(self.protocol,source['commit'],(folder/name).as_posix(),digest))

    def test_parent_index_excludes_protocol_repository(self):
        self.assertEqual(subprocess.check_output(['git','ls-files','--','repositories'],cwd=ROOT),b'')
        self.assertFalse((ROOT/'agreements').exists())
        self.assertFalse((ROOT/'registry').exists())

    def test_source_main_is_independent_from_retained_history(self):
        migration=json.loads(read_blob(self.protocol,self.source['commit'],'provenance/repository-migration.json'))
        cutoff=migration['origin']['cutoff_commit']
        result=subprocess.run(['git','merge-base',self.source['commit'],cutoff],cwd=self.protocol,capture_output=True)
        self.assertEqual(result.returncode,1)
        for rel,expected in migration['registry_files'].items():
            self.assertEqual(read_blob(self.protocol,self.source['commit'],rel,expected),read_blob(self.protocol,cutoff,rel,expected))
        paths=subprocess.check_output(['git','ls-tree','-r','--name-only',self.source['commit']],cwd=self.protocol,text=True).splitlines()
        self.assertFalse(any(p.startswith(('tooling/','skills/')) for p in paths))

    def test_composed_real_catalog_preserves_all_three_field_references(self):
        composed=load_catalog(ROOT)
        protocol=Catalog(self.protocol,commit=self.source['commit'])
        for entry in protocol.entries:
            self.assertEqual(composed.resolve(reference(entry))['_text'],entry['_text'])

    def test_2026_11_29_release_generates_the_published_markdown(self):
        catalog = load_catalog(ROOT)
        release = catalog.select('yunxia-license', '2026.11.29')
        self.assertEqual(release['status'], 'released')
        self.assertEqual(release['publication']['state'], 'published')
        self.assertIn('adopt', release['capabilities'])
        expected = read_blob(self.protocol, release['source']['commit'],
                             release['source']['files']['LICENSE.md'], release['sha256'])
        with tempfile.TemporaryDirectory() as folder, patch.object(workflow, 'catalog', return_value=catalog):
            project = Path(folder)
            (project / 'example.md').write_text('Original example.\n', encoding='utf-8')
            with workflow.lock(project):
                scan = workflow.scan(project)
                workflow.select_agreement(project, 'yunxia-license', '2026.11.29')
                workflow.answer(project, {
                    'confirmed_by': 'Fixture author', 'basis': 'Integration test only',
                    'identity': {'project_name': 'Example', 'licensor': 'Fixture author', 'role': 'author'},
                    'delivery': {'audience': 'readers', 'description': 'Markdown files'},
                    'assets': [{'paths': ['example.md'], 'disposition': 'selected',
                                'origin': 'human', 'basis': 'Original fixture text'}],
                    'adoption': {'authorized': True, 'accept_draft': False, 'date': '2026-11-29',
                                 'snapshot_id': scan['snapshot_id'], 'agreement': reference(release)},
                })
                workflow.generate(project, 'adopt', write=True)
            self.assertEqual((project / 'LICENSE.md').read_bytes(), expected)
            rights = (project / 'PROJECT-RIGHTS.md').read_text(encoding='utf-8')
            for field in ('Fixture author', 'example.md', '2026.11.29', release['sha256']):
                self.assertIn(field, rights)
            self.assertTrue(workflow.verify(project)['structure_valid'])

    def test_offline_tool_license_and_notices_ship_with_the_engine(self):
        release = load_catalog(ROOT).select('yunxia-license', '2026.12.12')
        files = source_snapshot(ROOT)['files']
        self.assertEqual((ROOT / 'LICENSE.md').read_bytes(), release['_text'])
        self.assertEqual(files['LICENSE.md'], release['_text'])
        for document in (files['SKILL.md'], files['NOTICES.md']):
            self.assertIn(release['version'].encode(), document)
            self.assertIn('后续正式版'.encode(), document)
        self.assertIn(release['sha256'].encode(), files['NOTICES.md'])
        self.assertEqual(files['NOTICES.md'], (ROOT / 'skills/yunxia/NOTICES.md').read_bytes())
        self.assertIn(b'](NOTICES.md)', files['SKILL.md'])
        self.assertIn(b'](LICENSE.md)', files['NOTICES.md'])
        exporter = 'scripts/export-gradle-dependencies.gradle'
        self.assertEqual(files[exporter], (ROOT/'skills/yunxia'/exporter).read_bytes())
        self.assertIn(exporter.encode(), files['NOTICES.md'])
        self.assertFalse(any(name.startswith(('tooling/ci/', 'tooling/fixtures/')) for name in files))


if __name__=='__main__':unittest.main()
