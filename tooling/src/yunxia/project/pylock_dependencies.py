"""Read package selection evidence from PyPA locks and pip installation reports."""
from collections import defaultdict
import hashlib
import json
import re
from urllib.parse import unquote, urlsplit

from .python_locks import EXPRESSION, VERSION, matches, normalized


ENVIRONMENT = ('implementation_name', 'implementation_version', 'os_name', 'platform_machine',
               'platform_python_implementation', 'platform_release', 'platform_system',
               'platform_version', 'python_full_version', 'python_version', 'sys_platform')
LABEL = re.compile(r'[A-Za-z0-9_.+ -]{1,255}')
DIGEST = re.compile(r'[a-fA-F0-9]{2,512}')
HASH_NAME = re.compile(r'[a-zA-Z0-9_-]{1,32}')
FILENAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.+!-]{0,254}')
COMMIT = re.compile(r'[A-Fa-f0-9]{7,128}|[0-9]{1,20}')


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


class Evidence:
    def __init__(self, fmt, kind):
        self.report = {'format': fmt, 'evidence_kind': kind, 'components': [], 'relationships': [], 'issues': []}

    def issue(self, field, reason='invalid_python_report_field'):
        self.report['issues'].append({'field': field, 'reason': reason})

    def optional_text(self, source, key, target, field, pattern=EXPRESSION):
        if key in source:
            if matches(source[key], pattern):
                target[key.replace('-', '_')] = source[key]
            else:
                self.issue(field + '.' + key)

    def array(self, source, key, field):
        value = source.get(key)
        if not isinstance(value, list):
            self.issue(field + '.' + key)
            return []
        return value

    def strings(self, source, key, target, field, *, names=False):
        if key not in source:
            return
        result = []
        for raw in self.array(source, key, field):
            value = normalized(raw) if names else raw if matches(raw, EXPRESSION) else None
            if value is None:
                self.issue(field + '.' + key)
            else:
                result.append(value)
        target[key.replace('-', '_')] = result

    def component(self, raw, index, *, version_required):
        field = f'package[{index}]'
        name = normalized(raw.get('name')) if isinstance(raw, dict) else None
        if not name:
            self.issue(field + '.name')
            return None
        node = {'id': f'package-{index}', 'name': name}
        if matches(raw.get('version'), VERSION):
            node['version'] = raw['version']
        elif version_required or 'version' in raw:
            self.issue(field + '.version')
        self.report['components'].append(node)
        return node

    def hashes(self, obj, artifact, field, *, required):
        values = obj.get('hashes')
        if not required and 'hash' in obj:
            legacy = obj['hash']
            if not isinstance(legacy, str) or '=' not in legacy:
                self.issue(field + '.hash')
            else:
                algorithm, value = legacy.split('=', 1)
                if 'hashes' not in obj:
                    values = {algorithm: value}
                elif isinstance(values, dict):
                    current = values.get(algorithm)
                    if not isinstance(current, str) or current.lower() != value.lower():
                        self.issue(field + '.hash', 'conflicting_pip_archive_hash')
        if not required and 'hash' not in obj and 'hashes' not in obj:
            return
        if not isinstance(values, dict) or not values:
            self.issue(field + '.hashes')
            return
        safe = {}
        for algorithm, value in values.items():
            if not matches(algorithm, HASH_NAME) or not matches(value, DIGEST) or len(value) % 2:
                self.issue(field + '.hashes')
                continue
            try:
                length = hashlib.new(algorithm).digest_size * 2
            except ValueError:
                length = None
            if length and len(value) != length:
                self.issue(field + '.hashes')
            else:
                safe[algorithm] = value.lower()
        artifact['hashes'] = safe

    def artifact(self, kind, raw, field, *, pylock):
        result = {'kind': kind}
        if not isinstance(raw, dict):
            self.issue(field)
            return result
        # Neither local path, private URL, subdirectory nor requested VCS ref is printed.
        for key in ('path', 'url', 'subdirectory', 'requested-revision'):
            if key in raw:
                if nonempty(raw[key]):
                    result[key.replace('-', '_') + '_sha256'] = digest(raw[key])
                else:
                    self.issue(field + '.' + key)
        if ((kind == 'directory' and pylock and 'path_sha256' not in result)
                or not any(key in result for key in ('path_sha256', 'url_sha256'))):
            self.issue(field, 'missing_python_artifact_location')
        if kind in ('wheel', 'sdist', 'archive'):
            self.hashes(raw, result, field, required=pylock)
            if 'size' in raw:
                if type(raw['size']) is int and raw['size'] >= 0:
                    result['size'] = raw['size']
                else:
                    self.issue(field + '.size')
        if kind in ('wheel', 'sdist'):
            filename = raw.get('name')
            if filename is None:
                location = raw.get('path') or raw.get('url')
                if isinstance(location, str):
                    try:
                        path = location if raw.get('path') else unquote(urlsplit(location).path)
                        filename = path.replace('\\', '/').rsplit('/', 1)[-1]
                    except ValueError:
                        pass
            if matches(filename, FILENAME):
                result['filename'] = filename
            else:
                self.issue(field + '.name')
        if kind == 'vcs':
            if raw.get('type') in ('git', 'hg', 'bzr', 'svn'):
                result['vcs'] = raw['type']
            else:
                self.issue(field + '.type')
            commit = raw.get('commit-id')
            if matches(commit, COMMIT):
                result['commit_id'] = commit
            elif nonempty(commit):
                result['commit_id_sha256'] = digest(commit)
            else:
                self.issue(field + '.commit-id')
        if kind == 'directory' and 'editable' in raw:
            if type(raw['editable']) is bool:
                result['editable'] = raw['editable']
            else:
                self.issue(field + '.editable')
        return result


