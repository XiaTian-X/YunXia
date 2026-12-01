"""Offline evidence from npm's install locations (modern packages or the v1 nested layout)."""
import fnmatch
import posixpath
import re

from .node_locks import Inventory, VERSION, checksum, descriptor, matches, package_name, requirement


def _location(value):
    if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value):
        return False
    if value.startswith(('/', '~')) or '\\' in value or ':' in value:
        return False
    return value == '' or (value != '.' and posixpath.normpath(value) == value)


def _name_from_location(path):
    parts = path.split('/')
    if len(parts) >= 2 and parts[-2].startswith('@'):
        return package_name('/'.join(parts[-2:]))
    return package_name(parts[-1])


def _workspace_patterns(value, inv):
    if isinstance(value, dict):
        value = value.get('packages')
    if not isinstance(value, list):
        inv.issue('invalid_npm_workspaces')
        return None
    patterns = []
    for item in value:
        if not isinstance(item, str):
            inv.issue('unsupported_npm_workspace_pattern')
            return None
        item = item.removeprefix('./').rstrip('/')
        # Do not apply partial inclusion rules when another pattern could exclude a package.
        if not _location(item) or not item or item.startswith('..') or any(c in item for c in '![]{}()'):
            inv.issue('unsupported_npm_workspace_pattern')
            return None
        patterns.append(item.split('/'))
    return patterns


def _workspace_match(parts, pattern):
    # Match common npm workspace globs one segment at a time; ** spans whole directories.
    positions = {0}
    for part in pattern:
        if part == '**':
            positions = set(range(min(positions), len(parts) + 1))
        else:
            positions = {i + 1 for i in positions if i < len(parts) and fnmatch.fnmatchcase(parts[i], part)}
        if not positions:
            return False
    return len(parts) in positions


def _legacy_packages(doc, inv):
    packages = {'': {k: doc[k] for k in ('name', 'version') if k in doc}}
    pending = [('', inv.mapping(doc, 'dependencies'))]
    while pending:
        parent, entries = pending.pop()
        for alias, record in entries.items():
            if not package_name(alias) or not isinstance(record, dict):
                inv.issue('invalid_npm_legacy_package')
                continue
            path = posixpath.join(parent, 'node_modules', alias)
            if not _location(path):
                inv.issue('invalid_npm_install_location')
                continue
            packages[path] = record
            if 'dependencies' in record:
                pending.append((path, inv.mapping(record, 'dependencies')))
    return packages


def _source_kind(resolved):
    if not isinstance(resolved, str):
        return 'unspecified'
    if resolved.startswith('file:'):
        return 'file'
    if resolved.startswith(('git+', 'git:', 'git@')):
        return 'git'
    if resolved.startswith(('https:', 'http:')):
        return 'remote'
    return 'other'


