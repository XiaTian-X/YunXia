"""Compare SwiftPM locks and its exported dependency graph using local test packages.

Run verify_swift.py for the CI comparison. --write-fixtures regenerates the portable samples
with swift-tools-version 5.5, 5.9 and 5.10, plus a diamond-shaped package graph.
"""
import argparse
import hashlib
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


def verify_graph(base, env, *, write):
    # Two local packages both use the tagged library; one also uses a branch.
    # The independent expected graph follows these manifests.
    for name in ('left', 'right', 'app'):
        path = base / 'graph' / name
        src = path / 'Sources' / name
        src.mkdir(parents=True)
        (src/'Library.swift').write_text('public struct Library {}\n', encoding='utf-8')
        if name == 'app':
            names = ['left', 'right']
            declarations = [f'.package(path: "../{lib}")' for lib in names]
        else:
            names = ['tagged']
            declarations = [f'.package(url: "{URL}tagged", from: "1.2.3")']
            if name == 'right':
                names.append('branched')
                declarations.append(f'.package(url: "{URL}branched", branch: "stable")')
        products = ', '.join(f'.product(name: "{lib}", package: "{lib}")' for lib in names)
        (path/'Package.swift').write_text(
            f'// swift-tools-version:5.10\nimport PackageDescription\n'
            f'let package = Package(name: "{name}", products: [.library(name: "{name}", targets: ["{name}"])], '
            f'dependencies: [{", ".join(declarations)}], targets: [.target(name: "{name}", '
            f'dependencies: [{products}])])\n', encoding='utf-8')

    app = base/'graph/app'
    output = base/'graph.json'
    subprocess.run(['swift', 'package', '--package-path', str(app), '--cache-path', str(base/'cache'),
                    '--config-path', str(base/'config'), '--security-path', str(base/'security'),
                    '--disable-dependency-cache', 'show-dependencies', '--format', 'json',
                    '--output-path', str(output)], env=env, check=True)
    fixture = FIXTURES/'graph/show-dependencies.json'
    if write:
        raw = json.loads(output.read_bytes())

        def portable(node):
            for field in ('path', 'url'):
                location = Path(node[field])
                if location.is_absolute():
                    node[field] = '/fixture/' + location.resolve().relative_to(base.resolve()).as_posix()
            for child in node['dependencies']:
                portable(child)

        portable(raw)
        fixture.parent.mkdir(exist_ok=True)
        fixture.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    expected_edges = {('app', 'left'), ('app', 'right'), ('left', 'tagged'),
                      ('right', 'tagged'), ('right', 'branched')}
    expected_versions = {'app': None, 'left': None, 'right': None, 'tagged': '1.2.3', 'branched': None}
    project = base / 'empty'
    project.mkdir()

    def import_graph(imported):
        args = [sys.executable, '-B', str(ENGINE), 'project', '--root', str(project),
                'dependencies', '--input', str(imported)]
        report, = json.loads(subprocess.check_output(args, env={**env, 'PATH': ''}))['sources']
        if report['format'] != 'swift-dependency-graph' or report['issues']:
            raise RuntimeError(f'Invalid SwiftPM dependency graph report: {report}')
        return report

    for imported in (output, fixture):
        report = import_graph(imported)
        lookup = {node['id']: node['identity'] for node in report['components']}
        versions = {node['identity']: node.get('version') for node in report['components']}
        # The three local sources move with the temporary project; remote package
        # origins must remain the declared ones when the same versions are present elsewhere.
        prefix = Path('/fixture') if imported == fixture else base.resolve()
        for node in report['components']:
            identity = node['identity']
            url = URL + identity if identity in ('tagged', 'branched') else str(prefix/'graph'/identity)
            if node['name'] != identity or node['source_sha256'] != hashlib.sha256(url.encode()).hexdigest():
                raise RuntimeError(f'SwiftPM package source or display name differs for {identity}')
        edges = {(lookup[e['from']], lookup[e['to']]) for e in report['relationships']}
        if (lookup.get(report['root']) != 'app' or versions != expected_versions or edges != expected_edges
                or len(lookup) != len(versions) or len(edges) != len(report['relationships'])):
            raise RuntimeError(f'SwiftPM graph and fixture declarations disagree: {versions}, {edges}')
    # Local identity uses the directory basename even if the manifest's display name differs.
    local = base / 'App Demo+'
    local.mkdir()
    (local/'Package.swift').write_text('// swift-tools-version:5.10\nimport PackageDescription\n'
                                       'let package = Package(name: "Application ++")\n', encoding='utf-8')
    output = base/'local.json'
    subprocess.run(['swift', 'package', '--package-path', str(local), '--cache-path', str(base/'cache'),
                    '--config-path', str(base/'config'), '--security-path', str(base/'security'),
                    'show-dependencies', '--format', 'json', '--output-path', str(output)], env=env, check=True)
    root, = import_graph(output)['components']
    if (root.get('role'), root.get('identity'), root.get('name')) != ('project', 'app demo+', 'Application ++'):
        raise RuntimeError(f'Incorrect local SwiftPM package identity or display name: {root}')
    print('Verified native SwiftPM package graph, local identities, diamond edges and fixed offline sample')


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

        verify_graph(base, env, write=args.write_fixtures)
        if not args.write_fixtures:
            branch = 'release/swift@6'
            git(base/'repos/branched', env, 'branch', branch)
            lock = resolve(base/'branch-case', env, '5.10', revisions, branch=branch)
            compare_report(lock, 3, revisions, branch=branch)
            print('Verified SwiftPM branch with punctuation')


if __name__ == '__main__':
    main()
