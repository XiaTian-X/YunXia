"""Read package identities and reported dependency edges from pnpm and Yarn lockfiles."""
import hashlib
import json
import posixpath
import re

from .lock_yaml import load_mapping, LockYAMLError


NAME = r'(?:@[A-Za-z0-9_.~-]+/)?[A-Za-z0-9_.~-]+'
VERSION = r'[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?(?:\+[A-Za-z0-9.-]+)?'
ARCH_TERM = r'!?(?:os|cpu|libc)=[A-Za-z0-9_.-]+'
ARCH_GROUP = rf'(?:{ARCH_TERM}|\({ARCH_TERM}(?: \| {ARCH_TERM})+\))'
YARN_CONDITIONS = rf'{ARCH_GROUP}(?: & {ARCH_GROUP})*'
PNPM_GROUPS = ('dependencies', 'optionalDependencies', 'devDependencies', 'configDependencies',
               'packageManagerDependencies')


def matches(value, pattern):
    return isinstance(value, str) and 0 < len(value) <= 512 and re.fullmatch(pattern, value) is not None


def package_name(value):
    return value if matches(value, NAME) and value not in ('.', '..') else None


def descriptor(value):
    """Split at the delimiter after a (possibly scoped) package name."""
    if not isinstance(value, str):
        return None, ''
    split = value.find('@', 1 if value.startswith('@') else 0)
    if split < 0:
        return None, ''
    return package_name(value[:split]), value[split + 1:]


def checksum(value):
    return hashlib.sha256(value.encode('utf-8', 'surrogatepass')).hexdigest()


def requirement(value):
    return value if matches(value, r'[A-Za-z0-9.*^~<>=|+, -]+') else None


def source_kind(value):
    prefix = value.partition(':')[0] if ':' in value else ''
    if prefix in ('npm', 'workspace', 'file', 'link', 'portal', 'patch', 'virtual'):
        return prefix
    if matches(value, VERSION):
        return 'npm'
    return 'other'


class Inventory:
    def __init__(self, fmt):
        self.output = {'format': fmt, 'evidence_kind': 'locked', 'components': [],
                       'relationships': [], 'issues': [], 'graph_evidence': 'not_provided'}
        self.issue_keys = set()

    def issue(self, reason, node=None, **context):
        key = (reason, node, tuple(context.items()))
        if key not in self.issue_keys:
            self.issue_keys.add(key)
            row = {'reason': reason}
            if node is not None:
                row['component'] = node
            row.update(context)
            self.output['issues'].append(row)

    def mapping(self, parent, key, node=None):
        value = parent.get(key, {})
        if isinstance(value, dict):
            return value
        self.issue('invalid_node_lock_mapping', node)
        return {}

    def component(self, name, version, locator, source):
        index = len(self.output['components']) + 1
        node = {'id': f'node-{index}', 'name': name, 'source_kind': source,
                'locator_sha256': checksum(locator)}
        if matches(version, VERSION):
            node['version'] = version
        elif version is not None:
            self.issue('unreadable_node_lock_version', node['id'])
        if name is None:
            self.issue('unreadable_node_lock_identity', node['id'])
        self.output['components'].append(node)
        return node

    def peers(self, record, node):
        cid = node['id']
        declarations = []
        meta = self.mapping(record, 'peerDependenciesMeta', cid)
        for name, spec in self.mapping(record, 'peerDependencies', cid).items():
            if not package_name(name) or not isinstance(spec, str):
                self.issue('invalid_peer_requirement', cid)
                continue
            item = {'name': name}
            if requirement(spec) is not None:
                item['requirement'] = spec
            else:
                item['specifier_sha256'] = checksum(spec)
            options = meta.get(name, {})
            if isinstance(options, dict) and options.get('optional') == 'true':
                item['optional'] = True
            declarations.append(item)
        if declarations:
            node['peer_requirements'] = declarations

    def edge(self, source, target, alias, group, spec=None, reference=None):
        if not package_name(alias):
            self.issue('invalid_node_dependency_name', source, group=group, name_sha256=checksum(alias))
            return
        if target is None:
            context = {'alias': alias, 'group': group}
            if isinstance(reference, str):
                context['reference_sha256'] = checksum(reference)
            self.issue('unresolved_node_lock_reference', source, **context)
            return
        edge = {'from': source, 'to': target, 'alias': alias, 'group': group}
        if isinstance(spec, str):
            safe = requirement(spec.removeprefix('npm:'))
            if safe is not None:
                edge['requirement'] = safe
            else:
                edge['specifier_sha256'] = checksum(spec)
        self.output['relationships'].append(edge)


