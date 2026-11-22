"""Latest follows completion of publication, even for opaque version labels."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from yunxia.common import CatalogError
from yunxia.publication import _latest_entry


def released(aid, version, instant):
    return {"agreement_id": aid, "version": version, "status": "released",
            "_manifest": f"registry/{aid}/{version}.json",
            "publication": {"receipt": {"verified_at": instant}}}


class PublicationOrder(unittest.TestCase):
    def test_selects_by_instant_per_agreement_ignoring_ineligible_records(self):
        early = released("one", "zebra", "2026-11-22T09:00:00+08:00")
        late = released("one", "alder", "2026-11-22T01:01:00Z")
        other = released("two", "hemlock", "2026-11-23T00:00:00Z")
        entries = [dict(other, agreement_id="one", withdrawal={"reason": "withdrawn"}),
                   late, other, early]
        entries.extend({"agreement_id": "one", "status": status}
                       for status in ("imported-draft", "candidate", "prepared"))
        self.assertIs(_latest_entry(entries, "one"), late)
        self.assertIs(_latest_entry(entries, "two"), other)
        self.assertIsNone(_latest_entry(entries, "unknown"))

    def test_legacy_receipts_with_identical_instants_do_not_break_ties_by_name(self):
        a = released("one", "first", "2026-11-22T01:00:00Z")
        b = released("one", "second", "2026-11-22T09:00:00+08:00")
        with self.assertRaises(CatalogError) as caught:
            _latest_entry([a, b], "one")
        self.assertEqual(caught.exception.code, "LATEST_RELEASE_ORDER_AMBIGUOUS")
        self.assertEqual(set(caught.exception.paths), {a["_manifest"], b["_manifest"]})
        newest = released("one", "last", "2026-11-22T01:00:00.000001Z")
        self.assertIs(_latest_entry([a, b, newest], "one"), newest)
