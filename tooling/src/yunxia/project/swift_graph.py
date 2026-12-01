"""Read SwiftPM's explicitly exported package-level show-dependencies JSON tree."""
import hashlib
import re

from .swift_dependencies import _name, _valid_state_value


def _display_label(value):
    return bool(value.strip()) and re.fullmatch(r"[\w. +()'-]{1,256}", value) is not None


def is_swift_graph(doc):
    # SwiftPM 6 has no discriminator or schema version. Match its complete root shape.
    return (isinstance(doc, dict) and isinstance(doc.get('dependencies'), list)
            and all(isinstance(doc.get(key), str) for key in ('identity', 'name', 'url', 'version', 'path')))


def swift_graph_report(doc):
    result = {'format': 'swift-dependency-graph', 'evidence_kind': 'resolved', 'components': [],
              'relationships': [], 'graph_evidence': 'unknown', 'issues': []}
    seen_issues = set()

    def issue(reason, field):
        if (reason, field) not in seen_issues:
            result['issues'].append({'reason': reason, 'field': field})
            seen_issues.add((reason, field))

    if not is_swift_graph(doc):
        issue('invalid_swift_graph_root', 'root')
        return result

    result['graph_evidence'] = 'reported'
    nodes = {}
    identities = {}
    edges = set()
    children_by_id = {}

    def node(record, field):
        if not is_swift_graph(record):
            issue('invalid_swift_graph_node', field)
            return None
        identity, location, version = record['identity'], record['url'], record['version']
        # Source-control and local identities can be directory basenames, including spaces.
        if (not 0 < len(identity) <= 256 or not identity.strip() or not identity.isprintable()
                or identity in ('.', '..') or '/' in identity or '\\' in identity or not location.strip()):
            issue('invalid_swift_graph_identity_or_location', field)
            return None
        if version != 'unspecified' and not _valid_state_value('version', version):
            issue('unreadable_swift_graph_version', field)
            return None
        identity = identity.lower()
        source = hashlib.sha256(location.encode('utf-8', 'surrogatepass')).hexdigest()
        key = (identity, source, version)
        public_identity = identity if _display_label(identity) else None
        name = record['name']
        if not _display_label(name):
            issue('unreadable_swift_graph_name', field)
            name = public_identity
        traits = None
        if 'traits' in record:
            raw = record['traits']
            if isinstance(raw, list) and all(_name(item) for item in raw):
                traits = sorted(set(raw))
            else:
                issue('invalid_swift_graph_traits', field)
        if key in nodes:
            current = nodes[key]
            if name != current['name'] or traits != current.get('traits'):
                issue('inconsistent_swift_graph_package', current['id'])
            return current['id']
        ref = 'package-' + str(len(nodes) + 1)
        current = {'id': ref, 'name': name, 'source_sha256': source}
        if public_identity is None:
            current['identity_sha256'] = hashlib.sha256(identity.encode('utf-8')).hexdigest()
            issue('redacted_swift_graph_identity', ref)
        else:
            current['identity'] = public_identity
        if version != 'unspecified':
            current['version'] = version
        if traits is not None:
            current['traits'] = traits
        if identity in identities:
            issue('conflicting_swift_graph_identity', ref)
        identities[identity] = ref
        nodes[key] = current
        result['components'].append(current)
        return ref

    root = node(doc, 'root')
    if root is None:
        result['graph_evidence'] = 'unknown'
        return result
    result['root'] = root
    result['components'][0]['role'] = 'project'

    # Shared packages reappear in each branch. Walk each occurrence so disagreements
    # in the exported tree stay visible, while emitting each package and edge once.
    ancestors = set()
    pending = [(root, doc)]
    while pending:
        parent, record = pending.pop()
        if record is None:
            ancestors.remove(parent)
            continue
        ancestors.add(parent)
        pending.append((parent, None))
        children = set()
        for index, child in enumerate(record['dependencies']):
            ref = node(child, f'{parent}.dependencies[{index}]')
            if ref is None:
                continue
            if ref in ancestors:
                issue('cyclic_swift_graph_dependency', parent)
                continue
            children.add(ref)
            if (parent, ref) not in edges:
                result['relationships'].append({'from': parent, 'to': ref, 'kind': 'dependency'})
                edges.add((parent, ref))
            pending.append((ref, child))
        if parent in children_by_id and children != children_by_id[parent]:
            issue('inconsistent_swift_graph_dependencies', parent)
        children_by_id[parent] = children
    return result
