"""Read-only dependency evidence. Adoption snapshots keep their original schema."""
from collections import defaultdict
from pathlib import Path
import re
import stat
import tomllib

from ..common import parse_json
from . import workflow
from .cargo_dependencies import metadata_report, static_reports
from .sbom_dependencies import sbom_report


MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_ANALYSIS_BYTES = 64 * 1024 * 1024
CARGO_FILES = {'Cargo.toml': 'cargo-manifest', 'Cargo.lock': 'cargo-lock'}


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


def imported_report(data):
    doc = parse_json(data.decode('utf-8-sig'))
    if isinstance(doc, dict):
        if 'bomFormat' in doc or 'spdxVersion' in doc:
            return sbom_report(doc)
        if 'packages' in doc and 'workspace_members' in doc:
            return metadata_report(doc)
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
    documents = {}
    remaining = MAX_ANALYSIS_BYTES
    for rel, entry in sorted(snapshot['files'].items()):
        if entry['kind'] != 'dependency-manifest':
            continue
        name = Path(rel).name
        if name not in CARGO_FILES:
            reports[rel] = {'format': name, 'components': hints[rel], 'relationships': [],
                            'graph_evidence': 'not_provided', 'issues': issues[rel]}
            continue
        fmt = CARGO_FILES[name]
        try:
            checksum, data, reason = read_input(workflow.local(root, rel), rel, remaining,
                                               expected_size=entry['size'])
            if reason:
                reports[rel] = incomplete(fmt, reason)
                continue
            if checksum != entry['sha256']:
                raise workflow.WorkflowError('CONCURRENT_EDIT', [rel])
            remaining -= len(data)
            documents[rel] = tomllib.loads(data.decode('utf-8-sig'))
        except FileNotFoundError:
            raise workflow.WorkflowError('CONCURRENT_EDIT', [rel]) from None
        except (ValueError, RecursionError):
            reports[rel] = incomplete(fmt, 'invalid_dependency_manifest')

    reports.update(static_reports(documents))
    sources = [dict(reports[path], path=path, sha256=snapshot['files'][path]['sha256'],
                    input_kind='project_file') for path in sorted(reports)]
    for index, path in enumerate(inputs, start=1):
        path = Path(path)
        checksum = None
        try:
            checksum, data, reason = read_input(path, path.name, remaining)
            if reason:
                source = incomplete('unknown-json', reason)
            else:
                remaining -= len(data)
                source = imported_report(data)
        except OSError:
            source = incomplete('unknown-json', 'dependency_input_unreadable')
        except workflow.WorkflowError as error:
            if error.code != 'CONCURRENT_EDIT':
                raise
            source = incomplete('unknown-json', 'dependency_input_changed')
        except (ValueError, RecursionError):
            source = incomplete('unknown-json', 'invalid_dependency_report')
        if with_context and source['format'] == 'cargo-metadata':
            source['declared_export_context'] = {'target': cargo_target, 'features': cargo_features}
        elif with_context and source['format'] in ('cyclonedx', 'spdx'):
            raise workflow.WorkflowError('CARGO_EXPORT_CONTEXT_INVALID', [path.name])
        sources.append(dict(source, path=path.name, sha256=checksum, input_index=index, input_kind='import'))
    return {'report_version': 1, 'unit': workflow.UNIT, 'sources': sources,
            'legal_assessment': 'not_performed'}


def scan_observations(snapshot, report):
    """Expose current Cargo evidence without modifying the snapshot used by verify."""
    cargo = {s['path']: s for s in report['sources'] if s['format'] in CARGO_FILES.values()}
    hints = list(snapshot['dependencies'])
    coverage = [i for i in snapshot['coverage_issues'] if i['path'] not in cargo]
    for path, source in cargo.items():
        for component in source['components']:
            if component.get('role') == 'project':
                continue
            hints.append({'manifest': path, 'name': component['name'],
                          'version_hint': component.get('version') or component.get('requirement'),
                          'evidence_kind': source['evidence_kind']})
        coverage.extend(dict(issue, path=path) for issue in source['issues'])
    return hints, coverage