def _importer_name(path):
    if path == '.' or (matches(path, r'[\w.-]+(?:/[\w.-]+)*')
                       and all(part not in ('.', '..') for part in path.split('/'))):
        return path
    return None


def pnpm_report(content):
    inv = Inventory('pnpm-lock')
    try:
        doc = load_mapping(content)
    except LockYAMLError:
        inv.issue('unsupported_or_invalid_lock_syntax')
        return inv.output
    if doc.get('lockfileVersion') != '9.0':
        inv.issue('unsupported_pnpm_lock_version')
        return inv.output
    inv.output['format_version'] = '9.0'
    packages = inv.mapping(doc, 'packages')
    snapshots = inv.mapping(doc, 'snapshots')
    importers = inv.mapping(doc, 'importers')
    if 'importers' not in doc:
        inv.issue('missing_pnpm_importers')
    workspace = {}
    indexed = {}
    used = set()
    for path in importers:
        node = inv.component(_importer_name(path), None, path, 'workspace')
        node['role'] = 'project'
        workspace[path] = node['id']

    def add_package(locator, base, metadata):
        name, ref = descriptor(base)
        if not isinstance(metadata, dict):
            inv.issue('invalid_pnpm_package_metadata')
            metadata = {}
        node = inv.component(name or package_name(metadata.get('name')), metadata.get('version') or
                             (ref if matches(ref, VERSION) else None), locator, source_kind(ref))
        for field in ('os', 'cpu', 'libc'):
            if field not in metadata:
                continue
            values = metadata[field]
            if isinstance(values, list) and all(matches(s, r'!?[A-Za-z0-9_.-]+') for s in values):
                node[field] = values
            else:
                inv.issue('invalid_pnpm_platform_constraint', node['id'], field=field)
        if locator != base:
            node['peer_context_sha256'] = checksum(locator[len(base):])
        bundled = metadata.get('bundledDependencies', [])
        if isinstance(bundled, list):
            names = [name for name in bundled if package_name(name)]
            if len(names) != len(bundled):
                inv.issue('invalid_pnpm_bundled_dependencies', node['id'])
            if names:
                node['bundled_dependencies'] = names
        elif bundled == 'true':
            node['bundled_dependencies'] = True
        elif bundled != 'false':
            inv.issue('invalid_pnpm_bundled_dependencies', node['id'])
        if 'bundled_dependencies' in node:
            inv.issue('pnpm_bundled_contents_require_inspection', node['id'])
        inv.peers(metadata, node)
        return node

    for locator in snapshots:
        base = locator if locator in packages else locator.split('(', 1)[0]
        node = add_package(locator, base, packages.get(base))
        snapshot = snapshots[locator]
        if isinstance(snapshot, dict) and 'optional' in snapshot:
            if snapshot['optional'] in ('true', 'false'):
                node['optional'] = snapshot['optional'] == 'true'
            else:
                inv.issue('invalid_pnpm_optional_flag', node['id'])
        used.add(base)
        indexed[locator] = node['id']
    for locator, metadata in packages.items():
        if locator not in used:
            node = add_package(locator, locator, metadata)
            node['role'] = 'package_metadata'
            inv.issue('pnpm_snapshot_not_recorded', node['id'])

    def dependencies(record, cid, importer=None):
        if not isinstance(record, dict):
            inv.issue('invalid_pnpm_dependency_record', cid)
            return
        groups = PNPM_GROUPS if importer is not None else ('dependencies', 'optionalDependencies')
        for group in groups:
            for alias, value in inv.mapping(record, group, cid).items():
                spec = None
                if isinstance(value, dict) and importer is not None:
                    spec, value = value.get('specifier'), value.get('version')
                target = None
                if isinstance(value, str) and package_name(alias):
                    if value.startswith('link:') and importer is not None:
                        path = value[5:]
                        # pnpm records a workspace's dependency on itself as an empty link:.
                        if not path.startswith('/') and '\\' not in path:
                            target = workspace.get(posixpath.normpath(posixpath.join(importer, path)))
                    else:
                        candidates = {indexed[k] for k in (f'{alias}@{value}', value.removeprefix('npm:'))
                                      if k in indexed}
                        if len(candidates) == 1:
                            target, = candidates
                        elif candidates:
                            inv.issue('ambiguous_pnpm_lock_reference', cid, alias=alias, group=group)
                inv.edge(cid, target, alias, group, spec, value)

    for locator, record in snapshots.items():
        dependencies(record, indexed[locator])
    for path, record in importers.items():
        dependencies(record, workspace[path], importer=path)
    if importers or snapshots:
        inv.output['graph_evidence'] = 'reported'
    return inv.output


