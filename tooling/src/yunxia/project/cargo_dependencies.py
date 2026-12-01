"""Read Cargo evidence from supplied files, without invoking Cargo or following paths."""
from bisect import bisect_left
from collections import defaultdict, deque
from itertools import takewhile
from fnmatch import fnmatchcase
import hashlib
from pathlib import PurePosixPath
import posixpath
import re

from ..common import valid_relative_path


GROUPS = {'dependencies': 'normal', 'dev-dependencies': 'dev', 'build-dependencies': 'build'}
# Local crates and alternative registries may have Unicode package names.
NAME = r'[\w-]+'
VERSION = r'[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.+-]+)?'
REQUIREMENT = r'[0-9A-Za-z.*+!<>=~^, -]+'
TARGET = r'[0-9A-Za-z_() ,=".+-]+'
LICENSE = r'[A-Za-z0-9(][A-Za-z0-9().+: -]*(?:/[A-Za-z0-9][A-Za-z0-9.+-]*)?'


def text(value, pattern):
    return isinstance(value, str) and 0 < len(value) <= 1024 and re.fullmatch(pattern, value) is not None


def report(fmt, evidence):
    return {'format': fmt, 'evidence_kind': evidence, 'components': [], 'relationships': [], 'issues': []}


def issue(result, reason):
    value = {'reason': reason}
    if value not in result['issues']:
        result['issues'].append(value)


def array(value, result, reason):
    if isinstance(value, list):
        return value
    issue(result, reason)
    return []


def feature_name(value):
    if not isinstance(value, str) or not 0 < len(value) <= 1024:
        return False
    # Cargo permits Unicode XID names with a digit at the start and -+. after it.
    if value[0] in '-+.':
        return False
    value = value.translate(str.maketrans({'-': '_', '+': '_', '.': '_'}))
    return value.isidentifier() or (value[0] in '0123456789' and ('_' + value).isidentifier())


def features(raw, result):
    known = set()
    for feature in array(raw, result, 'invalid_cargo_features'):
        if feature_name(feature):
            known.add(feature)
        else:
            issue(result, 'invalid_cargo_features')
    return sorted(known)


def license_fields(component, info, result):
    license_value = info.get('license')
    if license_value is not None:
        if text(license_value, LICENSE):
            component['license'] = license_value
        else:
            issue(result, 'cargo_license_not_parsed')
    filename = info.get('license_file', info.get('license-file'))
    if filename is not None:
        # Cargo may report absolute paths or paths outside this crate.
        if (valid_relative_path(filename) and text(filename, r'[\w .()/-]+')
                and not filename.startswith('//')):
            component['license_file'] = filename
        else:
            component['license_file_present'] = True
            issue(result, 'cargo_license_file_path_omitted')


def origin(source):
    if source is None:
        return {'source_kind': 'path'}
    family = source.partition('+')[0]
    return {'source_kind': family if family in ('registry', 'sparse', 'git', 'path') else 'other',
            'source_sha256': hashlib.sha256(source.encode('utf-8', 'surrogatepass')).hexdigest()}


def declarations(doc, result):
    def groups(table, target):
        for section, group in GROUPS.items():
            for spelling in dict.fromkeys((section, section.replace('-', '_'))):
                if spelling not in table:
                    continue
                deps = table[spelling]
                if not isinstance(deps, dict):
                    issue(result, 'invalid_cargo_dependencies')
                    continue
                for name, spec in deps.items():
                    yield name, spec, group, target
    yield from groups(doc, None)
    targets = doc.get('target', {})
    if not isinstance(targets, dict):
        issue(result, 'invalid_cargo_target')
        return
    for target, table in targets.items():
        if not text(target, TARGET) or not isinstance(table, dict):
            issue(result, 'invalid_cargo_target')
            continue
        yield from groups(table, target)


