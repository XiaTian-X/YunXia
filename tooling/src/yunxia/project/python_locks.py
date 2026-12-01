"""Package and dependency evidence recorded in uv and Poetry TOML locks."""
from collections import defaultdict
import hashlib
import json
import operator
import posixpath
import re


NAME = re.compile(r'[a-zA-Z0-9](?:[a-zA-Z0-9._-]{0,253}[a-zA-Z0-9])?')
VERSION = re.compile(
    r'(?=.{1,255}$)v?(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*'
    r'(?:[._-]?(?:alpha|beta|preview|pre|rc|[abc])[._-]?[0-9]*)?'
    r'(?:-[0-9]+|[._-]?(?:post|rev|r)[._-]?[0-9]*)?(?:[._-]?dev[._-]?[0-9]*)?'
    r'(?:\+[a-z0-9]+(?:[._-][a-z0-9]+)*)?', re.IGNORECASE | re.ASCII)
RELEASE = re.compile(r'[0-9]+(?:\.[0-9]+)*')
COMPARISON = re.compile(r'(==|!=|<=|>=|~=|<|>|=|~|\^)?\s*([0-9]+(?:\.[0-9]+)*)(\.\*)?')
OPERATORS = {'': operator.eq, '=': operator.eq, '==': operator.eq, '!=': operator.ne,
             '>': operator.gt, '>=': operator.ge, '<': operator.lt, '<=': operator.le}
EXPRESSION = re.compile(r"""[a-zA-Z0-9 _.,'"><=!~^+*;()|&\[\]-]{1,1024}""")
UV_SOURCES = ('virtual', 'editable', 'directory', 'path', 'registry', 'git', 'url')
POETRY_SOURCES = ('legacy', 'file', 'directory', 'url', 'git')


def normalized(value):
    if isinstance(value, str) and NAME.fullmatch(value):
        return re.sub(r'[-_.]+', '-', value).lower()
    return None


def matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def matches_term(term, version):
    """Compare an existing locked version to one Poetry constraint, preserving unknowns."""
    if term == '*':
        return True
    if term.removeprefix('==') == version:
        return True
    match = COMPARISON.fullmatch(term)
    if not match or not matches(version, RELEASE):
        return None
    op, target, wildcard = match.groups()
    wanted = [int(p) for p in target.split('.')]
    actual = [int(p) for p in version.split('.')]
    size = max(len(wanted), len(actual))
    actual += [0] * (size - len(actual))
    if wildcard:
        prefix_matches = actual[:len(wanted)] == wanted
        if op == '!=':
            return not prefix_matches
        return prefix_matches if op in (None, '=', '==') else None
    lower = wanted + [0] * (size - len(wanted))
    if op in ('~', '~=', '^'):
        if op == '~=':
            if len(wanted) < 2:
                return None
            # Poetry uses the next minor even when a release includes a fourth component.
            index = 0 if len(wanted) == 2 else 1
        elif op == '~':
            index = min(len(wanted) - 1, 1)
        else:
            # Poetry's next_breaking() advances major, minor or patch only.
            index = min(2, next((i for i, value in enumerate(wanted) if value), len(wanted) - 1))
        upper = wanted[:index] + [wanted[index] + 1] + [0] * (size - index - 1)
        return lower <= actual < upper
    return OPERATORS[op or ''](actual, lower)


def accepts_version(requirement, version):
    # A single unknown comparison can change the selected package. Never treat it as a match.
    if not matches(requirement, EXPRESSION) or not matches(version, VERSION):
        return None
    uncertain = False
    for alternative in requirement.split('||'):
        comparisons = [matches_term(term.strip(), version) for term in alternative.split(',')]
        if all(value is True for value in comparisons):
            return True
        if False not in comparisons:
            uncertain = True
    return None if uncertain else False


def source_identity(source, uv):
    """Use the complete source for comparisons, without returning its URL or local path."""
    if not uv and source is None:
        return 'registry', None
    if not isinstance(source, dict) or not all(isinstance(v, str) for v in source.values()):
        return None, None
    if uv:
        keys = [k for k in UV_SOURCES if k in source]
        kind = keys[0] if len(keys) == 1 and source[keys[0]] else None
    else:
        kind = source.get('type') if source.get('type') in POETRY_SOURCES and source.get('url') else None
    if kind is None:
        return None, None
    wire = json.dumps(source, sort_keys=True, separators=(',', ':')).encode()
    return kind, hashlib.sha256(wire).hexdigest()