_CLASSIC_STRING = re.compile(r'[^\s,"]+')
_JSON_STRING = json.JSONDecoder()


def _classic_atom(text, start=0):
    """Read one unquoted or JSON-quoted string from the Classic stringifier."""
    if text.startswith('"', start):
        return _JSON_STRING.raw_decode(text, start)
    match = _CLASSIC_STRING.match(text, start)
    if not match:
        raise ValueError('expected lockfile string')
    return match.group(), match.end()


def _classic_entries(content):
    entries = []
    record = section = None
    for line in content.splitlines():
        if not line.strip() or line.lstrip(' ').startswith('#'):
            continue
        indent = len(line) - len(line.lstrip(' '))
        line = line[indent:].rstrip()
        if indent == 0 and line.endswith(':'):
            header, keys, start = line[:-1], [], 0
            while start < len(header):
                key, end = _classic_atom(header, start)
                keys.append(key)
                if end == len(header):
                    break
                if not header.startswith(', ', end):
                    raise ValueError('invalid descriptor list')
                start = end + 2
                while start < len(header) and header[start] == ' ':
                    start += 1
                if start == len(header):
                    raise ValueError('missing descriptor')
            if not keys:
                raise ValueError('empty descriptor list')
            record = {}
            section = None
            entries.append((keys, record))
        elif indent in (2, 4) and record is not None:
            if indent == 2:
                section = None
            dest = record if indent == 2 else section
            if dest is None:
                raise ValueError('unexpected indentation')
            field = line[:-1] if line.endswith(':') else line
            key, end = _classic_atom(field)
            if key in dest:
                raise ValueError('duplicate field')
            if line.endswith(':') and end == len(field) and indent == 2:
                section = {}
                dest[key] = section
            else:
                if not field.startswith(' ', end):
                    raise ValueError('missing value')
                while end < len(field) and field[end] == ' ':
                    end += 1
                value, end = _classic_atom(field, end)
                if end != len(field):
                    raise ValueError('extra characters')
                dest[key] = value
        else:
            raise ValueError('unsupported syntax')
    return entries


def _classic_identity(selectors, record):
    names = set()
    for selector in selectors:
        name, ref = descriptor(selector)
        if ref.startswith('npm:'):
            alias_target = ref[4:]
            name = descriptor(alias_target)[0] or package_name(alias_target)
        names.add(name)
    if 'name' in record:
        return package_name(record['name'])
    return names.pop() if len(names) == 1 else None


