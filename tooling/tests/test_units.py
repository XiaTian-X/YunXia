import copy
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tooling/src'))
from yunxia.project import workflow as w
from yunxia.catalog import reference
from support import copy_catalog, supported_catalog as Catalog


class Units(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'project';self.root.mkdir()
        self.catalog_root=copy_catalog(Path(self.temp.name)/'catalog')
        for path,content in [('src/a.py','print(1)\n'),('docs/a.md','A document\n')]:
            p=self.root/path;p.parent.mkdir();p.write_text(content)
        w.configure_unit('main');self.addCleanup(w.configure_unit,'main')
        p=patch.object(w,'catalog',lambda:Catalog(self.catalog_root));p.start();self.addCleanup(p.stop)

    def adopt(self,unit,scope,path,version='0.9.3-draft.2'):
        with w.using_unit(unit),w.lock(self.root):
            w.set_scope(self.root,[scope]);snapshot=w.scan(self.root)
            ref=reference(Catalog(self.catalog_root).select('yunxia-license',version))
            w.select_agreement(self.root,'yunxia-license',version)
            answer={'confirmed_by':'fixture','basis':'private evidence','identity':{'project_name':'fixture','licensor':'fixture author','role':'author'},'delivery':{'audience':'users','description':'source directory'},'assets':[{'paths':[path] if isinstance(path,str) else path,'origin':'human','disposition':'selected','basis':'fixture source'}],'adoption':{'authorized':True,'accept_draft':True,'date':'2026-10-25','snapshot_id':snapshot['snapshot_id'],'agreement':ref}}
            w.answer(self.root,answer);w.generate(self.root,'adopt',True)

    def project_cli(self, unit, *args, expected=0):
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT/'tooling/yunxia.py'), 'project', '--root', str(self.root),
             '--unit', unit, *args], text=True, capture_output=True,
            env=dict(os.environ, YUNXIA_CATALOG_ROOT=str(self.catalog_root),
                     YUNXIA_ADAPTERS_PATH=str(self.catalog_root/'adapters.json')))
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def adoption_input(self, unit, date):
        with w.using_unit(unit):
            adoption = w.load_state(self.root)['adoption']
        payload = {k: adoption[k] for k in ('authorized', 'accept_draft', 'snapshot_id', 'agreement')}
        payload['date'] = date
        path = Path(self.temp.name)/'answer.json'
        path.write_text(json.dumps({'confirmed_by': 'fixture', 'basis': 'explicit correction', 'adoption': payload}))
        return str(path)

    def test_restoring_a_transferred_path_rechecks_historical_answers_before_adoption(self):
        (self.root/'src/b.py').write_text('print(2)\n')
        self.adopt('code', 'src', ['src/a.py', 'src/b.py'])
        with w.using_unit('code'):
            w.set_scope(self.root, ['src/a.py'])
            w.scan(self.root)
        self.adopt('moved', 'src/b.py', 'src/b.py', '0.9.2-draft.1')
        with w.using_unit('code'):
            w.set_scope(self.root, ['src'])
            w.scan(self.root)
        answer = self.adoption_input('code', '2026-10-25')
        before = (self.root/'.yunxia/units/code/state.json').read_bytes()
        for args in [('answer', '--input', answer), ('generate', '--mode', 'adopt', '--write')]:
            with self.subTest(command=args[0]):
                result = self.project_cli('code', *args, expected=2)
                self.assertEqual((result['error'], result['paths']), ('ADOPTION_SCOPE_OVERLAP', ['src/b.py']))
        self.assertEqual((self.root/'.yunxia/units/code/state.json').read_bytes(), before)
        result = self.project_cli('code', 'verify', expected=2)
        self.assertIn({'code': 'ADOPTION_SCOPE_OVERLAP', 'paths': ['src/b.py']}, result['issues'])

    def test_corrected_adoption_date_invalidates_current_and_legacy_material(self):
        self.adopt('main', 'src', 'src/a.py')
        with w.using_unit('main'):
            state_path = self.root/w.STATE
            state = w.load_state(self.root)
        state['generations']['adopt'].pop('adoption_date')
        state_path.write_bytes(w.encoded(state))
        self.assertTrue(self.project_cli('main', 'verify')['structure_valid'])
        for date in ('2026-10-26', '2026-10-27'):
            with self.subTest(date=date):
                self.project_cli('main', 'answer', '--input', self.adoption_input('main', date))
                result = self.project_cli('main', 'verify-all', expected=2)
                self.assertFalse(result['all_units_ready'])
                self.assertIn({'code': 'GENERATION_STALE', 'paths': ['PROJECT-RIGHTS.md']},
                              result['units']['main']['issues'])
                self.project_cli('main', 'generate', '--mode', 'adopt', '--write')
                self.assertIn('采用日期：' + date, (self.root/'PROJECT-RIGHTS.md').read_text().splitlines())
                self.assertTrue(self.project_cli('main', 'verify')['structure_valid'])

    def test_two_units_have_separate_scopes_outputs_and_version_bindings(self):
        self.adopt('code','src','src/a.py')
        self.adopt('docs','docs','docs/a.md','0.9.2-draft.1')
        self.assertTrue((self.root/'licenses/code/PROJECT-RIGHTS.md').exists())
        self.assertTrue((self.root/'licenses/docs/PROJECT-RIGHTS.md').exists())
        self.assertNotEqual((self.root/'licenses/code/LICENSE.txt').read_bytes(),(self.root/'licenses/docs/LICENSE.txt').read_bytes())
        self.assertTrue(w.verify_all(self.root)['structure_valid'])

    def test_other_scope_changes_do_not_invalidate_untouched_unit(self):
        self.adopt('code','src','src/a.py');self.adopt('docs','docs','docs/a.md')
        original=(self.root/'.yunxia/units/code/state.json').read_bytes()
        (self.root/'docs/a.md').write_text('changed')
        with w.using_unit('code'):
            self.assertTrue(w.verify(self.root)['structure_valid'])
            w.scan(self.root);w.generate(self.root,'adopt',True)
        self.assertEqual((self.root/'.yunxia/units/code/state.json').read_bytes(),original)
        with w.using_unit('docs'):
            with self.assertRaises(w.WorkflowError) as cm:w.verify(self.root)
            self.assertEqual(cm.exception.code,'SCAN_STALE')

    def test_overlapping_selected_content_is_rejected_without_state_write(self):
        self.adopt('code','src','src/a.py')
        with self.assertRaises(w.WorkflowError) as cm:self.adopt('other','src','src/a.py')
        self.assertEqual(cm.exception.code,'ADOPTION_SCOPE_OVERLAP')
        self.assertFalse((self.root/'licenses/other/PROJECT-RIGHTS.md').exists())
        with w.using_unit('other'):self.assertFalse(w.load_state(self.root)['answers'])

    def test_scope_must_be_explicit_and_private_paths_are_rejected(self):
        with w.using_unit('code'):
            with self.assertRaises(w.WorkflowError) as cm:w.scan(self.root)
            self.assertEqual(cm.exception.code,'UNIT_SCOPE_REQUIRED')
            for path in ('../outside', '.yunxia', 'src/*', '.github/.private/x', '.github/key.pem',
                         '.github/workflows/.env', 'nested/.github/x', '.gitignore/subfile', '.git/config'):
                with self.subTest(path=path), self.assertRaises(w.WorkflowError):
                    w.set_scope(self.root, [path])

    def test_explicit_public_git_paths_select_only_public_files_and_survive_reload(self):
        public = ('.github/workflows/ci.yml', '.github/CODEOWNERS', '.gitignore', '.gitattributes')
        other = ('.github/.private/note.md', '.github/credentials.json', '.github/cache.key/file',
                 '.github/workflows/.draft.yml', '.github/workflows/id_ed25519',
                 '.yunxia-local/evidence.md', 'dist/generated.md', 'repositories/other/README.md')
        for rel in public + other:
            path = self.root/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture\n')
        scope = ['.github', '.gitignore', '.gitattributes']
        self.project_cli('main', 'scope', '--path', '.github', '--path', '.gitignore', '--path', '.gitattributes')
        self.assertEqual(w.load_state(self.root)['scope'], scope)
        scan = self.project_cli('main', 'scan', '--read-only')
        self.assertEqual(set(scan['files']), set(public))
        self.assertEqual({i['path']: i['reason'] for i in scan['skipped']}, {
            '.github/.private': 'environment_or_metadata', '.github/cache.key': 'potential_secret',
            '.github/credentials.json': 'potential_secret', '.github/workflows/.draft.yml': 'environment_or_metadata',
            '.github/workflows/id_ed25519': 'potential_secret',
        })
        self.project_cli('main', 'scope', '--path', public[0])
        scan = self.project_cli('main', 'scan', '--read-only')
        self.assertEqual(set(scan['files']), {public[0]})
        self.assertEqual(scan['skipped'], [])
        self.adopt('main', public[0], public[0])
        with self.assertRaises(w.WorkflowError) as overlap:
            self.adopt('ci', public[0], public[0])
        self.assertEqual(overlap.exception.code, 'ADOPTION_SCOPE_OVERLAP')

    def test_combined_delivery_checks_all_units_and_private_state(self):
        self.adopt('code','src','src/a.py');self.adopt('docs','docs','docs/a.md')
        dest=Path(self.temp.name)/'delivery';shutil.copytree(self.root,dest,ignore=shutil.ignore_patterns('.yunxia'))
        self.assertTrue(w.verify_all(self.root,dest)['structure_valid'])
        (dest/'.yunxia').mkdir();(dest/'.yunxia/state.json').write_text('private')
        result=w.verify_all(self.root,dest)
        self.assertIn('PRIVATE_STATE_INCLUDED',{x['code'] for x in result['issues']})

    def test_other_units_notice_is_not_silently_licensed(self):
        self.adopt('code','src','src/a.py')
        with w.using_unit('docs'):
            w.set_scope(self.root,['docs']);result=w.scan(self.root)
            self.assertEqual(set(result['files']),{'docs/a.md'})

    def test_named_unit_manual_edits_and_recovery_are_protected(self):
        self.adopt('code','src','src/a.py')
        p=self.root/'licenses/code/PROJECT-RIGHTS.md';p.write_text('manual')
        with w.using_unit('code'):
            with self.assertRaises(w.WorkflowError) as cm:w.generate(self.root,'adopt',True)
            self.assertEqual(cm.exception.code,'MANUAL_EDIT_CONFLICT')
        self.assertEqual(p.read_text(),'manual')

    def test_main_keeps_existing_root_material_layout(self):
        self.adopt('main','src','src/a.py')
        self.assertTrue((self.root/'PROJECT-RIGHTS.md').exists())
        self.assertTrue((self.root/'.yunxia/state.json').exists())
        self.assertTrue(w.verify(self.root)['structure_valid'])

    def test_scope_transfer_keeps_history_without_reserving_removed_paths(self):
        (self.root/'src/b.py').write_text('print(2)\n')
        self.adopt('code','src',['src/a.py','src/b.py'])
        self.adopt('code','src/a.py','src/a.py')
        with w.using_unit('code'):
            state=w.load_state(self.root)
            self.assertEqual(state['answers']['src/b.py']['disposition'],'selected')
            self.assertEqual(w.active_answer(state,'src/b.py'),{})
        self.adopt('moved','src/b.py','src/b.py')
        self.assertTrue(w.verify_all(self.root)['structure_valid'])

    def test_transfer_cannot_make_outdated_previous_public_material_pass(self):
        (self.root/'src/b.py').write_text('print(2)\n')
        self.adopt('code','src',['src/a.py','src/b.py'])
        with w.using_unit('code'):
            w.set_scope(self.root,['src/a.py']);w.scan(self.root)
        self.adopt('moved','src/b.py','src/b.py')
        result=w.verify_all(self.root)
        self.assertFalse(result['structure_valid'])
        self.assertIn('GENERATION_STALE',{x['code'] for x in result['issues']})
        self.adopt('code','src/a.py','src/a.py')
        self.assertTrue(w.verify_all(self.root)['structure_valid'])

    def test_planned_units_are_reported_separately_from_generated_adoptions(self):
        self.adopt('code','src','src/a.py')
        with w.using_unit('planned'):
            w.set_scope(self.root,['docs'])
        for phase in ('configured','scanned','draft-generated'):
            with self.subTest(phase=phase):
                with w.using_unit('planned'):
                    if phase=='scanned':w.scan(self.root)
                    if phase=='draft-generated':
                        w.select_agreement(self.root,'yunxia-license','0.9.3-draft.2')
                        w.generate(self.root,'draft',True)
                result=w.verify_all(self.root)
                self.assertTrue(result['structure_valid'])
                self.assertFalse(result['all_units_ready'])
                self.assertEqual(result['pending_units'][0]['id'],'planned')
                self.assertEqual(set(result['units']),{'code'})

    def test_pending_unit_does_not_hide_unadopted_delivery_files(self):
        self.adopt('code','src','src/a.py')
        with w.using_unit('planned'):
            w.set_scope(self.root,['docs']);w.scan(self.root)
        dest=Path(self.temp.name)/'delivery'
        shutil.copytree(self.root,dest,ignore=shutil.ignore_patterns('.yunxia'))
        result=w.verify_all(self.root,dest)
        self.assertFalse(result['structure_valid'])
        self.assertIn({'code':'UNSCANNED_ARTIFACT_FILE','paths':['docs/a.md']},result['issues'])

    def test_all_planned_is_not_a_vacuous_success(self):
        with w.using_unit('planned'):w.set_scope(self.root,['docs'])
        result=w.verify_all(self.root)
        self.assertFalse(result['structure_valid'])
        self.assertIn('NO_ADOPTED_GENERATIONS',{x['code'] for x in result['issues']})

    def test_aggregate_reports_stale_unit_and_still_checks_other_units(self):
        self.adopt('code','src','src/a.py');self.adopt('docs','docs','docs/a.md')
        (self.root/'src/a.py').write_text('changed')
        result=w.verify_all(self.root)
        self.assertFalse(result['structure_valid'])
        self.assertEqual(set(result['units']),{'code','docs'})
        self.assertTrue(result['units']['docs']['structure_valid'])
        self.assertIn('SCAN_STALE',{x['code'] for x in result['issues']})

    def test_named_unit_interrupted_write_restores_files_and_state(self):
        self.adopt('code','src','src/a.py')
        with w.using_unit('code'):
            before_state=(self.root/w.STATE).read_bytes()
            output='licenses/code/PROJECT-RIGHTS.md'
            before_output=(self.root/output).read_bytes()
            real=w.atomic
            def interrupted(path,content,private=False):
                if path==self.root/w.STATE:raise KeyboardInterrupt()
                return real(path,content,private)
            with w.lock(self.root),patch.object(w,'atomic',side_effect=interrupted),self.assertRaises(KeyboardInterrupt):
                w.transaction(self.root,{output:b'partial new content',w.STATE:b'partial state'})
            self.assertTrue((self.root/w.JOURNAL).exists())
            with self.assertRaises(w.WorkflowError) as cm:w.load_state(self.root)
            self.assertEqual(cm.exception.code,'RECOVERY_REQUIRED')
            with w.lock(self.root,recovery=True):self.assertTrue(w.restore(self.root))
            self.assertEqual((self.root/w.STATE).read_bytes(),before_state)
            self.assertEqual((self.root/output).read_bytes(),before_output)
            self.assertTrue(w.verify(self.root)['structure_valid'])

    def test_named_unit_interrupted_recovery_can_retry_without_touching_other_unit(self):
        self.adopt('code','src','src/a.py');self.adopt('docs','docs','docs/a.md')
        docs_state=(self.root/'.yunxia/units/docs/state.json').read_bytes()
        with w.using_unit('code'):
            state_path=self.root/w.STATE
            output='licenses/code/PROJECT-RIGHTS.md';path=self.root/output
            path.chmod(0o640)
            before_state=state_path.read_bytes();before_output=path.read_bytes()
            real=w.atomic
            def interrupted(path,content,private=False,mode=None):
                real(path,content,private,mode)
                if path==state_path:raise KeyboardInterrupt()
            with w.lock(self.root),patch.object(w,'atomic',side_effect=interrupted),self.assertRaises(KeyboardInterrupt):
                w.transaction(self.root,{output:b'interrupted output',w.STATE:b'interrupted state'})
            journal=(self.root/w.JOURNAL).read_bytes()
            with w.lock(self.root,recovery=True),patch.object(w,'atomic',side_effect=interrupted),self.assertRaises(KeyboardInterrupt):
                w.restore(self.root)
            self.assertEqual(state_path.read_bytes(),before_state)
            self.assertEqual(path.read_bytes(),b'interrupted output')
            self.assertEqual((self.root/w.JOURNAL).read_bytes(),journal)
            with w.lock(self.root,recovery=True):self.assertTrue(w.restore(self.root))
            self.assertEqual(path.read_bytes(),before_output)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o640)
            self.assertFalse((self.root/w.JOURNAL).exists())
            self.assertTrue(w.verify(self.root)['structure_valid'])
        self.assertEqual((self.root/'.yunxia/units/docs/state.json').read_bytes(),docs_state)


if __name__=='__main__':unittest.main()
