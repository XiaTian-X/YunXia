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
from .python_locks import python_lock_report
from .sbom_dependencies import sbom_report
from .swift_dependencies import swift_report


MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_ANALYSIS_BYTES = 64 * 1024 * 1024
PACKAGE_LOCK_FORMATS = {'pnpm-lock.yaml': 'pnpm-lock', 'yarn.lock': 'yarn-lock',
                        'uv.lock': 'uv-lock', 'poetry.lock': 'poetry-lock'}
STATIC_FORMATS = {'Cargo.toml': 'cargo-manifest', 'Cargo.lock': 'cargo-lock',
                  **workflow.REPORT_LOCK_FORMATS, **PACKAGE_LOCK_FORMATS}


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


def package_lock(name, content):
    if name == 'pnpm-lock.yaml':
        return pnpm_report(content)
    if name == 'yarn.lock':
        return yarn_report(content)
    try:
        return python_lock_report(name, tomllib.loads(content))
    except (ValueError, RecursionError):
        return incomplete(PACKAGE_LOCK_FORMATS[name], 'invalid_dependency_manifest')


def imported_report(data, name=None):
    content = data.decode('utf-8-sig')
    if name in PACKAGE_LOCK_FORMATS:
        return package_lock(name, content)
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
    return incomplete('unknown-json', 'unsupported_dependency_report')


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
        fmt = STATIC_FORMATS.get(name)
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
            if name in PACKAGE_LOCK_FORMATS:
                reports[rel] = package_lock(name, content)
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
    for index, path in enumerate(inputs, start=1):
        path = Path(path)
        expected_format = PACKAGE_LOCK_FORMATS.get(path.name, 'unknown-json')
        checksum = None
        try:
            checksum, data, reason = read_input(path, path.name, remaining)
            if reason:
                source = incomplete(expected_format, reason)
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
            reason = 'invalid_dependency_manifest' if path.name in PACKAGE_LOCK_FORMATS else 'invalid_dependency_report'
            source = incomplete(expected_format, reason)
        if with_context and source['format'] == 'cargo-metadata':
            source['declared_export_context'] = {'target': cargo_target, 'features': cargo_features}
        elif with_context and source['format'] not in ('unknown-json', 'unknown'):
            raise workflow.WorkflowError('CARGO_EXPORT_CONTEXT_INVALID', [path.name])
        sources.append(dict(source, path=path.name, sha256=checksum, input_index=index, input_kind='import'))
    return {'report_version': 1, 'unit': workflow.UNIT, 'sources': sources,
            'legal_assessment': 'not_performed'}


def scan_observations(snapshot, report):
    """Expose current static evidence without modifying the snapshot used by verify."""
    static = {s['path']: s for s in report['sources']
              if s['input_kind'] == 'project_file' and Path(s['path']).name in STATIC_FORMATS}
    hints = list(snapshot['dependencies'])
    coverage = [i for i in snapshot['coverage_issues'] if i['path'] not in static]
    for path, source in static.items():
        for component in source['components']:
            if component.get('role') in ('project', 'importer', 'workspace', 'package_metadata'):
                continue
            hint = {'manifest': path, 'name': component['name'],
                    'version_hint': component.get('version') or component.get('requirement'),
                    'evidence_kind': source['evidence_kind']}
            for key in ('group', 'groups', 'identity', 'branch', 'revision', 'configurations',
                        'locator_sha256', 'source_sha256', 'os', 'cpu', 'libc', 'optional',
                        'bundled_dependencies', 'conditions', 'marker', 'resolution_markers', 'group_markers', 'requires_python'):
                if key in component:
                    hint[key] = component[key]
            hints.append(hint)
        coverage.extend(dict(issue, path=path) for issue in source['issues'])
    return hints, coverage
