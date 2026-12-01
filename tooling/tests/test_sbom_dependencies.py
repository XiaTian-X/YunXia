import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tooling/src'))
from yunxia.project.sbom_dependencies import sbom_report


def cdx(**fields):
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", **fields}


def spdx(**fields):
    return {"spdxVersion": "SPDX-2.3", "SPDXID": "SPDXRef-DOCUMENT", **fields}


def package(name, ref):
    return {"SPDXID": ref, "name": name, "versionInfo": "1.0"}


class SoftwareBillOfMaterials(unittest.TestCase):
    def test_cyclonedx_supported_versions_preserve_subjects_scopes_licenses_and_edges(self):
        for version in ("1.5", "1.6"):
            with self.subTest(version=version):
                generator = {"name": "Example tool", "version": "1.0"}
                tools = [generator] if version == "1.5" else {"components": [generator]}
                report = sbom_report(cdx(
                    specVersion=version,
                    metadata={"tools": tools, "lifecycles": [{"phase": "build"}],
                              "component": {"type": "application", "name": "app", "bom-ref": "root"}},
                    components=[{"type": "library", "name": "shared", "bom-ref": "one", "version": "1.0",
                                 "purl": "pkg:npm/%40scope/shared@1.0", "scope": "optional",
                                 "licenses": [{"expression": "(MIT OR Apache-2.0) AND LicenseRef-Sample"}],
                                 "components": [{"type": "library", "name": "shared", "bom-ref": "two",
                                                 "licenses": [{"license": {"id": "ISC"}}]}]}],
                    dependencies=[{"ref": "root", "dependsOn": ["one"]}, {"ref": "one", "dependsOn": []}],
                    compositions=[{"aggregate": "incomplete", "dependencies": ["root"]}],
                ))
                root, direct, nested = report["components"]
                self.assertEqual(report["root_components"], [root["id"]])
                self.assertEqual(report["generators"], [generator])
                self.assertEqual(report["lifecycle_phases"], ["build"])
                self.assertEqual(report["relationships"], [
                    {"from": root["id"], "to": direct["id"], "kind": "depends_on", "relationship_type": "dependsOn"}])
                self.assertEqual(direct["purl"], "pkg:npm/%40scope/shared@1.0")
                self.assertEqual(direct["scope"], "optional")
                self.assertEqual(direct["licenses"], [{"expression": "(MIT OR Apache-2.0) AND LicenseRef-Sample"}])
                self.assertEqual(nested["licenses"], [{"id": "ISC"}])
                self.assertEqual(nested["parent"], direct["id"])
                self.assertEqual(direct["dependency_evidence"], "reported_empty")
                self.assertEqual(nested["dependency_evidence"], "unknown")
                self.assertEqual(report["compositions"], [{"aggregate": "incomplete", "dependencies": [root["id"]]}])
                self.assertEqual(report["issues"], [])

    def test_explicit_empty_graph_and_missing_graph_are_distinct_neither_proves_complete(self):
        items = [{"name": "known", "type": "library", "bom-ref": "r"}]
        for fields, evidence, per_node in (
            ({}, "unknown", "unknown"),
            ({"dependencies": []}, "empty_list", "unknown"),
            ({"dependencies": [{"ref": "r"}]}, "reported", "reported_empty"),
        ):
            with self.subTest(fields=fields):
                report = sbom_report(cdx(components=items, **fields))
                self.assertEqual(report["graph_evidence"], evidence)
                self.assertEqual(report["components"][0]["dependency_evidence"], per_node)
                self.assertEqual(report["completeness"], "unknown")

    def test_provides_only_is_distinct_from_declaring_an_empty_dependency_list(self):
        items = [{"name": "library", "bom-ref": "lib"}, {"name": "standard", "bom-ref": "std"}]
        for fields, node_status, graph in (
            ({}, "unknown", "unknown"),
            ({"dependsOn": []}, "reported_empty", "reported"),
            ({"dependsOn": "wrong type"}, "unknown", "unknown"),
        ):
            with self.subTest(fields=fields):
                entry = {"ref": "lib", "provides": ["std"], **fields}
                report = sbom_report(cdx(components=items, dependencies=[entry]))
                self.assertEqual(report["components"][0]["dependency_evidence"], node_status)
                self.assertEqual(report["graph_evidence"], graph)
                self.assertFalse(report["relationships"])
                self.assertEqual(report["other_relationships"][0]["kind"], "provides")
        legacy = sbom_report(cdx(specVersion="1.5", components=items, dependencies=[{"ref": "lib", "provides": ["std"]}]))
        self.assertFalse(legacy["other_relationships"])
        self.assertIn({"reason": "unsupported_sbom_field", "field": "provides"}, legacy["issues"])

    def test_ambiguous_and_external_references_never_create_guessed_edges(self):
        report = sbom_report(cdx(
            components=[{"name": "a", "bom-ref": "a"}, {"name": "b", "bom-ref": "a"},
                        {"name": "c", "bom-ref": "c"}],
            dependencies=[{"ref": "c", "dependsOn": ["a", "external", {}]}],
        ))
        self.assertEqual(len(report["components"]), 3)
        self.assertEqual(report["relationships"], [])
        self.assertEqual({i["reason"] for i in report["issues"]},
                         {"duplicate_component_reference", "unresolved_component_reference"})

    def test_spdx_forward_inverse_and_nondependency_relationships(self):
        app, lib, test = "SPDXRef-app", "SPDXRef-lib", "SPDXRef-test"
        def relation(left, kind, right):
            return {"spdxElementId": left, "relationshipType": kind, "relatedSpdxElement": right}
        report = sbom_report(spdx(
            packages=[package("app", app),
                      {**package("lib", lib), "licenseDeclared": "MIT OR DocumentRef-L:LicenseRef-Custom",
                       "licenseConcluded": "NOASSERTION", "externalRefs": [
                           {"referenceType": "purl", "referenceLocator": "pkg:cargo/lib@1.0"}]},
                      {**package("test", test), "licenseDeclared": "NONE"}],
            documentDescribes=[app], creationInfo={"creators": ["Tool: Example-1.2", "Person: Jane"]},
            relationships=[relation("SPDXRef-DOCUMENT", "DESCRIBES", app), relation(app, "DEPENDS_ON", lib),
                           relation(test, "TEST_DEPENDENCY_OF", app), relation(lib, "CONTAINS", test),
                           relation(lib, "DEPENDS_ON", "NOASSERTION")],
        ))
        root, dep, test_dep = report["components"]
        self.assertEqual(report["root_components"], [root["id"]])
        self.assertEqual(report["generators"], [{"name": "Example-1.2"}])
        self.assertEqual(dep["license_declared"], "MIT OR DocumentRef-L:LicenseRef-Custom")
        self.assertEqual(dep["license_concluded"], "NOASSERTION")
        self.assertEqual(dep["purls"], ["pkg:cargo/lib@1.0"])
        self.assertEqual(test_dep["license_declared"], "NONE")
        self.assertNotIn("license_concluded", test_dep)
        self.assertEqual(dep["relationship_assertions"], [{"type": "DEPENDS_ON", "value": "NOASSERTION"}])
        self.assertEqual([(e["from"], e["to"], e["relationship_type"]) for e in report["relationships"]],
                         [(root["id"], dep["id"], "DEPENDS_ON"), (root["id"], test_dep["id"], "TEST_DEPENDENCY_OF")])
        self.assertEqual(report["other_relationships"][0]["relationship_type"], "CONTAINS")
        self.assertFalse(report["issues"])

    def test_spdx_document_subject_only_and_packages_with_colliding_identifiers(self):
        doc = spdx(packages=[package("app", "SPDXRef-A")], relationships=[{"spdxElementId": "SPDXRef-DOCUMENT",
                   "relationshipType": "DESCRIBES", "relatedSpdxElement": "SPDXRef-A"}])
        self.assertEqual(sbom_report(doc)["graph_evidence"], "unknown")
        doc["packages"].append(package("other", "SPDXRef-A"))
        report = sbom_report(doc)
        self.assertFalse(report["root_components"])
        self.assertIn("duplicate_component_reference", {i["reason"] for i in report["issues"]})

    def test_spdx_prerequisite_directions_and_unknown_are_preserved(self):
        app, lib = "SPDXRef-app", "SPDXRef-lib"
        report = sbom_report(spdx(packages=[package("app", app), package("lib", lib)], relationships=[
            {"spdxElementId": app, "relationshipType": "HAS_PREREQUISITE", "relatedSpdxElement": lib},
            {"spdxElementId": lib, "relationshipType": "PREREQUISITE_FOR", "relatedSpdxElement": app},
            {"spdxElementId": lib, "relationshipType": "HAS_PREREQUISITE", "relatedSpdxElement": "NOASSERTION"},
        ]))
        source, target = report["components"]
        self.assertEqual([(e["from"], e["to"], e["relationship_type"]) for e in report["relationships"]], [
            (source["id"], target["id"], "HAS_PREREQUISITE"), (source["id"], target["id"], "PREREQUISITE_FOR")])
        self.assertEqual(target["relationship_assertions"], [{"type": "HAS_PREREQUISITE", "value": "NOASSERTION"}])
        self.assertFalse(report["other_relationships"])

    def test_native_epoch_versions_work_without_a_purl(self):
        for version in ("1:2.3~rc2+dfsg-1", "1!2.3.post1"):
            for report in (sbom_report(cdx(components=[{"name": "lib", "version": version}])),
                           sbom_report(spdx(packages=[{**package("lib", "SPDXRef-lib"), "versionInfo": version}]))):
                self.assertEqual(report["components"][0]["version"], version)
                self.assertFalse(report["issues"])
        uri = "pkg:pypi/lib@1%212.3.post1"
        report = sbom_report(cdx(components=[{"name": "lib", "purl": uri}]))
        self.assertEqual(report["components"][0]["purl"], uri)

    def test_future_format_and_malformed_fields_are_reported(self):
        for doc in (cdx(specVersion="9.0"), spdx(spdxVersion="SPDX-3.0")):
            report = sbom_report(doc)
            self.assertFalse(report["components"])
            self.assertEqual(report["issues"][0]["reason"], "unsupported_format_version")
        for doc in (cdx(components=3, dependencies={}), spdx(packages="wrong", relationships=[2])):
            report = sbom_report(doc)
            self.assertTrue(report["issues"])
            self.assertEqual(report["relationships"], [])

    def test_raw_refs_private_paths_and_credentials_are_not_echoed(self):
        secret = "TAINTED-SECRET"
        private_url = f"https://user:{secret}@git.example/repo"
        report = sbom_report(cdx(
            # References can themselves be arbitrary URLs and still identify a valid local edge.
            components=[{"name": "safe", "version": "/Users/" + secret, "bom-ref": private_url},
                        {"name": "other", "bom-ref": "B", "purl": "pkg:cargo/crate@1?secret=" + secret,
                         "licenses": [{"license": {"url": private_url}}]}],
            dependencies=[{"ref": private_url, "dependsOn": ["B"]}],
        ))
        self.assertEqual(len(report["relationships"]), 1)
        self.assertNotIn(secret, json.dumps(report))
        self.assertNotIn(private_url, json.dumps(report))

    def test_qualified_maven_and_debian_identities_and_unsafe_subpath(self):
        maven = "pkg:maven/org.apache.commons/commons-lang3@3.14.0?type=jar"
        debian = "pkg:deb/debian/curl@1%3A7.88.1-10%2Bdeb12u7?arch=amd64&distro=bookworm"
        sensitive = debian + "&download_url=https%3A%2F%2Fuser%3ASECRET%40example.org#/Users/PRIVATE"
        for uri in (maven, debian, sensitive):
            with self.subTest(uri=uri):
                reports = [
                    sbom_report(cdx(components=[{"name": "sample", "type": "library", "purl": uri}])),
                    sbom_report(spdx(packages=[{**package("sample", "SPDXRef-pkg"), "externalRefs": [
                        {"referenceType": "purl", "referenceLocator": uri}]}])),
                ]
                for report in reports:
                    node, = report["components"]
                    proof, = node["purl_evidence"]
                    self.assertEqual(proof["purl_base"], uri.partition("?")[0])
                    self.assertEqual(proof["input_sha256"], hashlib.sha256(uri.encode()).hexdigest())
                    self.assertEqual(proof["qualifiers"], {"type": "jar"} if uri == maven
                                     else {"arch": "amd64", "distro": "bookworm"})
                    if uri == sensitive:
                        self.assertNotIn("purl", node)
                        self.assertNotIn("purls", node)
                        self.assertNotIn("SECRET", json.dumps(report))
                        self.assertNotIn("PRIVATE", json.dumps(report))
                        self.assertEqual({i["reason"] for i in report["issues"]},
                                         {"purl_qualifiers_omitted", "purl_subpath_omitted"})
                        self.assertTrue(all(node["id"] in i["field"] for i in report["issues"]))
                    else:
                        self.assertIn(uri, [node.get("purl"), *node.get("purls", [])])
                        self.assertFalse(report["issues"])

    def test_invalid_or_secret_in_base_retains_fingerprint_only(self):
        for value in ("not-a-purl", "pkg:generic/pkg@https%3A%2F%2FSECRET", "pkg:generic/%2E%2E/SECRET",
                      "pkg:generic//Users/SECRET", "pkg:pypi/bad%ZZSECRET"):
            with self.subTest(value=value):
                report = sbom_report(cdx(components=[{"name": "sample", "purl": value}]))
                node, = report["components"]
                self.assertNotIn("purl", node)
                self.assertEqual(node["purl_evidence"], [
                    {"input_sha256": hashlib.sha256(value.encode()).hexdigest()}])
                self.assertNotIn("SECRET", json.dumps(report))
                self.assertEqual(report["issues"][0], {
                    "reason": "unreadable_purl_base", "field": node["id"] + ".purl"})

    def test_ambiguous_qualifiers_are_not_published(self):
        uri = "pkg:maven/org.example/demo@1?type=jar&Type=war&arch=/Users/PRIVATE"
        report = sbom_report(cdx(components=[{"name": "demo", "purl": uri}]))
        node, = report["components"]
        self.assertNotIn("purl", node)
        self.assertNotIn("qualifiers", node["purl_evidence"][0])
        self.assertEqual(node["purl_evidence"][0]["purl_base"], uri.partition("?")[0])
        self.assertNotIn("PRIVATE", json.dumps(report))

    def test_deep_assemblies_are_walked_iteratively(self):
        outer = {"name": "base"}
        for _ in range(1100):
            outer = {"name": "inside", "components": [outer]}
        report = sbom_report(cdx(components=[outer]))
        self.assertEqual(len(report["components"]), 1101)
        self.assertFalse(report["relationships"])
