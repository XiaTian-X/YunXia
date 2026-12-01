"""Offline component and relationship evidence from CycloneDX and SPDX JSON."""

import hashlib
import re
from urllib.parse import unquote


def _label(value):
    """Admit short metadata, without copying URLs, file paths or credentials."""
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        return None
    if not re.fullmatch(r"[\w .@/+()*,~-]+", value):
        return None
    if re.search(r"(?:^|\s)(?:/|~/|\.{1,2}/)|/(?:\.{1,2})(?:/|$)|//", value):
        return None
    return value


def _license(value):
    # SPDX external document references may contain a colon in an expression.
    if isinstance(value, str):
        local = re.sub(r"DocumentRef-[A-Za-z0-9.-]+:(?=LicenseRef-)", "", value)
        if _label(local) and len(value) <= 512:
            return value
    return None


def _version(value):
    # Numeric epochs use ':' in Debian/RPM and '!' in Python packaging.
    if isinstance(value, str) and len(value) <= 512 and re.fullmatch(r"[0-9]+[:!][A-Za-z0-9][A-Za-z0-9.+~:_-]*", value):
        return value
    return _label(value)


def _purl_segment(raw, *, version=False):
    if not raw or not re.fullmatch(r"[\w.+~$@%:!-]+", raw) or re.search(r"%(?![0-9A-Fa-f]{2})", raw):
        return False
    try:
        segment = unquote(raw, errors="strict")
    except UnicodeError:
        return False
    pattern = r"(?:[0-9]+[:!]|sha[0-9]+:)?[\w.+~$-]+" if version else r"@?[\w.+~$-]+"
    return segment not in (".", "..") and re.fullmatch(pattern, segment) is not None


def _safe_purl_base(base):
    if len(base) > 2048:
        return False
    match = re.fullmatch(r"(?i:pkg):([A-Za-z][A-Za-z0-9.-]*)/(.+)", base)
    if not match:
        return False
    *namespace, name_and_version = match.group(2).split("/")
    name, at, version = name_and_version.partition("@")
    return (all(_purl_segment(part) for part in (*namespace, name))
            and (not at or _purl_segment(version, version=True)))


def _record_purl(inv, node, value, field):
    """Retain identity evidence independently from untrusted transport URLs and local subpaths."""
    if not isinstance(value, str):
        inv.issue("invalid_purl", field)
        return None
    evidence = {"input_sha256": hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()}
    node.setdefault("purl_evidence", []).append(evidence)
    before_fragment, fragment, _ = value.partition("#")
    base, question, query = before_fragment.partition("?")
    if not _safe_purl_base(base):
        inv.issue("unreadable_purl_base", field)
        return None
    evidence["purl_base"] = base
    safe = {}
    omitted = False
    if question:
        omitted = len(query) > 4096
        seen = set()
        for pair in ([] if omitted else query.split("&")):
            key, equals, raw = pair.partition("=")
            key = key.lower()
            if (not equals or key not in ("type", "arch", "distro") or key in seen
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}", raw)):
                safe.pop(key, None)
                omitted = True
            else:
                safe[key] = raw
            seen.add(key)
        if safe:
            evidence["qualifiers"] = safe
        if omitted:
            inv.issue("purl_qualifiers_omitted", field)
    if fragment:
        inv.issue("purl_subpath_omitted", field)
    if not (omitted or fragment):
        return value
    return None


def _reference(value):
    return isinstance(value, str) and 0 < len(value) <= 4096


class _Inventory:
    def __init__(self, kind, version):
        self.data = {
            "format": kind, "spec_version": _label(version), "components": [],
            "relationships": [], "other_relationships": [], "issues": [], "root_components": [], "generators": [],
            "graph_evidence": "unknown", "completeness": "unknown", "platform_scope": "unspecified",
        }
        self.refs = {}
        self.seen_issues = set()
        self.seen_edges = set()

    def issue(self, reason, field):
        key = (reason, field)
        if key not in self.seen_issues:
            self.seen_issues.add(key)
            self.data["issues"].append({"reason": reason, "field": field})

    def array(self, obj, key):
        value = obj.get(key, [])
        if isinstance(value, list):
            return value
        self.issue("invalid_sbom_field", key)
        return []

    def objects(self, obj, key):
        for item in self.array(obj, key):
            if isinstance(item, dict):
                yield item
            else:
                self.issue("invalid_sbom_field", key)

    def graph_entries(self, obj, key):
        if obj.get(key) == []:
            self.data["graph_evidence"] = "empty_list"
        return self.objects(obj, key)

    def add(self, obj, ref_key, version_key):
        node_id = f"component-{len(self.data['components']) + 1}"
        node = {"id": node_id, "name": _label(obj.get("name"))}
        if node["name"] is None:
            self.issue("missing_or_unreadable_name", node_id)
        if version_key in obj:
            node["version"] = _version(obj[version_key])
            if node["version"] is None:
                self.issue("unreadable_version", node_id + "." + version_key)
        ref = obj.get(ref_key)
        if _reference(ref):
            if ref in self.refs:
                self.refs[ref] = None
                self.issue("duplicate_component_reference", node_id)
            else:
                self.refs[ref] = node
        elif ref_key in obj or ref_key == "SPDXID":
            self.issue("missing_or_invalid_component_reference", node_id)
        self.data["components"].append(node)
        return node

    def resolve(self, ref, field):
        node = self.refs.get(ref) if _reference(ref) else None
        if node is None:
            self.issue("unresolved_component_reference", field)
        return node

    def edge(self, source, target, kind, *, dependency=True):
        key = (source["id"], target["id"], kind)
        if key not in self.seen_edges:
            self.seen_edges.add(key)
            self.data["relationships" if dependency else "other_relationships"].append({
                "from": source["id"], "to": target["id"],
                "kind": "depends_on" if dependency else kind, "relationship_type": kind,
            })


