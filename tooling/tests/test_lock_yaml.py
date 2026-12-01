from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.lock_yaml import LockYAMLError, load_mapping


class GeneratedLockYAML(unittest.TestCase):
    def test_mapping_quotes_flows_and_sequences_keep_versions_and_keys(self):
        doc = """---
lockfileVersion: '9.0' # ignored
importers:
  .:
    dependencies:
      '@sample/core': {specifier: ^1, version: '1.2.0(peer@2)'}
packages:
  "x@npm:^1, x@npm:~1.2":
    resolution: {integrity: sha512-Ab+==, nested: [one, "two,three", {flag: true}]}
    values:
    - name: 'can''t'
      scopes: [win32, linux]
    - name: plain#hash # comment
...
"""
        result = load_mapping(doc)
        self.assertEqual(result['lockfileVersion'], '9.0')
        self.assertEqual(result['importers']['.']['dependencies']['@sample/core']['version'], '1.2.0(peer@2)')
        pkg = result['packages']['x@npm:^1, x@npm:~1.2']
        self.assertEqual(pkg['resolution'], {'integrity':'sha512-Ab+==', 'nested':['one','two,three',{'flag':'true'}]})
        self.assertEqual(pkg['values'], [{'name':"can't", 'scopes':['win32','linux']}, {'name':'plain#hash'}])
        self.assertEqual(load_mapping("x: \"a\\u0020b\"\r\n"), {'x':'a b'})

    def test_unsupported_or_ambiguous_syntax_is_a_gap(self):
        for doc in ('a: 1\n"a": 2', 'a: {b: 1, b: 2}', 'a: &base value', 'a: *base',
                    'a: !custom value', '<<: map', 'a: |2\n  one', 'a: "missing',
                    'a: [one, two', 'a: "one"suffix', 'a: one\n  continuation',
                    'a: a: b', 'a: one\n---\nb: two', 'a:\n\tkey: b',
                    'a: ' + '['*80 + '1' + ']'*80):
            with self.subTest(doc=doc), self.assertRaises(LockYAMLError):
                load_mapping(doc)

    def test_urls_are_data_and_comments_do_not_rewrite_quoted_content(self):
        self.assertEqual(load_mapping('x: "https://x.invalid/?a:#b" # local\ny: https://y.invalid/#part'),
                         {'x':'https://x.invalid/?a:#b', 'y':'https://y.invalid/#part'})

    def test_literal_and_folded_metadata_do_not_consume_later_packages(self):
        data = "p:\n  deprecated: |-\n    old: value\n    # remains text\n\n  note: >\n    first\n    next\n\n    paragraph\n  empty: |\nother: end # looks like: |\n"
        self.assertEqual(load_mapping(data), {'p':{'deprecated':'old: value\n# remains text',
                         'note':'first next\nparagraph\n','empty':''},'other':'end'})