def selector_matches(selector, actual):
    # A nested selector may only name the VCS URL, omitting other VCS fields.
    if isinstance(selector, dict):
        return isinstance(actual, dict) and all(k in actual and selector_matches(v, actual[k])
                                               for k, v in selector.items())
    if isinstance(selector, list):
        return (isinstance(actual, list) and len(selector) == len(actual)
                and all(selector_matches(value, target) for value, target in zip(selector, actual)))
    return type(selector) is type(actual) and selector == actual


def pylock_report(doc):
    evidence = Evidence('pylock', 'locked')
    out = evidence.report
    if not isinstance(doc, dict) or doc.get('lock-version') != '1.0':
        evidence.issue('lock-version', 'unsupported_pylock_version')
        return out
    out['format_version'] = '1.0'
    if not nonempty(doc.get('created-by')):
        evidence.issue('created-by')
    else:
        evidence.optional_text(doc, 'created-by', out, 'document', LABEL)
    evidence.optional_text(doc, 'requires-python', out, 'document')
    evidence.strings(doc, 'environments', out, 'document')
    for key in ('extras', 'dependency-groups', 'default-groups'):
        evidence.strings(doc, key, out, 'document', names=True)

    records = []
    incomplete_nodes = set()
    by_name = defaultdict(list)
    packages = evidence.array(doc, 'packages', 'document')
    for i, raw in enumerate(packages):
        before = len(out['issues'])
        node = evidence.component(raw, i, version_required=False)
        if node is None:
            continue
        field = node['id']
        if node['name'] != raw['name']:
            evidence.issue(field + '.name', 'unnormalized_pylock_package_name')
        evidence.optional_text(raw, 'marker', node, field)
        evidence.optional_text(raw, 'requires-python', node, field)
        if 'index' in raw:
            if nonempty(raw['index']):
                node['index_sha256'] = digest(raw['index'])
            else:
                evidence.issue(field + '.index')
        artifacts = []
        for kind in ('directory', 'archive', 'vcs', 'sdist'):
            if kind in raw:
                artifacts.append(evidence.artifact(kind, raw[kind], field + '.' + kind, pylock=True))
        if 'wheels' in raw:
            for j, wheel in enumerate(evidence.array(raw, 'wheels', field)):
                artifacts.append(evidence.artifact('wheel', wheel, f'{field}.wheels[{j}]', pylock=True))
        direct = [a for a in artifacts if a['kind'] in ('directory', 'vcs', 'archive')]
        if not artifacts or (direct and len(artifacts) != 1):
            evidence.issue(field, 'missing_or_conflicting_pylock_sources')
        node['artifacts'] = artifacts
        if artifacts:
            node['source_sha256'] = digest(json.dumps([node.get('index_sha256'), artifacts], sort_keys=True))
        if len(out['issues']) != before:
            incomplete_nodes.add(node['id'])
        records.append((raw, node))
        by_name[node['name']].append((raw, node))
    explicit = 0
    for raw, node in records:
        if 'dependencies' not in raw:
            continue
        if isinstance(raw['dependencies'], list):
            explicit += 1
        for selector in evidence.array(raw, 'dependencies', node['id']):
            field = node['id'] + '.dependencies'
            if not isinstance(selector, dict) or not selector:
                evidence.issue(field)
                continue
            if 'name' in selector:
                candidates = by_name.get(normalized(selector['name']), ())
            else:
                # A malformed unnamed entry could also satisfy an unqualified selector.
                candidates = records if len(records) == len(packages) else ()
            found = None
            for target, component in candidates:
                if selector_matches(selector, target):
                    if found is not None:
                        found = None
                        break
                    found = component['id']
            if found is None or found in incomplete_nodes or node['id'] in incomplete_nodes:
                evidence.issue(field, 'unresolved_or_ambiguous_pylock_dependency')
                unresolved = {'from': node['id']}
                if normalized(selector.get('name')):
                    unresolved['name'] = normalized(selector['name'])
                out.setdefault('unresolved', []).append(unresolved)
            else:
                out['relationships'].append({'from': node['id'], 'to': found})
    if not explicit:
        out['graph_evidence'] = 'not_provided'
    elif explicit < len(records):
        out['graph_evidence'] = 'partial_audit_dependencies'
    else:
        out['graph_evidence'] = 'explicit_audit_dependencies'
    return out


