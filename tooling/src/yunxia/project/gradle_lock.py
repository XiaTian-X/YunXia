"""Read Gradle's per-project dependency lock state without inferring a variant graph."""
from collections import defaultdict
import re


def gradle_lock_report(content):
    coordinates = defaultdict(set)
    empty = set()
    issues = set()
    saw_empty_marker = False
    token = re.compile(r'[\w.+~-]{1,256}')
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        coordinate, separator, tail = line.partition('=')
        configs = tail.split(',') if tail else []
        if not separator or not all(token.fullmatch(c) for c in configs):
            issues.add('invalid_gradle_lock_entry')
            continue
        if coordinate == 'empty':
            saw_empty_marker = True
            empty.update(configs)
            continue
        parts = coordinate.split(':')
        if len(parts) != 3 or not configs or not all(token.fullmatch(s) for s in parts):
            issues.add('invalid_gradle_lock_entry')
            continue
        coordinates[tuple(parts)].update(configs)

    components = []
    seen = set()
    for (group, name, version), configs in sorted(coordinates.items()):
        for config in configs:
            key = (group, name, config)
            if key in seen or config in empty:
                issues.add('conflicting_gradle_lock_state')
            seen.add(key)
        components.append({'id': f'module-{len(components) + 1}', 'group': group,
                           'name': name, 'version': version, 'configurations': sorted(configs)})
    if not coordinates and not saw_empty_marker:
        issues.add('missing_gradle_lock_state')
    empty.difference_update(config for _, _, config in seen)
    return {'format': 'gradle-lock', 'evidence_kind': 'locked', 'components': components,
            'relationships': [], 'graph_evidence': 'not_provided', 'empty_configurations': sorted(empty),
            'issues': [{'reason': reason} for reason in sorted(issues)]}