def manifest_at(location, directory):
    if (not isinstance(directory, str) or not directory or directory.startswith(('/', '~'))
            or ':' in directory or '\\' in directory):
        return None
    path = posixpath.normpath(posixpath.join(posixpath.dirname(location), directory, 'Cargo.toml'))
    return path if valid_relative_path(path) else None


def matches_member(path, pattern):
    """Match globs by path component; a recursive ** may consume zero components."""
    parts = [] if path == '.' else path.split('/')
    positions = {0}
    for token in pattern.split('/'):
        if token == '**':
            positions = set(range(min(positions), len(parts) + 1)) if positions else set()
        elif token and token != '.':
            positions = {i + 1 for i in positions if i < len(parts) and fnmatchcase(parts[i], token)}
    return len(parts) in positions


def workspace_members(manifests, results):
    roots = {p for p, doc in manifests.items() if isinstance(doc.get('workspace'), dict)}
    owners = {}
    paths = sorted(manifests)
    for root in sorted(roots):
        doc, result = manifests[root], results[root]
        ws = doc['workspace']
        rootdir = posixpath.dirname(root) or '.'
        def patterns(key):
            entries = array(ws.get(key, []), result, 'invalid_cargo_workspace_members')
            if any(not isinstance(v, str) or not v for v in entries):
                issue(result, 'invalid_cargo_workspace_members')
            return [v for v in entries if isinstance(v, str) and v]
        includes, excludes = patterns('members'), patterns('exclude')
        def directories(entries):
            return {PurePosixPath(p).parent for value in entries if (p := manifest_at(root, value))}
        include_dirs, exclude_dirs = directories(includes), directories(excludes)
        def excluded(path):
            # Cargo compares literal directory prefixes here, even when the member
            # search itself used a glob. Explicit member prefixes take precedence.
            parents = PurePosixPath(path).parents
            return not exclude_dirs.isdisjoint(parents) and include_dirs.isdisjoint(parents)
        members = {root}
        matched = set()
        for pattern in includes:
            segments = pattern.split('/')
            head = list(takewhile(lambda part: not any(c in part for c in '*?['), segments))
            literal = len(head) == len(segments)
            if literal:
                path = manifest_at(root, pattern)
                candidates = [path] if path in manifests else []
            else:
                # Restrict a member glob to manifests under its literal directory prefix.
                # This also keeps unrelated workspaces in a monorepo independent.
                prefix_manifest = manifest_at(root, '/'.join(head) or '.')
                if prefix_manifest is None:
                    continue
                directory = posixpath.dirname(prefix_manifest)
                prefix = directory + '/' if directory else ''
                start = bisect_left(paths, prefix)
                candidates = takewhile(lambda path: path.startswith(prefix),
                                       (paths[i] for i in range(start, len(paths))))
            for path in candidates:
                rel = posixpath.relpath(posixpath.dirname(path) or '.', rootdir)
                if literal or matches_member(rel, pattern):
                    matched.add(pattern)
                    if not excluded(path):
                        members.add(path)
        if set(includes) != matched:
            issue(result, 'cargo_workspace_member_missing')

        # Path dependencies under a workspace can be implicit members.
        queue = deque(sorted(members))
        while queue:
            path = queue.popleft()
            for alias, spec, _, _ in declarations(manifests[path], results[path]):
                if isinstance(spec, dict) and spec.get('workspace') is True:
                    inherited = ws.get('dependencies')
                    spec = inherited.get(alias) if isinstance(inherited, dict) else None
                    location = root
                else:
                    location = path
                if not isinstance(spec, dict) or 'path' not in spec:
                    continue
                target = manifest_at(location, spec['path'])
                if target not in manifests or target in members:
                    continue
                rel = posixpath.relpath(posixpath.dirname(target) or '.', rootdir)
                package = manifests[target].get('package')
                workspace = manifest_at(target, package.get('workspace')) if isinstance(package, dict) else None
                inside = rel != '..' and not rel.startswith('../')
                if (inside or workspace == root) and target not in roots and not excluded(target):
                    members.add(target)
                    queue.append(target)
        for path in sorted(members):
            if path in owners and owners[path] != root:
                issue(results[path], 'ambiguous_cargo_workspace')
                owners[path] = None
            else:
                owners[path] = root
        result['workspace_members'] = sorted(p for p in members if isinstance(manifests[p].get('package'), dict))
    for path, doc in manifests.items():
        package = doc.get('package')
        if isinstance(package, dict) and 'workspace' in package:
            location = manifest_at(path, package['workspace'])
            if location not in roots or owners.get(path) != location:
                issue(results[path], 'cargo_workspace_unresolved')
                owners[path] = None
    return owners