def pip_report(doc):
    evidence = Evidence('pip-install-report', 'reported_selection')
    out = evidence.report
    if not isinstance(doc, dict) or doc.get('version') != '1':
        evidence.issue('version', 'unsupported_pip_report_version')
        return out
    out.update(format_version='1', graph_evidence='not_provided')
    if matches(doc.get('pip_version'), VERSION):
        out['pip_version'] = doc['pip_version']
    else:
        evidence.issue('pip_version')
    env = doc.get('environment')
    if isinstance(env, dict):
        if any(key not in env for key in ENVIRONMENT):
            evidence.issue('environment', 'partial_pip_report_environment')
        out['environment'] = {}
        for key in ENVIRONMENT:
            if key not in env:
                continue
            if matches(env[key], LABEL):
                out['environment'][key] = env[key]
            elif nonempty(env[key]):
                # Free-form OS details can contain local build paths and host information.
                out['environment'][key + '_sha256'] = digest(env[key])
            else:
                evidence.issue('environment.' + key)
    else:
        evidence.issue('environment')
    for i, item in enumerate(evidence.array(doc, 'install', 'document')):
        field = f'install[{i}]'
        if not isinstance(item, dict):
            evidence.issue(field)
            continue
        meta = item.get('metadata')
        node = evidence.component(meta, i, version_required=True)
        if node is None:
            continue
        for key in ('requested', 'is_direct', 'is_yanked'):
            if type(item.get(key)) is bool:
                node[key] = item[key]
            else:
                evidence.issue(field + '.' + key)
        if 'requested_extras' in item and item.get('requested') is not True:
            evidence.issue(field + '.requested_extras')
        evidence.strings(item, 'requested_extras', node, field, names=True)
        evidence.strings(meta, 'provides_extra', node, field, names=True)
        evidence.optional_text(meta, 'requires_python', node, field)
        evidence.optional_text(meta, 'license_expression', node, field)
        # Requires-Dist lists declarations, including extras and other environments.
        # URLs in declarations can carry credentials. Retain their project name and a digest.
        if 'requires_dist' in meta:
            node['declared_requirements'] = []
            for req in evidence.array(meta, 'requires_dist', field):
                if matches(req, EXPRESSION):
                    node['declared_requirements'].append({'requirement': req})
                elif nonempty(req):
                    match = re.match(r'\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^]]*\])?\s*@', req)
                    declaration = {'requirement_sha256': digest(req)}
                    if match and normalized(match[1]):
                        declaration['name'] = normalized(match[1])
                    # A direct URL can contain semicolons. PEP 508 ends it at whitespace.
                    marker = re.search(r'\s+;\s*(.+)$', req)
                    if match and marker and matches(marker[1], EXPRESSION):
                        declaration['marker'] = marker[1]
                    node['declared_requirements'].append(declaration)
                else:
                    evidence.issue(field + '.requires_dist')
        info = item.get('download_info')
        if not isinstance(info, dict):
            evidence.issue(field + '.download_info')
            continue
        kinds = [k for k in ('archive', 'dir', 'vcs') if k + '_info' in info]
        if len(kinds) != 1 or not isinstance(info[kinds[0] + '_info'], dict):
            evidence.issue(field, 'missing_or_conflicting_pip_sources')
            continue
        kind = kinds[0]
        detail = info[kind + '_info']
        source = {**detail, 'url': info.get('url')}
        if 'subdirectory' in info:
            source['subdirectory'] = info['subdirectory']
        if kind == 'vcs':
            source.update(type=detail.get('vcs'), **{'commit-id': detail.get('commit_id')})
            if 'requested_revision' in detail:
                source['requested-revision'] = detail['requested_revision']
        kind = 'directory' if kind == 'dir' else kind
        if kind == 'archive' and nonempty(source['url']):
            try:
                if unquote(urlsplit(source['url']).path).endswith('.whl'):
                    kind = 'wheel'
            except ValueError:
                evidence.issue(field + '.download_info.url')
        artifact = evidence.artifact(kind, source, field, pylock=False)
        node['artifacts'] = [artifact]
        if artifact.get('url_sha256'):
            node['source_sha256'] = artifact['url_sha256']
    return out
