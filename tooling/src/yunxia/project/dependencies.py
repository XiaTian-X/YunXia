"""Read-only dependency evidence. Adoption snapshots keep their original schema."""
from collections import defaultdict
from pathlib import Path
import re
import stat
import tomllib

from ..common import parse_json
from . import workflow
from .cargo_dependencies import metadata_report, static_reports
from .gradle_dependencies import gradle_report
from .gradle_lock import gradle_lock_report
from .node_locks import pnpm_report, yarn_report
from .npm_dependencies import npm_report
from .pylock_dependencies import pip_report, pylock_report
from .python_locks import python_lock_report
from .sbom_dependencies import sbom_report
from .swift_dependencies import swift_report
from .swift_graph import is_swift_graph, swift_graph_report


MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_ANALYSIS_BYTES = 64 * 1024 * 1024
PACKAGE_LOCK_FORMATS = {'package-lock.json': 'npm-lock', 'npm-shrinkwrap.json': 'npm-lock',
                        'pnpm-lock.yaml': 'pnpm-lock', 'yarn.lock': 'yarn-lock',
                        'uv.lock': 'uv-lock', 'poetry.lock': 'poetry-lock'}
OTHER_STATIC_FORMATS = {'Cargo.toml': 'cargo-manifest', 'Cargo.lock': 'cargo-lock',
                        'gradle.lockfile': 'gradle-lock', 'Package.resolved': 'swift-resolved'}


def package_lock_format(name):
    if name and (name == 'pylock.toml' or re.fullmatch(r'pylock\.[^.]+\.toml', name)):
        return 'pylock'
    return PACKAGE_LOCK_FORMATS.get(name)


def static_format(name):
    # Keep analysis-only file recognition independent of the saved adoption snapshot.
    return OTHER_STATIC_FORMATS.get(name) or package_lock_format(name)


def incomplete(fmt, reason):
    return {'format': fmt, 'components': [], 'relationships': [],
            'issues': [{'reason': reason}]}


def read_input(path, label, remaining, *, expected_size=None):
    info = path.lstat()
    if expected_size is not None and (not stat.S_ISREG(info.st_mode) or info.st_size != expected_size):
        raise workflow.WorkflowError('CONCURRENT_EDIT', [label])
    if not stat.S_ISREG(info.st_mode):
        return None, None, 'not_regular_dependency_input'
    if info.st_size > MAX_INPUT_BYTES:
        return None, None, 'dependency_input_too_large'
    if info.st_size > remaining:
        return None, None, 'dependency_analysis_budget_exceeded'
    checksum, data = workflow.read_asset(path, label, info, inspect_text=True, text_limit=MAX_INPUT_BYTES)
    return checksum, data, None


def package_lock(name, fmt, content):
    if fmt == 'npm-lock':
        return npm_report(parse_json(content))
    if fmt == 'pnpm-lock':
        return pnpm_report(content)
    if fmt == 'yarn-lock':
        return yarn_report(content)
    doc = tomllib.loads(content)
    if fmt == 'pylock':
        return pylock_report(doc)
    return python_lock_report(name, doc)


def imported_report(data, name=None):
    content = data.decode('utf-8-sig')
    fmt = package_lock_format(name)
    if fmt:
        return package_lock(name, fmt, content)
    if name == 'gradle.lockfile':
        return gradle_lock_report(content)
    doc = parse_json(content)
    if isinstance(doc, dict):
        if doc.get('format') == 'yunxia-gradle-resolution':
            return gradle_report(doc)
        if 'bomFormat' in doc or 'spdxVersion' in doc:
            return sbom_report(doc)
        if 'packages' in doc and 'workspace_members' in doc:
            return metadata_report(doc)
    if name == 'Package.resolved':
        return swift_report(doc)
    if isinstance(doc, dict) and 'pip_version' in doc and 'install' in doc:
        return pip_report(doc)
    if is_swift_graph(doc):
        return swift_graph_report(doc)
    return incomplete('unknown-json', 'unsupported_dependency_report')


def annotate_npm_selection(files):
    by_directory = defaultdict(list)
    shrinkwrap_dirs = set()
    for path, source in files:
        try:
            directory = path.parent.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if path.name == 'npm-shrinkwrap.json':
            shrinkwrap_dirs.add(directory)
            source['npm_cli_selection'] = 'npm_11_reads_shrinkwrap_npm_12_ignores_it'
        else:
            by_directory[directory].append(source)
    for directory in shrinkwrap_dirs:
        for source in by_directory[directory]:
            source['npm_cli_selection'] = 'npm_11_prefers_sibling_shrinkwrap_npm_12_reads_package_lock'