def yarn_report(content):
    content = content.removeprefix('\ufeff')
    classic_version = None
    for line in content.splitlines():
        if not line.strip():
            continue
        if not line.startswith('#'):
            break
        version_line = re.fullmatch(r'# yarn lockfile v(\d+)', line.strip())
        if version_line:
            classic_version = version_line[1]
    classic = classic_version is not None
    inv = Inventory('yarn-classic' if classic else 'yarn-berry')
    if classic:
        if classic_version != '1':
            inv.issue('unsupported_yarn_lock_version')
            return inv.output
        try:
            entries = _classic_entries(content)
        except (ValueError, RecursionError):
            inv.issue('unsupported_or_invalid_lock_syntax')
            return inv.output
        inv.output['format_version'] = '1'
    else:
        try:
            doc = load_mapping(content)
        except LockYAMLError:
            inv.issue('unsupported_or_invalid_lock_syntax')
            return inv.output
        metadata = doc.get('__metadata')
        if not isinstance(metadata, dict) or metadata.get('version') != '8':
            inv.issue('unsupported_yarn_lock_version')
            return inv.output
        inv.output['format_version'] = '8'
        entries = [(key.split(', '), value) for key, value in doc.items() if key != '__metadata']

    indexes = {}
    records = []
    for selectors, record in entries:
        if not isinstance(record, dict):
            inv.issue('invalid_yarn_lock_entry')
            continue
        resolution = record.get('resolution') if not classic else selectors[0]
        if not isinstance(resolution, str):
            inv.issue('missing_yarn_resolution')
            continue
        name, ref = descriptor(resolution)
        if classic:
            name = _classic_identity(selectors, record)
        source = 'npm' if classic and requirement(ref) is not None else source_kind(ref)
        node = inv.component(name, record.get('version'), resolution, source)
        if classic and isinstance(record.get('resolved'), str):
            node['resolution_sha256'] = checksum(record['resolved'])
            # Include the concrete resolution even if the selected range is unchanged.
            node['locator_sha256'] = checksum(json.dumps([resolution, record['resolved'], node.get('version')]))
        if node.get('version') is None:
            inv.issue('missing_yarn_lock_version', node['id'])
        if source == 'workspace':
            node['role'] = 'project'
        if not classic and 'conditions' in record:
            if matches(record['conditions'], YARN_CONDITIONS):
                node['conditions'] = record['conditions']
            else:
                inv.issue('invalid_yarn_platform_conditions', node['id'])
        inv.peers(record, node)
        cid = node['id']
        records.append((cid, record))
        node['descriptors'] = []
        for selector in selectors:
            alias, req = descriptor(selector)
            if not alias or not req:
                inv.issue('invalid_yarn_descriptor', cid)
                continue
            selector_info = {'name': alias}
            safe = requirement(req.removeprefix('npm:'))
            if safe is not None:
                selector_info['requirement'] = safe
            else:
                selector_info['specifier_sha256'] = checksum(req)
            node['descriptors'].append(selector_info)
            if selector in indexes:
                inv.issue('duplicate_yarn_descriptor', cid, alias=alias, reference_sha256=checksum(req))
                indexes[selector] = None
            else:
                indexes[selector] = cid if name is not None else None

    for cid, record in records:
        optional = inv.mapping(record, 'dependenciesMeta', cid)
        for group in ('dependencies', 'optionalDependencies'):
            for alias, spec in inv.mapping(record, group, cid).items():
                key = f'{alias}@{spec}' if isinstance(spec, str) else None
                target = indexes.get(key)
                if not classic and key not in indexes and requirement(spec) is not None:
                    target = indexes.get(f'{alias}@npm:{spec}')
                flags = optional.get(alias, {})
                actual_group = ('optionalDependencies' if isinstance(flags, dict)
                                and flags.get('optional') == 'true' else group)
                inv.edge(cid, target, alias, actual_group, spec, spec)
    inv.output['graph_evidence'] = 'reported' if entries else 'not_provided'
    return inv.output
