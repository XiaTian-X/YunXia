import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))

from yunxia.project.readme import update_readme


class ReadmeFormatting(unittest.TestCase):
    def setUp(self):
        self.proposed = 'The documentation proposes YunXia 2026.11.29.'
        self.adopted = 'The documentation uses [YunXia](LICENSE.md). [Scope](PROJECT-RIGHTS.md).'

    def edit(self, text, summary=None, **kwargs):
        return update_readme(text, heading='License and notices',
                             summary=summary or self.adopted, **kwargs)

    def test_reuses_plural_and_bilingual_license_sections(self):
        for title in ('Licenses', '许可声明', 'License and Attribution', 'License / 许可证'):
            with self.subTest(title=title):
                original = f'# Demo\n\n## Usage\n\nRun.\n\n## {title}\n\nFonts keep their own terms.\n'
                updated = self.edit(original)
                self.assertEqual([line for line in updated.splitlines() if line.startswith('## ')],
                                 ['## Usage', '## ' + title])
                self.assertIn('Fonts keep their own terms.', updated)
                self.assertEqual(self.edit(updated), updated)

    def test_existing_section_and_author_material_stay_in_place_on_rerun(self):
        text = ('# App\n\nIntro.\n\n## Contents\n\n- [Usage](#usage)\n'
                '- [Licensing](#licensing)\n\n## Usage\n\nConfigure it.\n\n'
                '## Licensing\n\nOriginal code is under MIT.\n\n### Third-party font\n\nOFL.\n')
        proposed = self.edit(text, self.proposed)
        adopted = self.edit(proposed)
        self.assertEqual(adopted, self.edit(adopted))
        self.assertNotIn(self.proposed, adopted)
        self.assertIn('## Usage\n\nConfigure it.\n\n## Licensing\n\nOriginal code is under MIT.\n', adopted)
        self.assertEqual(adopted.count('## Licensing'), 1)
        self.assertEqual(adopted.count('](#licensing)'), 1)
        self.assertEqual(adopted.count(self.adopted), 1)
        self.assertLess(adopted.index(self.adopted), adopted.index('### Third-party'))
        self.assertTrue(adopted.endswith('### Third-party font\n\nOFL.\n'))

    def test_adds_after_current_status_and_updates_markdown_contents(self):
        text = ('# 工具\n\n简介。\n\n## 目录\n\n* [当前状态](#当前状态)\n'
                '* [安装](#安装)\n\n## 当前状态\n\n使用中。\n\n## 安装\n\n命令。\n')
        def edit(doc):
            return update_readme(doc, heading='许可与声明', summary='原创文档已采用允夏。')
        updated = edit(text)
        self.assertIn('使用中。\n\n## 许可与声明', updated)
        self.assertLess(updated.index('## 许可与声明'), updated.index('## 安装'))
        self.assertEqual(updated.count('* [许可与声明](#许可与声明)'), 1)
        self.assertIn('* [当前状态](#当前状态)\n* [许可与声明](#许可与声明)\n* [安装](#安装)', updated)
        self.assertEqual(edit(updated), updated)

    def test_uses_existing_html_navigation_without_creating_a_directory(self):
        text = ('<h1>App</h1>\n<p align="center">\n  <a href="#status">Status</a> ·\n'
                '  <a href="#install">Install</a>\n</p>\n\n## Status\n\nReady.\n\n## Install\n')
        updated = self.edit(text)
        self.assertIn('<a href="#license-and-notices">License and notices</a>', updated)
        self.assertEqual(updated.count('<p align="center">'), 1)
        self.assertIn('<a href="#status">Status</a> ·\n  <a href="#license-and-notices">License and notices</a> ·\n'
                      '  <a href="#install">Install</a>\n</p>', updated)
        self.assertLess(updated.index('## License and notices'), updated.index('## Install'))
        self.assertEqual(self.edit(updated), updated)
        no_list = self.edit('# App\n\nIntro.\n\n## Install\n')
        self.assertNotIn('](#license', no_list)

    def test_accurate_manual_summary_is_reused_and_conflicting_prose_kept(self):
        text = '# App\n\n## LICENSE\n\n' + self.adopted + '\n'
        self.assertEqual(text, self.edit(text))
        for ambiguous in (text.replace(self.adopted, 'This component uses YunXia on other terms.'),
                          text + '\n## License and notices\n',
                          text + '\n<!-- yunxia:readme:main:start -->'):
            with self.assertRaisesRegex(ValueError, 'README_MANUAL_REVIEW_REQUIRED'):
                self.edit(ambiguous)

    def test_independent_units_ignore_examples_and_preserve_line_endings(self):
        text = '\ufeff# App\r\n\r\n```md\r\n## License\r\n<!-- yunxia:readme:main:end -->\r\n```\r\n\r\n## Install\r\n'
        first = self.edit(text, 'The documentation proposes YunXia.', unit='docs')
        both = self.edit(first, 'The core uses YunXia.', unit='code')
        changed = self.edit(both, 'The documentation uses YunXia.', unit='docs')
        self.assertIn('The core uses YunXia.', changed)
        self.assertNotIn('The documentation proposes', changed)
        self.assertTrue(changed.startswith(text.split('## Install')[0]))
        self.assertNotIn('\n', changed.replace('\r\n', ''))
        self.assertEqual(changed, self.edit(changed, 'The core uses YunXia.', unit='code'))

    def test_explicit_localized_position_and_setext_heading(self):
        text = ('Projet\n======\n\nPrésentation\n------------\n\nTexte.\n\n'
                'Installation\n------------\n\nUtilisation.\n')
        options = dict(heading='Autorisation', summary='Le guide propose YunXia.', after='Présentation')
        updated = update_readme(text, **options)
        self.assertIn('Texte.\n\n## Autorisation', updated)
        self.assertEqual(updated, update_readme(updated, **options))

    def test_styled_headings_and_custom_anchor_reuse_existing_entry(self):
        for title in ('📄 License', 'License (MIT)', '开源许可'):
            with self.subTest(title=title):
                text = ('# Project\n\n## Contents\n\n- [Usage](#usage)\n'
                        f'- [Terms](#legal)\n\n## Usage\n\nRun it.\n\n<a id="legal"></a>\n\n## {title}\n\nMIT.\n')
                updated = self.edit(text)
                self.assertEqual(updated.count('](#legal)'), 1)
                self.assertEqual(updated.count('## License and notices'), 0)
                self.assertNotIn('[License and notices]', updated)
                self.assertLess(updated.index('## Usage'), updated.index('MIT.'))
                self.assertEqual(updated, self.edit(updated))

    def test_inserts_after_introduction_outside_late_nested_status(self):
        text = '# Introduction\n\nProject purpose.\n\n## Architecture\n\n### Status\n\nStable.\n'
        updated = self.edit(text)
        self.assertIn('Project purpose.\n\n## License and notices', updated)
        self.assertLess(updated.index('## License and notices'), updated.index('## Architecture'))
        text = 'Project introduction.\n\nUse the following build command.\n'
        updated = self.edit(text)
        self.assertLess(updated.index('## License and notices'), updated.index('Use the following'))

    def test_complex_table_of_contents_requests_an_in_place_manual_edit(self):
        for nav in ('## Contents\n\n[Install](#install) • [FAQ](#faq)',
                    '<nav>[Install](#install) • [FAQ](#faq)</nav>'):
            with self.subTest(nav=nav), self.assertRaisesRegex(ValueError, 'README_MANUAL_REVIEW_REQUIRED'):
                self.edit(f'# Project\n\n{nav}\n\n## Install\n')

    def test_unsectioned_readme_with_title_preserves_yaml_and_introduction(self):
        doc = '---\ntitle: Example\n---\n\n# App\n\nIntro paragraph.\n\nMore usage without headings.\n'
        updated = self.edit(doc)
        self.assertTrue(updated.startswith(doc.split('More usage')[0] + '## License and notices'))
        self.assertTrue(updated.endswith('More usage without headings.\n'))
        with self.assertRaisesRegex(ValueError, 'README_MANUAL_REVIEW_REQUIRED'):
            self.edit('# App\n\n<p>\nline one\n\nline two\n</p>\n')

    def test_damaged_and_unversioned_markers_request_manual_review(self):
        managed = self.edit('# App\n\nIntro.\n')
        marker = next(line for line in managed.splitlines() if ':start' in line)
        for changed in ('<!-- yunxia:readme:main:start -->',
                        '<!-- yunxia:readme:main:start sha256=' + '0' * 64 + ' -->',
                        '<!-- yunxia:readme:main:start sha256=unknown -->'):
            with self.subTest(marker=changed), self.assertRaisesRegex(ValueError, 'README_MANUAL_REVIEW_REQUIRED'):
                self.edit(managed.replace(marker, changed), self.proposed)

    def test_manual_exception_inserted_in_a_managed_paragraph_is_protected(self):
        managed = self.edit('# App\n\nIntro.\n')
        for changed in (self.adopted + ' Icons retain their upstream license.',
                        self.adopted + '\n\nExcept icons, which retain the upstream notice.',
                        '### Licensing exceptions'):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, 'README_MANUAL_REVIEW_REQUIRED'):
                self.edit(managed.replace(self.adopted, changed), self.proposed)

    def test_linked_license_heading_in_place_and_navigation_uses_visible_text(self):
        doc = ('# Project\n\n## Contents\n\n- [Install](#install)\n\n## Install\n\nRun A.\n\n'
               '## [License](LICENSE.md)\n\nMIT.\n')
        edited = self.edit(doc)
        self.assertEqual(edited.count('## [License](LICENSE.md)'), 1)
        self.assertNotIn('## License and notices', edited)
        self.assertIn('- [License](#license)\n', edited)
        self.assertLess(edited.index('## [License](LICENSE.md)'), edited.index(self.adopted))
        self.assertEqual(edited, self.edit(edited))

    def test_ordered_contents_use_existing_numbering_and_custom_order_is_preserved(self):
        text = ('# App\n\n## Contents\n\n1. [Status](#ready)\n2. [Install](#install)\n\n'
                '<a id="ready"></a>\n\n## Status\n\nReady.\n\n## Install\n')
        updated = self.edit(text)
        self.assertIn('1. [Status](#ready)\n2. [License and notices](#license-and-notices)\n3. [Install](#install)', updated)
        self.assertEqual(updated, self.edit(updated))
        custom = text.replace('1. [Status](#ready)\n2. [Install](#install)',
                              '1. [Install](#install)\n2. [Status](#ready)')
        with self.assertRaisesRegex(ValueError, 'README_MANUAL_REVIEW_REQUIRED'):
            self.edit(custom)

    def test_emphasized_and_numbered_license_reuse_the_existing_heading_and_anchor(self):
        intro = ('# Paper Mill\n\n## Contents\n\n- [API settings](#api_settings)\n'
                 '- [License](#license)\n\n## API_settings\n\nUse the CLI.\n\n')
        headings = (('_License_', 'license'), ('__License__', 'license'),
                    ('[_License_](LICENSE.md)', 'license'), ('_[License](LICENSE.md)_', 'license'),
                    ('8. License', '8-license'), ('8、许可声明', '8许可声明'))
        for heading, anchor in headings:
            with self.subTest(heading=heading):
                doc = intro.replace('#license)', f'#{anchor})') + f'## {heading}\n\nSources use MIT. Fonts retain SIL OFL.\n'
                updated = self.edit(doc)
                self.assertTrue(updated.startswith(doc))
                self.assertNotIn('## License and notices', updated)
                self.assertEqual(updated.count(f'](#{anchor})'), 1)
                self.assertEqual(updated, self.edit(updated))
                without_entry = doc.replace(f'- [License](#{anchor})\n', '')
                self.assertIn(f'](#{anchor})', self.edit(without_entry))
        # An unpaired trailing underscore is part of the name and its fragment.
        doc = intro.replace('License](#license)', 'License_](#license_)') + '## License_\n'
        updated = self.edit(doc)
        self.assertIn('## License and notices\n', updated)
        self.assertIn('[License_](#license_)', updated)

    def test_license_summary_preserves_anchors_on_handwritten_exceptions(self):
        intro = ('# Paper Mill\n\n## License\n\nSources use MIT. '
                 'See [font exceptions](#fonts).\n\n')
        exception = '<a id="fonts"></a>\n\n### Third-party fonts\n\nFonts retain SIL OFL.\n'
        updated = self.edit(intro + exception)
        self.assertTrue(updated.startswith(intro))
        self.assertTrue(updated.endswith(exception))
        self.assertLess(updated.index(self.adopted), updated.index('<a id="fonts">'))
        self.assertEqual(updated, self.edit(updated))