class _NpmGraph:
    def __init__(self, inv, packages, legacy):
        self.inv = inv
        self.packages = packages
        self.legacy = legacy
        self.nodes = {}
        self.links = {}
        self.invalid = set()

    def inventory(self):
        for path, record in self.packages.items():
            if not _location(path) or not isinstance(record, dict):
                self.inv.issue('invalid_npm_package_location_or_record')
                continue
            if 'link' in record and type(record['link']) is not bool:
                self.inv.issue('invalid_npm_link', location_sha256=checksum(path))
                continue
            if record.get('link'):
                # npm writes link targets relative to the lock root, including external ../ paths.
                target = record.get('resolved')
                self.links[path] = target if _location(target) else None
                continue
            name = package_name(record.get('name')) if 'name' in record else _name_from_location(path)
            version = record.get('version')
            resolved = record.get('resolved')
            if self.legacy and isinstance(version, str):
                if version.startswith('npm:'):
                    name, version = descriptor(version[4:])
                elif not matches(version, VERSION):
                    # In a v1 record version may be the source URL, local tarball or directory.
                    resolved = resolved or version
                    version = None
            source = _source_kind(resolved)
            node = self.inv.component(name if path else name or '.', version, path, source)
            self.nodes[path] = node
            if (node['name'] is None or (version is not None and 'version' not in node)
                    or (path and not record)):
                self.invalid.add(path)
                self.inv.issue('incomplete_npm_package_record', node['id'])
            if path == '':
                node['role'] = 'project'
            elif 'version' not in node and 'node_modules' in path.split('/'):
                self.inv.issue('npm_package_version_not_recorded', node['id'])
            if isinstance(resolved, str):
                node['source_sha256'] = checksum(resolved)
            license_value = record.get('license')
            if isinstance(license_value, str) and matches(license_value, r'[A-Za-z0-9 ().+:\-]{1,256}'):
                node['license_hint'] = license_value
            for flag in ('dev', 'optional', 'devOptional', 'inBundle', 'bundled', 'peer', 'extraneous'):
                if flag in record:
                    if type(record[flag]) is bool:
                        node[flag] = record[flag]
                    else:
                        self.inv.issue('invalid_npm_flag', node['id'], field=flag)
            for field in ('os', 'cpu', 'libc'):
                if field in record:
                    values = record[field]
                    if isinstance(values, list) and all(matches(x, r'!?[A-Za-z0-9_.-]+') for x in values):
                        node[field] = values
                    else:
                        self.inv.issue('invalid_npm_platform_filter', node['id'], field=field)
        for path, target in self.links.items():
            if target not in self.nodes:
                self.inv.issue('unresolved_npm_link', location_sha256=checksum(path))

    def workspace_edges(self):
        root = self.nodes.get('')
        if not root or not isinstance(self.packages[''], dict) or 'workspaces' not in self.packages['']:
            return {}
        patterns = _workspace_patterns(self.packages['']['workspaces'], self.inv)
        if patterns is None:
            return {}
        members = {}
        for path, node in self.nodes.items():
            parts = path.split('/')
            if not path or parts[0] == '..' or 'node_modules' in parts:
                continue
            if any(_workspace_match(parts, pattern) for pattern in patterns):
                name = node['name']
                if name and self.links.get('node_modules/' + name) == path:
                    node['role'] = 'workspace'
                    members[name] = path
                else:
                    self.inv.issue('unresolved_npm_workspace', node['id'])
        return members

    def resolve(self, path, alias):
        while True:
            candidate = posixpath.join(path, 'node_modules', alias)
            if posixpath.basename(path) != 'node_modules' and candidate in self.packages:
                actual = self.links.get(candidate, candidate)
                return True, self.nodes.get(actual) if actual not in self.invalid else None
            if path in ('', '..') or path.endswith('/..'):
                return False, None
            path = posixpath.dirname(path)

    def edges(self, members):
        links = set(self.links.values())
        for path, node in self.nodes.items():
            record = self.packages[path]
            groups = ['requires'] if self.legacy else ['peerDependencies', 'dependencies', 'optionalDependencies']
            if not self.legacy and (path == '' or (path in links and 'node_modules' not in path.split('/'))):
                groups.append('devDependencies')
            declarations = {}
            for group in groups:
                if self.legacy and path == '':
                    continue
                for alias, spec in self.inv.mapping(record, group, node['id']).items():
                    declarations[alias] = (group, spec)
            if path == '':
                for name, target in members.items():
                    declarations[name] = ('workspace', 'file:' + target)
            for alias, (group, spec) in declarations.items():
                if not isinstance(spec, str):
                    self.inv.issue('invalid_npm_requirement', node['id'], group=group)
                    continue
                if not package_name(alias):
                    self.inv.issue('invalid_npm_dependency_name', node['id'], name_sha256=checksum(alias))
                    continue
                location_found, target = self.resolve(path, alias)
                if group == 'peerDependencies':
                    meta = self.inv.mapping(record, 'peerDependenciesMeta', node['id']).get(alias)
                    if isinstance(meta, dict) and meta.get('optional') is True:
                        group = 'peerOptional'
                    if (target and 'node_modules' in path.split('/') and
                            posixpath.join(path, 'node_modules', alias) in self.packages):
                        # Arborist reports PEER LOCAL: an installed package cannot supply its own peer.
                        self.inv.issue('npm_invalid_peer_local', node['id'], alias=alias, group=group)
                        continue
                if not location_found and group in ('peerOptional', 'optionalDependencies'):
                    # Arborist permits an optional edge to have no installed target.
                    declaration = {'from': node['id'], 'alias': alias, 'group': group}
                    if requirement(spec) is not None:
                        declaration['requirement'] = spec
                    else:
                        declaration['specifier_sha256'] = checksum(spec)
                    self.inv.output.setdefault('optional_without_install_location', []).append(declaration)
                    continue
                self.inv.edge(node['id'], target['id'] if target else None, alias, group, spec, spec)


def npm_report(doc):
    inv = Inventory('npm-lock')
    version = doc.get('lockfileVersion') if isinstance(doc, dict) else None
    if type(version) is not int or version not in (1, 2, 3):
        inv.issue('unsupported_npm_lock_version')
        return inv.output
    inv.output['format_version'] = version
    if version == 1:
        packages = _legacy_packages(doc, inv)
        # Hoisted transitive packages appear at the top level too.
        inv.output['root_evidence'] = 'direct_dependencies_not_recorded'
        inv.output['graph_evidence'] = 'legacy_requires_at_install_locations'
    else:
        packages = doc.get('packages')
        if not isinstance(packages, dict):
            inv.issue('missing_npm_packages_table')
            return inv.output
        if '' not in packages:
            inv.issue('missing_npm_project_record')
        inv.output['graph_evidence'] = 'dependencies_at_install_locations'
    graph = _NpmGraph(inv, packages, version == 1)
    graph.inventory()
    graph.edges(graph.workspace_edges())
    return inv.output