def resolved_spec(alias, spec, inherited, edition, result):
    if isinstance(spec, str):
        return {'version': spec}
    if not isinstance(spec, dict):
        issue(result, 'invalid_cargo_dependency')
        return {}
    if 'workspace' not in spec:
        return spec
    base = inherited.get(alias)
    if spec['workspace'] is not True or not isinstance(base, (dict, str)):
        issue(result, 'cargo_workspace_dependency_unresolved')
        return {'workspace': True}
    base = {'version': base} if isinstance(base, str) else base
    combined = dict(base)
    if 'optional' in spec:
        combined['optional'] = spec['optional']
    if 'default-features' in spec:
        if spec['default-features'] is False and base.get('default-features', True) is True:
            issue(result, 'cargo_inherited_default_features_conflict')
            # Cargo ignores the member override before edition 2024 and rejects
            # it from edition 2024. Only report an effective flag if established.
            if edition in ('2015', '2018', '2021'):
                combined['default-features'] = True
            else:
                combined.pop('default-features', None)
        else:
            combined['default-features'] = spec['default-features']
    combined['features'] = features(base.get('features', []), result) + features(spec.get('features', []), result)
    return combined


def manifest_result(path, doc, root, docs, result):
    ws = docs[root]['workspace'] if root is not None else {}
    if doc.get('patch') or doc.get('replace'):
        issue(result, 'cargo_member_source_overrides_ignored' if root is not None and root != path
              else 'cargo_source_overrides_require_resolution')
    package = doc.get('package')
    if package is None and 'workspace' in doc:
        if not isinstance(doc['workspace'], dict):
            issue(result, 'invalid_cargo_workspace')
        return
    if not isinstance(package, dict) or not text(package.get('name'), NAME):
        issue(result, 'invalid_cargo_package')
        return
    project = {'id': 'package', 'name': package['name'], 'role': 'project'}
    settings = {}
    for key in ('version', 'license', 'license-file', 'edition'):
        value = package.get(key, '2015' if key == 'edition' else None)
        if isinstance(value, dict):
            defaults = ws.get('package')
            if value.get('workspace') is True and isinstance(defaults, dict) and key in defaults:
                value = defaults[key]
                if key == 'license-file' and root != path:
                    project['license_file_base'] = root
            else:
                issue(result, 'cargo_workspace_package_field_unresolved')
                value = None
        settings[key] = value
    if text(settings['version'], VERSION):
        project['version'] = settings['version']
    elif settings['version'] is not None:
        issue(result, 'invalid_cargo_version')
    license_fields(project, settings, result)
    result['components'].append(project)
    if root is not None:
        result['workspace_manifest'] = root
    inherited = ws.get('dependencies', {})
    if not isinstance(inherited, dict):
        issue(result, 'invalid_cargo_workspace_dependencies')
        inherited = {}
    for alias, raw, group, target in declarations(doc, result):
        if not text(alias, NAME):
            issue(result, 'invalid_cargo_dependency')
            continue
        spec = resolved_spec(alias, raw, inherited, settings['edition'], result)
        name = spec.get('package', alias)
        if not text(name, NAME):
            issue(result, 'invalid_cargo_dependency')
            continue
        cid = 'declaration-' + str(len(result['components']))
        component = {'id': cid, 'name': name}
        if 'version' in spec:
            if text(spec['version'], REQUIREMENT):
                component['requirement'] = spec['version']
            else:
                issue(result, 'invalid_cargo_requirement')
        location = next((k for k in ('git', 'path', 'registry', 'registry-index') if k in spec), None)
        if location:
            value = spec[location]
            if isinstance(value, str):
                component.update(origin(location + '+' + value))
                component['source_kind'] = 'registry' if location == 'registry-index' else location
                if location == 'path':
                    base = root if isinstance(raw, dict) and raw.get('workspace') is True else path
                    target_manifest = manifest_at(base, value) if base is not None else None
                    if target_manifest not in docs:
                        issue(result, 'cargo_path_dependency_unavailable')
                    else:
                        component['manifest'] = target_manifest
            else:
                issue(result, 'invalid_cargo_source')
        elif not spec.get('workspace') and spec:
            component['source_kind'] = 'registry'
        edge = {'from': project['id'], 'to': cid, 'group': group, 'alias': alias}
        if target is not None:
            edge['target'] = target
        for option in ('optional', 'default-features'):
            if option in spec:
                if type(spec[option]) is bool:
                    edge[option.replace('-', '_')] = spec[option]
                else:
                    issue(result, 'invalid_cargo_dependency_option')
        if 'features' in spec:
            edge['features'] = features(spec['features'], result)
        result['components'].append(component)
        result['relationships'].append(edge)


