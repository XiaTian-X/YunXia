"""Select native comparisons for a push or PR, including both sides of a rename."""
import json
import os
from pathlib import PurePosixPath
import subprocess
import sys


ECOSYSTEMS = ('android', 'swift', 'rust', 'python', 'node')
SCOPED = {
    'tooling/src/yunxia/project/npm_dependencies.py': ('node',),
    'tooling/tests/test_npm_locks.py': ('node',),
    'tooling/ci/verify_npm_graph.py': ('node',),
    'tooling/src/yunxia/project/pylock_dependencies.py': ('python',),
    'tooling/tests/test_pylock_locks.py': ('python',),
    'tooling/ci/verify_pylock_reports.py': ('python',),
    'tooling/src/yunxia/project/swift_graph.py': ('swift',),
    'tooling/tests/test_swift_graph.py': ('swift',),
    'tooling/tests/test_ecosystem_report_inputs.py': ('swift', 'python', 'node'),
    'tooling/src/yunxia/project/node_locks.py': ('node',),
    'tooling/src/yunxia/project/lock_yaml.py': ('node',),
    'tooling/src/yunxia/project/python_locks.py': ('python',),
    'tooling/tests/test_node_locks.py': ('node',),
    'tooling/tests/test_lock_yaml.py': ('node',),
    'tooling/tests/test_python_locks.py': ('python',),
    'tooling/tests/test_ecosystem_lock_inputs.py': ('python', 'node'),
    'tooling/ci/verify_node_locks.py': ('node',),
    'tooling/ci/verify_python_locks.py': ('python',),
    'tooling/src/yunxia/project/cargo_dependencies.py': ('rust',),
    'tooling/src/yunxia/project/gradle_dependencies.py': ('android',),
    'tooling/src/yunxia/project/gradle_lock.py': ('android',),
    'tooling/src/yunxia/project/swift_dependencies.py': ('swift',),
    'skills/yunxia/scripts/export-gradle-dependencies.gradle': ('android',),
    'tooling/tests/test_gradle_dependencies.py': ('android',),
    'tooling/tests/test_gradle_lock.py': ('android',),
    'tooling/tests/test_swift_dependencies.py': ('swift',),
    'tooling/tests/test_cargo_dependencies.py': ('rust',),
    'tooling/tests/test_ecosystem_fixtures.py': ('rust', 'python', 'node'),
    'tooling/ci/verify_android.py': ('android',),
    'tooling/ci/verify_swift.py': ('swift',),
    'tooling/ci/verify_ecosystem.py': ('rust', 'python', 'node'),
}


def select(paths):
    chosen = set()
    for path in paths:
        parts = PurePosixPath(path).parts
        if parts[:3] == ('tooling', 'fixtures', 'dependencies') and len(parts) >= 4:
            ecosystem = {'node-locks': 'node', 'npm-graph': 'node', 'python-locks': 'python',
                         'python-reports': 'python'}.get(parts[3], parts[3])
            if ecosystem not in ECOSYSTEMS:
                return list(ECOSYSTEMS)
            chosen.add(ecosystem)
        elif path in SCOPED:
            chosen.update(SCOPED[path])
        elif (path.startswith(('tooling/', 'skills/yunxia/', '.github/workflows/'))
              or path in ('Makefile', 'sources.lock.json')):
            return list(ECOSYSTEMS)
    return [name for name in ECOSYSTEMS if name in chosen]


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else ''
    # Manual runs, new branches and a replaced/unavailable base verify every lane.
    if not base or set(base) == {'0'}:
        selected = list(ECOSYSTEMS)
    else:
        cmd = ['git', 'diff', '--name-only', '--no-renames', '-z', base, 'HEAD', '--']
        result = subprocess.run(cmd, capture_output=True)
        selected = list(ECOSYSTEMS)
        if result.returncode == 0:
            selected = select(os.fsdecode(p) for p in result.stdout.split(b'\0') if p)
    print('ecosystems=' + json.dumps(selected, separators=(',', ':')))


if __name__ == '__main__':
    main()
