"""Generate three lock formats with real SwiftPM, using only deterministic local Git repositories.

Run verify_swift.py for the CI comparison. --write-fixtures regenerates the portable samples
with swift-tools-version 5.5, 5.9 and 5.10. No network access or Apple SDK build is needed.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / 'tooling/fixtures/dependencies/swift'
ENGINE = ROOT / 'tooling/yunxia.py'
URL = 'https://swift-fixtures.invalid/'
LIBRARIES = ('tagged', 'branched', 'pinned')


def git(directory, env, *args):
    return subprocess.check_output(['git', '-C', str(directory), *args], env=env, text=True).strip()


def make_packages(base):
    mirrors = base / 'repos'
    mirrors.mkdir()
    env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
           'GIT_ALLOW_PROTOCOL': 'file', 'GIT_CONFIG_COUNT': '1',
           'GIT_CONFIG_KEY_0': f'url.{mirrors.as_uri()}/.insteadOf', 'GIT_CONFIG_VALUE_0': URL,
           'GIT_AUTHOR_NAME': 'Example', 'GIT_COMMITTER_NAME': 'Example',
           'GIT_AUTHOR_EMAIL': 'example@example.invalid', 'GIT_COMMITTER_EMAIL': 'example@example.invalid',
           'GIT_AUTHOR_DATE': '2000-01-01T00:00:00Z', 'GIT_COMMITTER_DATE': '2000-01-01T00:00:00Z'}
    revisions = {}
    for lib in LIBRARIES:
        directory = mirrors / lib
        source = directory / 'Sources' / lib
        source.mkdir(parents=True)
        (source/'Library.swift').write_text('public struct Library {}\n', encoding='utf-8')
        (directory/'Package.swift').write_text(
            f'// swift-tools-version:5.5\nimport PackageDescription\nlet package = Package(name: "{lib}", '
            f'products: [.library(name: "{lib}", targets: ["{lib}"])], targets: [.target(name: "{lib}")])\n',
            encoding='utf-8')
        git(directory, env, 'init', '--quiet', '--initial-branch=stable', '--object-format=sha1')
        git(directory, env, 'add', '--', 'Package.swift', 'Sources')
        git(directory, env, '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', 'Fixture library')
        revisions[lib] = git(directory, env, 'rev-parse', 'HEAD')
    git(mirrors/'tagged', env, 'tag', '1.2.3')
    return env, revisions


def resolve(base, env, tools_version, revisions, *, branch='stable'):
    root = base / ('app-' + tools_version)
    source = root / 'Sources/App'
    source.mkdir(parents=True)
    (source/'main.swift').write_text('print("example")\n', encoding='utf-8')
    specifiers = ('from: "1.2.3"', f'branch: "{branch}"', f'revision: "{revisions["pinned"]}"')
    declarations = ',\n'.join(f'.package(url: "{URL}{lib}", {spec})' for lib, spec in zip(LIBRARIES, specifiers))
    targets = ', '.join(f'.product(name: "{lib}", package: "{lib}")' for lib in LIBRARIES)
    (root/'Package.swift').write_text(
        f'// swift-tools-version:{tools_version}\nimport PackageDescription\nlet package = Package(name: "App", '
        f'dependencies: [{declarations}], targets: [.executableTarget(name: "App", dependencies: [{targets}])])\n',
        encoding='utf-8')
    subprocess.run(['swift', 'package', '--package-path', str(root), '--cache-path', str(base/'cache'),
                    '--config-path', str(base/'config'), '--security-path', str(base/'security'),
                    '--disable-dependency-cache', 'resolve'], cwd=root, env=env, check=True)
    return root/'Package.resolved'


def compare_report(lock, schema, revisions, *, branch='stable'):
    result = json.loads(subprocess.check_output([sys.executable, '-B', str(ENGINE), 'project', '--root',
                                                str(lock.parent), 'dependencies']))
    sources = [s for s in result['sources'] if s['path'] == lock.name]
    if len(sources) != 1:
        raise RuntimeError(f'Swift lock at {lock} is missing from the dependency report')
    report = sources[0]
    if (report['format'] != 'swift-resolved' or report.get('format_version') != schema
            or report['issues'] or report['relationships'] or report['graph_evidence'] != 'not_provided'):
        raise RuntimeError(f'Incorrect Swift report for v{schema}: {report}')
    pins = {pin['identity']: pin for pin in report['components']}
    expected = {lib: (commit, '1.2.3' if lib == 'tagged' else None, branch if lib == 'branched' else None)
                for lib, commit in revisions.items()}
    actual = {k: (v.get('revision'), v.get('version'), v.get('branch')) for k, v in pins.items()}
    if actual != expected or any(v['source_kind'] != 'remoteSourceControl' for v in pins.values()):
        raise RuntimeError(f'SwiftPM pins and parser disagree: {actual}')
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-fixtures', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='yunxia-swift-') as temp:
        base = Path(temp)
        subprocess.run(['swift', '--version'], cwd=base, check=True)
        env, revisions = make_packages(base)
        for schema, tools_version in enumerate(('5.5', '5.9', '5.10'), 1):
            lock = resolve(base, env, tools_version, revisions)
            if json.loads(lock.read_bytes())['version'] != schema:
                raise RuntimeError(f'SwiftPM did not produce the expected lock format {schema}')
            fixture = FIXTURES / f'v{schema}' / 'Package.resolved'
            if args.write_fixtures:
                fixture.parent.mkdir(parents=True, exist_ok=True)
                fixture.write_bytes(lock.read_bytes())
            else:
                if compare_report(lock, schema, revisions) != compare_report(fixture, schema, revisions):
                    raise RuntimeError(f'Unexpected change to Swift lock semantics for v{schema}')
            print(f'Verified SwiftPM lock v{schema} (tools {tools_version})')

        if not args.write_fixtures:
            branch = 'release/swift@6'
            git(base/'repos/branched', env, 'branch', branch)
            lock = resolve(base/'branch-case', env, '5.10', revisions, branch=branch)
            compare_report(lock, 3, revisions, branch=branch)
            print('Verified SwiftPM branch with punctuation')


if __name__ == '__main__':
    main()