def _cdx_licenses(inv, obj):
    licenses = []
    for choice in inv.objects(obj, "licenses"):
        record = {}
        if "expression" in choice:
            record["expression"] = _license(choice["expression"])
        else:
            license_data = choice.get("license")
            if isinstance(license_data, dict):
                for key in ("id", "name"):
                    if key in license_data:
                        record[key] = _label(license_data[key])
        data = choice if "expression" in choice else choice.get("license")
        if isinstance(data, dict) and data.get("acknowledgement") in ("declared", "concluded"):
            record["acknowledgement"] = data["acknowledgement"]
        if not record or not any(record.get(k) for k in ("expression", "id", "name")):
            inv.issue("unreadable_license", "licenses")
        else:
            licenses.append(record)
    return licenses


def _cdx_generators(inv, metadata):
    tools = metadata.get("tools", [])
    if isinstance(tools, dict):
        entries = [*inv.objects(tools, "components"), *inv.objects(tools, "services")]
    else:
        entries = inv.objects(metadata, "tools")
    for tool in entries:
        name = _label(tool.get("name"))
        if name:
            entry = {"name": name}
            if _label(tool.get("version")):
                entry["version"] = tool["version"]
            inv.data["generators"].append(entry)


def _cyclonedx(inv, doc):
    metadata = doc.get("metadata", {})
    if not isinstance(metadata, dict):
        inv.issue("invalid_sbom_field", "metadata")
        metadata = {}
    _cdx_generators(inv, metadata)
    inv.data["lifecycle_phases"] = [entry["phase"] for entry in inv.objects(metadata, "lifecycles")
                                    if _label(entry.get("phase"))]
    # Nested components describe containment. Only dependsOn creates dependency edges.
    stack = []
    for key in ("services", "components"):
        stack.extend((obj, key, None) for obj in reversed(list(inv.objects(doc, key))))
    if "component" in metadata:
        if isinstance(metadata["component"], dict):
            stack.append((metadata["component"], "subject", None))
        else:
            inv.issue("invalid_sbom_field", "metadata.component")
    while stack:
        obj, role, parent = stack.pop()
        node = inv.add(obj, "bom-ref", "version")
        node["type"] = "service" if role == "services" else _label(obj.get("type"))
        if role == "subject":
            inv.data["root_components"].append(node["id"])
        if parent:
            node["parent"] = parent
        for key in ("group", "scope"):
            if _label(obj.get(key)):
                node[key] = obj[key]
        if "purl" in obj:
            full = _record_purl(inv, node, obj["purl"], node["id"] + ".purl")
            if full:
                node["purl"] = full
        node["licenses"] = _cdx_licenses(inv, obj)
        node["dependency_evidence"] = "unknown"
        for key in ("services", "components"):
            stack.extend((item, key, node["id"]) for item in reversed(list(inv.objects(obj, key))))

    seen_entries = set()
    for entry in inv.graph_entries(doc, "dependencies"):
        targets = inv.array(entry, "dependsOn")
        # A ref by itself explicitly describes a leaf. A provides-only record
        # describes an implementation relationship and makes no such assertion.
        declares_dependencies = set(entry) == {"ref"} or isinstance(entry.get("dependsOn"), list)
        if declares_dependencies:
            inv.data["graph_evidence"] = "reported"
        source = inv.resolve(entry.get("ref"), "dependencies.ref")
        if source is None:
            continue
        if source["id"] in seen_entries:
            inv.issue("duplicate_dependency_entry", source["id"])
            source["dependency_evidence"] = "ambiguous"
        elif declares_dependencies:
            source["dependency_evidence"] = "reported" if targets else "reported_empty"
        seen_entries.add(source["id"])
        for ref in targets:
            target = inv.resolve(ref, "dependsOn")
            if target is not None:
                inv.edge(source, target, "dependsOn")
        if "provides" in entry and inv.data["spec_version"] == "1.5":
            inv.issue("unsupported_sbom_field", "provides")
            continue
        for ref in inv.array(entry, "provides"):
            target = inv.resolve(ref, "provides")
            if target is not None:
                inv.edge(source, target, "provides", dependency=False)

    compositions = []
    for item in inv.objects(doc, "compositions"):
        aggregate = _label(item.get("aggregate"))
        if not aggregate:
            inv.issue("invalid_sbom_field", "compositions.aggregate")
            continue
        coverage = {"aggregate": aggregate}
        for key in ("assemblies", "dependencies"):
            if key in item:
                coverage[key] = []
                for ref in inv.array(item, key):
                    node = inv.resolve(ref, "compositions." + key)
                    if node:
                        coverage[key].append(node["id"])
        compositions.append(coverage)
    if compositions:
        # Each assertion only applies to the subjects named by the producer.
        inv.data["compositions"] = compositions