def analyze(root, snapshot, inputs=(), *, cargo_target=None, cargo_features=None):
    """Analyze only scanned project manifests plus explicitly supplied external reports."""
    with_context = cargo_target is not None or cargo_features is not None
    if with_context:
        if (len(inputs) != 1
                or (cargo_target is not None and not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', cargo_target))
                or (cargo_features is not None and not re.fullmatch(r'[\w.,/= +-]{1,256}', cargo_features))):
            raise workflow.WorkflowError('CARGO_EXPORT_CONTEXT_INVALID')
    hints = defaultdict(list)
    for hint in snapshot['dependencies']:
        hints[hint['manifest']].append({k: v for k, v in hint.items() if k != 'manifest'})
    issues = defaultdict(list)
    for issue in snapshot['coverage_issues']:
        issues[issue['path']].append({'reason': issue['reason']})

    reports = {}
    cargo_documents = {}
    remaining = MAX_ANALYSIS_BYTES
    for rel, entry in sorted(snapshot['files'].items()):
        name = Path(rel).name
        fmt = static_format(name)
        if fmt is None:
            if entry['kind'] != 'dependency-manifest':
                continue
            reports[rel] = {'format': name, 'components': hints[rel], 'relationships': [],
                            'graph_evidence': 'not_provided', 'issues': issues[rel]}
            continue
        try:
            checksum, data, reason = read_input(workflow.local(root, rel), rel, remaining,
                                               expected_size=entry['size'])
            if reason:
                reports[rel] = incomplete(fmt, reason)
                continue
            if checksum != entry['sha256']:
                raise workflow.WorkflowError('CONCURRENT_EDIT', [rel])
            remaining -= len(data)
            content = data.decode('utf-8-sig')
            if name not in OTHER_STATIC_FORMATS:
                reports[rel] = package_lock(name, fmt, content)
            elif name == 'Package.resolved':
                reports[rel] = swift_report(parse_json(content))
            elif name == 'gradle.lockfile':
                reports[rel] = gradle_lock_report(content)
            else:
                cargo_documents[rel] = tomllib.loads(content)
        except FileNotFoundError:
            raise workflow.WorkflowError('CONCURRENT_EDIT', [rel]) from None
        except (ValueError, RecursionError):
            reports[rel] = incomplete(fmt, 'invalid_dependency_manifest')

    reports.update(static_reports(cargo_documents))
    sources = [dict(reports[path], path=path, sha256=snapshot['files'][path]['sha256'],
                    input_kind='project_file') for path in sorted(reports)]
    # Imports expose only their basename. Keep actual directories private for lock selection.
    npm_files = [(root / s['path'], s) for s in sources if s['format'] == 'npm-lock']
    for index, path in enumerate(inputs, start=1):
        path = Path(path)
        expected_format = package_lock_format(path.name) or 'unknown-json'
        checksum = None
        read_issue = None
        try:
            checksum, data, read_issue = read_input(path, path.name, remaining)
            if read_issue:
                source = incomplete(expected_format, read_issue)
            else:
                remaining -= len(data)
                source = imported_report(data, path.name)
        except OSError:
            source = incomplete(expected_format, 'dependency_input_unreadable')
        except workflow.WorkflowError as error:
            if error.code != 'CONCURRENT_EDIT':
                raise
            source = incomplete(expected_format, 'dependency_input_changed')
        except (ValueError, RecursionError):
            reason = 'invalid_dependency_manifest' if expected_format != 'unknown-json' else 'invalid_dependency_report'
            source = incomplete(expected_format, reason)
        if with_context and source['format'] == 'cargo-metadata':
            source['declared_export_context'] = {'target': cargo_target, 'features': cargo_features}
        elif with_context and source['format'] not in ('unknown-json', 'unknown'):
            raise workflow.WorkflowError('CARGO_EXPORT_CONTEXT_INVALID', [path.name])
        imported = dict(source, path=path.name, sha256=checksum, input_index=index, input_kind='import')
        sources.append(imported)
        if expected_format == 'npm-lock' and (checksum is not None or read_issue in (
                'dependency_input_too_large', 'dependency_analysis_budget_exceeded')):
            npm_files.append((path, imported))
    annotate_npm_selection(npm_files)
    return {'report_version': 1, 'unit': workflow.UNIT, 'sources': sources,
            'legal_assessment': 'not_performed'}


def scan_observations(snapshot, report):
    """Expose current static evidence without modifying the snapshot used by verify."""
    static = {s['path']: s for s in report['sources']
              if s['input_kind'] == 'project_file' and static_format(Path(s['path']).name) is not None}
    # Supported npm layouts now carry their graph. Keep legacy metadata hints for an
    # unrecognized layout, with its explicit coverage issue, until a graph can be read.
    replaced = {path for path, source in static.items()
                if source['format'] == 'npm-lock' and 'format_version' in source}
    hints = []
    for hint in snapshot['dependencies']:
        path = hint['manifest']
        if path in replaced:
            continue
        selection = static.get(path, {}).get('npm_cli_selection')
        hints.append(dict(hint, npm_cli_selection=selection) if selection else hint)
    coverage = [i for i in snapshot['coverage_issues'] if i['path'] not in static]
    for path, source in static.items():
        for component in source['components']:
            if component.get('role') in ('project', 'importer', 'workspace', 'package_metadata'):
                continue
            hint = {'manifest': path, 'name': component['name'],
                    'version_hint': component.get('version') or component.get('requirement'),
                    'evidence_kind': source['evidence_kind']}
            if 'npm_cli_selection' in source:
                hint['npm_cli_selection'] = source['npm_cli_selection']
            for key in ('group', 'groups', 'identity', 'branch', 'revision', 'configurations',
                        'locator_sha256', 'source_sha256', 'os', 'cpu', 'libc', 'optional',
                        'license_hint', 'dev', 'peer', 'location_sha256',
                        'bundled_dependencies', 'conditions', 'marker', 'resolution_markers', 'group_markers', 'requires_python'):
                if key in component:
                    hint[key] = component[key]
            hints.append(hint)
        coverage.extend(dict(issue, path=path) for issue in source['issues'])
    return hints, coverage