def lock_report(doc):
    result = report('cargo-lock', 'locked')
    # Lock versions without an explicit version have legacy serialization conventions.
    version = doc.get('version')
    if type(version) is not int or version not in (3, 4):
        issue(result, 'unsupported_cargo_lock_version')
        return result
    result['format_version'] = version
    entries = array(doc.get('package'), result, 'invalid_cargo_lock_packages')
    by_key = defaultdict(list)
    package_rows = []
    for item in entries:
        if not isinstance(item, dict) or not text(item.get('name'), NAME) or not text(item.get('version'), VERSION):
            issue(result, 'invalid_cargo_locked_package')
            continue
        name, ver, source = item['name'], item['version'], item.get('source')
        if source is not None and not isinstance(source, str):
            issue(result, 'invalid_cargo_source')
            continue
        cid = 'package-' + str(len(package_rows))
        for key in ((name,), (name, ver), (name, ver, (source or '').partition('#')[0])):
            by_key[key].append(cid)
        if len(by_key[(name, ver, (source or '').partition('#')[0])]) > 1:
            issue(result, 'ambiguous_cargo_locked_package')
        result['components'].append({'id': cid, 'name': name, 'version': ver, **origin(source)})
        package_rows.append((cid, item))

    for cid, item in package_rows:
        for dep in array(item.get('dependencies', []), result, 'invalid_cargo_locked_dependencies'):
            m = re.fullmatch(r'(' + NAME + r')(?: ([^ ()]+)(?: \(([^()]+)\))?)?', dep) if isinstance(dep, str) else None
            if not m:
                issue(result, 'invalid_cargo_lock_reference')
                continue
            key = tuple(x.partition('#')[0] for x in m.groups() if x is not None)
            matches = by_key.get(key, [])
            if len(matches) != 1:
                issue(result, 'ambiguous_cargo_lock_reference' if matches else 'unresolved_cargo_lock_reference')
            else:
                result['relationships'].append({'from': cid, 'to': matches[0]})
    return result


def static_reports(documents):
    manifests = {p: doc for p, doc in documents.items() if posixpath.basename(p) == 'Cargo.toml'}
    results = {p: report('cargo-manifest', 'declared') for p in manifests}
    owners = workspace_members(manifests, results)
    for path, doc in manifests.items():
        manifest_result(path, doc, owners.get(path), manifests, results[path])
    for path, doc in documents.items():
        if posixpath.basename(path) == 'Cargo.lock':
            results[path] = lock_report(doc)
    return results