_SPDX_INVERSE = {
    "DEPENDENCY_OF", "BUILD_DEPENDENCY_OF", "DEV_DEPENDENCY_OF", "OPTIONAL_DEPENDENCY_OF",
    "PROVIDED_DEPENDENCY_OF", "TEST_DEPENDENCY_OF", "RUNTIME_DEPENDENCY_OF", "PREREQUISITE_FOR",
}
_SPDX_FORWARD = {"DEPENDS_ON", "HAS_PREREQUISITE"}


def _spdx(inv, doc):
    if _label(doc.get("name")):
        inv.data["document_name"] = doc["name"]
    creators = doc.get("creationInfo", {})
    if isinstance(creators, dict):
        for creator in inv.array(creators, "creators"):
            if isinstance(creator, str) and creator.startswith("Tool:"):
                name = _label(creator[5:].strip())
                if name:
                    inv.data["generators"].append({"name": name})
    else:
        inv.issue("invalid_sbom_field", "creationInfo")
    for pkg in inv.objects(doc, "packages"):
        node = inv.add(pkg, "SPDXID", "versionInfo")
        for key, target in (("licenseDeclared", "license_declared"), ("licenseConcluded", "license_concluded")):
            if key in pkg:
                if _license(pkg[key]):
                    node[target] = pkg[key]
                else:
                    inv.issue("unreadable_license", key)
        if _label(pkg.get("primaryPackagePurpose")):
            node["purpose"] = pkg["primaryPackagePurpose"]
        purls = []
        for index, ref in enumerate(inv.array(pkg, "externalRefs")):
            if not isinstance(ref, dict):
                inv.issue("invalid_sbom_field", "externalRefs")
            elif ref.get("referenceType") == "purl":
                field = f"{node['id']}.externalRefs[{index}].referenceLocator"
                full = _record_purl(inv, node, ref.get("referenceLocator"), field)
                if full:
                    purls.append(full)
        if purls:
            node["purls"] = purls

    roots = list(inv.array(doc, "documentDescribes"))
    doc_id = doc.get("SPDXID", "SPDXRef-DOCUMENT")
    for rel in inv.graph_entries(doc, "relationships"):
        kind = rel.get("relationshipType")
        left, right = rel.get("spdxElementId"), rel.get("relatedSpdxElement")
        if not isinstance(kind, str):
            inv.issue("invalid_sbom_field", "relationshipType")
        elif kind == "DESCRIBES" and left == doc_id:
            roots.append(right)
        elif kind == "DESCRIBED_BY" and right == doc_id:
            roots.append(left)
        elif kind in _SPDX_FORWARD or kind in _SPDX_INVERSE:
            inv.data["graph_evidence"] = "reported"
            node = inv.resolve(left, "spdxElementId")
            if node is None:
                continue
            if right in ("NONE", "NOASSERTION"):
                node.setdefault("relationship_assertions", []).append({"type": kind, "value": right})
                continue
            other = inv.resolve(right, "relatedSpdxElement")
            if other is not None:
                if kind in _SPDX_FORWARD:
                    inv.edge(node, other, kind)
                else:
                    inv.edge(other, node, kind)
        elif re.fullmatch(r"[A-Z][A-Z_]{0,64}", kind) and _reference(left) and _reference(right):
            # Static/dynamic linking, containment etc. are distinct claims by the producer.
            # SPDX also permits relations to files, documents and snippets outside this inventory.
            source, target = inv.refs.get(left), inv.refs.get(right)
            if source is not None and target is not None:
                inv.edge(source, target, kind, dependency=False)
    ids = set()
    for ref in roots:
        node = inv.resolve(ref, "documentDescribes")
        if node and node["id"] not in ids:
            ids.add(node["id"])
            inv.data["root_components"].append(node["id"])


def sbom_report(doc):
    """Extract reported evidence. Only explicit component dependencies become edges."""
    if isinstance(doc, dict) and doc.get("bomFormat") == "CycloneDX":
        version = doc.get("specVersion")
        inv = _Inventory("cyclonedx", version)
        if version in ("1.5", "1.6"):
            _cyclonedx(inv, doc)
        else:
            inv.issue("unsupported_format_version", "specVersion")
    elif isinstance(doc, dict) and "spdxVersion" in doc:
        version = doc["spdxVersion"]
        inv = _Inventory("spdx", version)
        if version == "SPDX-2.3":
            _spdx(inv, doc)
        else:
            inv.issue("unsupported_format_version", "spdxVersion")
    else:
        inv = _Inventory("unknown", None)
        inv.issue("unrecognized_report", "format")
    return inv.data