class _Lock:
    def __init__(self, uv):
        self.uv = uv
        self.data = {'format': 'uv-lock' if uv else 'poetry-lock', 'evidence_kind': 'locked',
                     'components': [], 'relationships': [], 'unresolved': [], 'issues': []}
        self.by_name = defaultdict(list)
        self.packages = []
        self.invalid_ids = set()
        self.uv_ids = set()

    def issue(self, reason, field):
        self.data['issues'].append({'reason': reason, 'field': field})

    def array(self, value, field):
        if isinstance(value, list):
            return value
        self.issue('invalid_python_lock_field', field)
        return []

    def expression(self, dest, key, value, field):
        if matches(value, EXPRESSION):
            dest[key] = value
        else:
            self.issue('unreadable_python_lock_expression', field)

    def strings(self, value, field, *, names=False):
        values = self.array(value, field)
        result = []
        for v in values:
            safe = normalized(v) if names else v if matches(v, EXPRESSION) else None
            if safe is not None:
                result.append(safe)
            else:
                self.issue('unreadable_python_lock_value', field)
        return result

    def extras(self, value, field):
        # Poetry extras list optional package requirements; these are not additional locked nodes.
        result = {}
        if not isinstance(value, dict):
            self.issue('invalid_python_lock_field', field)
            return result
        for key, requirements in value.items():
            extra = normalized(key)
            if extra is None:
                self.issue('invalid_python_extra', field)
                continue
            result[extra] = self.strings(requirements, field)
        return result

    def node(self, pkg, i):
        field = f'package[{i}]'
        name = normalized(pkg.get('name')) if isinstance(pkg, dict) else None
        if not name:
            self.issue('invalid_python_package_name', field)
            return
        component = {'id': f'package-{i}', 'name': name}
        source = pkg.get('source')
        kind, fingerprint = source_identity(source, self.uv)
        if kind is None:
            self.issue('invalid_python_package_source', field)
            self.invalid_ids.add(component['id'])
        else:
            component['source_kind'] = kind
        if fingerprint:
            component['source_sha256'] = fingerprint
        if matches(pkg.get('version'), VERSION):
            component['version'] = pkg['version']
        elif 'version' in pkg or not (self.uv and kind in ('virtual', 'directory', 'editable')):
            self.issue('missing_or_invalid_python_package_version', field)
            self.invalid_ids.add(component['id'])
        if self.uv:
            identity = (name, component.get('version'), fingerprint)
            if identity in self.uv_ids:
                self.issue('duplicate_uv_package_id', field)
            self.uv_ids.add(identity)
        if self.uv and kind in ('virtual', 'editable') and source[kind] == '.':
            component['role'] = 'project'
        if self.uv and 'resolution-markers' in pkg:
            component['resolution_markers'] = self.strings(pkg['resolution-markers'], field)
        if not self.uv:
            if 'groups' in pkg:
                component['groups'] = self.strings(pkg['groups'], field, names=True)
            elif 'category' in pkg:
                component['groups'] = self.strings([pkg['category']], field, names=True)
            if 'markers' in pkg:
                markers = pkg['markers']
                if isinstance(markers, dict):
                    component['group_markers'] = {}
                    for key, value in markers.items():
                        group = normalized(key)
                        if group:
                            self.expression(component['group_markers'], group, value, field)
                        else:
                            self.issue('invalid_python_group', field)
                else:
                    self.expression(component, 'marker', markers, field)
            if 'optional' in pkg:
                if type(pkg['optional']) is bool:
                    component['optional'] = pkg['optional']
                else:
                    self.issue('invalid_python_lock_field', field)
            if 'extras' in pkg:
                component['extras'] = self.extras(pkg['extras'], field)
            if 'python-versions' in pkg:
                self.expression(component, 'requires_python', pkg['python-versions'], field)
        pair = (component, pkg)
        self.by_name[name].append(pair)
        self.packages.append(pair)
        self.data['components'].append(component)

    def edge(self, parent, package, name, spec, attrs):
        field = parent['id'] + '.dependencies'
        dependency = normalized(name)
        if dependency is None or not isinstance(spec, dict):
            self.issue('invalid_python_dependency', field)
            return
        edge = {'from': parent['id'], **attrs}
        candidates = self.by_name.get(dependency, [])
        issue_count = len(self.data['issues'])
        uncertain_versions = set()
        repeated_uv_name = self.uv and len(candidates) > 1
        for raw, key in (('marker', 'marker'), ('markers', 'marker'), ('python', 'python'), ('platform', 'platform')):
            if raw in spec:
                self.expression(edge, key, spec[raw], field)
        for raw in ('extra', 'extras'):
            if raw in spec:
                edge['requested_extras'] = self.strings(spec[raw], field, names=True)
        if 'optional' in spec:
            if type(spec['optional']) is bool:
                edge['optional'] = spec['optional']
            else:
                self.issue('invalid_python_lock_field', field)
        if 'version' in spec:
            req = spec['version']
            self.expression(edge, 'locked_version' if self.uv else 'requirement', req, field)
            if self.uv:
                candidates = [(c, p) for c, p in candidates if c.get('version') == req and req is not None]
            else:
                possible = []
                for candidate, record in candidates:
                    result = accepts_version(req, candidate.get('version'))
                    if result is None:
                        uncertain_versions.add(candidate['id'])
                    if result is not False:
                        possible.append((candidate, record))
                candidates = possible
            if not matches(req, EXPRESSION):
                candidates = []
        if self.uv and 'source' in spec:
            _, wanted = source_identity(spec['source'], True)
            candidates = [(c, p) for c, p in candidates if wanted and c.get('source_sha256') == wanted]
        if repeated_uv_name:
            # uv only fills omitted ID fields when the package name itself is unique.
            if 'source' not in spec:
                candidates = []
            elif 'version' not in spec:
                candidates = [(c, p) for c, p in candidates if 'version' not in c and
                              c.get('source_kind') in ('directory', 'editable', 'virtual')]
        if not self.uv:
            candidates = self.poetry_candidates(candidates, spec, package)
        if (len(candidates) == 1 and candidates[0][0]['id'] not in self.invalid_ids
                and candidates[0][0]['id'] not in uncertain_versions and len(self.data['issues']) == issue_count):
            self.data['relationships'].append(dict(edge, to=candidates[0][0]['id']))
        else:
            self.data['unresolved'].append(dict(edge, name=dependency))
            self.issue('ambiguous_python_dependency' if len(candidates) > 1 else 'unresolved_python_dependency', field)

    def poetry_candidates(self, candidates, spec, package):
        if not any(k in spec for k in ('git', 'url', 'path', 'source')):
            return candidates
        selected = []
        for component, target in candidates:
            source = target.get('source')
            if not isinstance(source, dict) or not component.get('source_kind'):
                continue
            if 'source' in spec and spec['source'] != source.get('reference'):
                continue
            if 'path' in spec:
                parent = package.get('source')
                base = parent.get('url') if isinstance(parent, dict) and parent.get('type') == 'directory' else '.'
                if (source.get('type') not in ('directory', 'file') or not isinstance(base, str)
                        or not isinstance(spec['path'], str)
                        or posixpath.normpath(posixpath.join(base, spec['path'])) != posixpath.normpath(source['url'])):
                    continue
            if 'url' in spec and (source.get('type') != 'url' or spec['url'] != source.get('url')):
                continue
            if 'git' in spec:
                if source.get('type') != 'git' or spec['git'] != source.get('url'):
                    continue
                if any(spec[k] not in (source.get('reference'), source.get('resolved_reference'))
                       for k in ('branch', 'tag', 'rev') if k in spec):
                    continue
                if spec.get('subdirectory') != source.get('subdirectory'):
                    continue
            selected.append((component, target))
        return selected

    def uv_edges(self, parent, pkg):
        def emit(values, attrs):
            for dep in self.array(values, parent['id']):
                self.edge(parent, pkg, dep.get('name') if isinstance(dep, dict) else None, dep, attrs)

        emit(pkg.get('dependencies', []), {'group': 'normal'})
        for key, kind in (('optional-dependencies', 'extra'), ('dev-dependencies', 'dependency_group'),
                          ('dependency-groups', 'dependency_group')):
            groups = pkg.get(key, {})
            if not isinstance(groups, dict):
                self.issue('invalid_python_lock_field', parent['id'])
                continue
            for raw, deps in groups.items():
                group = normalized(raw)
                if group:
                    emit(deps, {'group': kind, 'group_name': group})
                else:
                    self.issue('invalid_python_group', parent['id'])

    def poetry_edges(self, parent, pkg):
        deps = pkg.get('dependencies', {})
        if not isinstance(deps, dict):
            self.issue('invalid_python_lock_field', parent['id'])
            return
        for name, raw in deps.items():
            if raw == []:
                self.issue('invalid_python_dependency', parent['id'])
            declarations = raw if isinstance(raw, list) else [raw]
            for spec in declarations:
                self.edge(parent, pkg, name, {'version': spec} if isinstance(spec, str) else spec, {})

    def mark_workspace_members(self):
        for name in self.data.get('workspace_members', ()):
            local = [c for c, _ in self.by_name.get(name, ()) if
                     c.get('source_kind') in ('editable', 'virtual') and c['id'] not in self.invalid_ids]
            if len(local) != 1:
                self.issue('unresolved_uv_workspace_member', 'manifest.members')
            elif local[0].get('role') != 'project':
                local[0]['role'] = 'workspace'