def metadata_report(doc):
    result = report('cargo-metadata', 'resolved-metadata')
    if not isinstance(doc, dict) or type(doc.get('version')) is not int or doc['version'] != 1:
        issue(result, 'unsupported_cargo_metadata_version')
        return result
    result['format_version'] = 1
    result['platform_selection'] = 'unknown'
    result['feature_selection'] = 'unknown'
    raw_members = array(doc.get('workspace_members'), result, 'cargo_workspace_members_missing')
    members = {member for member in raw_members if isinstance(member, str)}
    if len(members) != len(raw_members):
        issue(result, 'invalid_cargo_workspace_members')
    components = {}
    for pkg in array(doc.get('packages'), result, 'invalid_cargo_metadata_packages'):
        if (not isinstance(pkg, dict) or not isinstance(pkg.get('id'), str) or not pkg['id']
                or not text(pkg.get('name'), NAME) or not text(pkg.get('version'), VERSION)):
            issue(result, 'invalid_cargo_metadata_package')
            continue
        key = pkg['id']
        if key in components:
            issue(result, 'duplicate_cargo_metadata_id')
            components[key] = None
            continue
        source = pkg.get('source')
        if source is not None and not isinstance(source, str):
            issue(result, 'invalid_cargo_source')
            continue
        component = {'id': 'package-' + str(len(result['components'])), 'name': pkg['name'],
                     'version': pkg['version']}
        component.update(origin(source) if 'source' in pkg else {'source_kind': 'unknown'})
        if isinstance(doc.get('workspace_members'), list):
            component['workspace_member'] = key in members
        license_fields(component, pkg, result)
        components[key] = component
        result['components'].append(component)
    if members - components.keys():
        issue(result, 'unresolved_cargo_workspace_member')
    resolve = doc.get('resolve')
    if not isinstance(resolve, dict) or not isinstance(resolve.get('nodes'), list):
        issue(result, 'dependency_graph_unavailable')
        return result
    if isinstance(resolve.get('root'), str) and components.get(resolve['root']):
        result['root'] = components[resolve['root']]['id']
    # Cargo's packages array may include definitions outside the filtered resolve.
    for component in result['components']:
        component['in_resolve'] = False
    for node in resolve['nodes']:
        if not isinstance(node, dict) or not isinstance(node.get('id'), str) or not components.get(node['id']):
            issue(result, 'invalid_cargo_metadata_node')
            continue
        component = components[node['id']]
        component['in_resolve'] = True
        if 'features' in node:
            component['features'] = features(node['features'], result)
        if 'deps' not in node:
            # Older format-version 1 output exposes only IDs.
            deps = [{'pkg': v} for v in array(node.get('dependencies'), result, 'invalid_cargo_metadata_edges')]
        else:
            deps = array(node['deps'], result, 'invalid_cargo_metadata_edges')
        for dep in deps:
            if not isinstance(dep, dict) or not isinstance(dep.get('pkg'), str) or not components.get(dep['pkg']):
                issue(result, 'unresolved_cargo_metadata_edge')
                continue
            edge = {'from': component['id'], 'to': components[dep['pkg']]['id']}
            if text(dep.get('name'), NAME):
                edge['alias'] = dep['name']
            kinds = array(dep.get('dep_kinds', []), result, 'invalid_cargo_dependency_kinds')
            if not kinds:
                result['relationships'].append(edge)
            for kind in kinds:
                if not isinstance(kind, dict) or kind.get('kind') not in (None, 'dev', 'build'):
                    issue(result, 'unknown_cargo_dependency_kind')
                    continue
                detail = dict(edge, group=kind.get('kind') or 'normal')
                target = kind.get('target')
                if target is not None:
                    if text(target, TARGET):
                        detail['target'] = target
                    else:
                        issue(result, 'invalid_cargo_target')
                result['relationships'].append(detail)
    return result