def python_lock_report(name, doc):
    uv = name == 'uv.lock'
    lock = _Lock(uv)
    report = lock.data
    if not isinstance(doc, dict) or not isinstance(doc.get('metadata', {}), dict):
        lock.issue('invalid_python_lock', 'document')
        return report
    header = doc if uv else doc.get('metadata', {})
    version = header.get('version' if uv else 'lock-version')
    if uv:
        revision = header.get('revision', 0)
        if type(version) is not int or version != 1 or type(revision) is not int or not 0 <= revision <= 3:
            lock.issue('unsupported_uv_lock_version', 'version/revision')
            return report
        report['revision'] = revision
    elif version not in ('1.1', '2.0', '2.1'):
        lock.issue('unsupported_poetry_lock_version', 'metadata.lock-version')
        return report
    report['format_version'] = version
    report['graph_evidence'] = 'locked_package_dependencies' if uv else 'locked_package_dependencies_without_root'
    if 'requires-python' in header or 'python-versions' in header:
        lock.expression(report, 'requires_python', header.get('requires-python', header.get('python-versions')), 'document')
    elif uv:
        lock.issue('missing_uv_requires_python', 'requires-python')
    for key in ('resolution-markers', 'supported-markers', 'required-markers'):
        if uv and key in doc:
            report[key.replace('-', '_')] = lock.strings(doc[key], key)
    if not uv and 'extras' in doc:
        report['root_extras'] = lock.extras(doc['extras'], 'extras')
    if uv:
        manifest = doc.get('manifest', {})
        if not isinstance(manifest, dict):
            lock.issue('invalid_python_lock_field', 'manifest')
        else:
            if 'members' in manifest:
                report['workspace_members'] = lock.strings(manifest['members'], 'manifest.members', names=True)
            if manifest.get('requirements') or manifest.get('dependency-groups'):
                # uv stores these non-project roots as resolver inputs, outside the package graph.
                report['root_evidence'] = 'manifest_requirements_outside_locked_graph'
        if doc.get('conflicts'):
            lock.issue('uv_conflicting_groups_or_extras_require_review', 'conflicts')
        if 'package' in doc and 'distribution' in doc:
            lock.issue('duplicate_uv_package_tables', 'package')
            return report
        packages = doc.get('package', doc.get('distribution', []))
    else:
        packages = doc.get('package')
    for i, pkg in enumerate(lock.array(packages, 'package')):
        lock.node(pkg, i)
    if uv:
        lock.mark_workspace_members()
    for parent, pkg in lock.packages:
        if uv:
            lock.uv_edges(parent, pkg)
        else:
            lock.poetry_edges(parent, pkg)
    return report
