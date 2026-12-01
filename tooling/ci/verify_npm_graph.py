"""Verify npm lock versions 1–3 against real installs from the local fixture registry."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from verify_node_locks import ENGINE, FIXTURES as PACKAGES, REGISTRY, fixture_registry


FIXTURES = PACKAGES.parent / 'npm-graph'

# Use Node's own module lookup to determine concrete dependency locations in each install.
INSTALLED = r"""
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const root = process.cwd();
const packages = [], edges = [], seen = new Set();
const workspace = process.argv[1] === 'modern';
const canonical = filename => fs.realpathSync(filename);
function visit(file) {
    file = canonical(file);
    if (seen.has(file)) return;
    seen.add(file);
    const pkg = JSON.parse(fs.readFileSync(file));
    const cwd = path.dirname(file);
    const loc = path.relative(root, cwd).split(path.sep).join('/');
    packages.push([loc, pkg.name, pkg.version]);
    const declarations = {};
    const groups = ['peerDependencies','dependencies','optionalDependencies'];
    if (!loc || loc === 'packages/plugin') groups.push('devDependencies');
    for (const group of groups) for (const dep of Object.keys(pkg[group] || {})) declarations[dep] = group;
    if (!loc && workspace) declarations['yx-npm-plugin'] = 'workspace';
    for (const [dep, group] of Object.entries(declarations)) {
        const resolved = canonical(createRequire(file).resolve(dep + '/package.json'));
        const to = path.relative(root, path.dirname(resolved)).split(path.sep).join('/');
        edges.push([loc, to, dep, group]);
        visit(resolved);
    }
}
visit(path.join(root, 'package.json'));
console.log(JSON.stringify({packages, edges}));
"""


def lock_filename(version):
    return 'npm-shrinkwrap.json' if version == 2 else 'package-lock.json'


def project_files(root, version):
    manifest = json.loads((PACKAGES / 'project.json').read_bytes())
    manifest['dependencies']['alias-for-leaf'] = 'npm:@yx-lock-fixture/leaf@0.3.0'
    if version != 1:
        manifest['workspaces'] = ['packages/*']
        workspace = root / 'packages/plugin'
        workspace.mkdir(parents=True)
        plugin = {'name': 'yx-npm-plugin', 'version': '1.0.0', 'peerDependencies': {'@yx-lock-fixture/core': '^1.0.0'},
                  'optionalDependencies': {'@yx-lock-fixture/leaf': '0.3.0'}}
        (workspace / 'package.json').write_text(json.dumps(plugin))
    (root / 'package.json').write_text(json.dumps(manifest))


def native(version, proxy, npm_major, fixed=None):
    with tempfile.TemporaryDirectory(prefix='yunxia-npm-graph-') as tmp:
        root = Path(tmp) / 'app'
        root.mkdir()
        project_files(root, version)
        env = {**os.environ, 'npm_config_registry': REGISTRY, 'npm_config_proxy': proxy,
               'HTTP_PROXY': proxy, 'HTTPS_PROXY': proxy, 'http_proxy': proxy, 'https_proxy': proxy,
               'NO_PROXY': '', 'no_proxy': '', 'npm_config_cache': str(Path(tmp)/'cache'),
               'npm_config_userconfig': os.devnull, 'npm_config_globalconfig': str(Path(tmp)/'npmrc'),
               'npm_config_fetch_retries': '0', 'npm_config_update_notifier': 'false'}
        lock = root/'package-lock.json'
        if fixed is not None:
            if version == 2:
                # npm 11 and earlier prefer shrinkwrap; npm 12 consumes only package-lock.
                alternate = root/'npm-shrinkwrap.json'
                if npm_major < 12:
                    lock, alternate = alternate, lock
                alternate.write_text('{"name":"unrelated","lockfileVersion":3,"packages":{}}')
            lock.write_bytes(fixed)
        cmd = ['npm', 'ci' if fixed is not None else 'install', '--ignore-scripts', '--no-audit', '--no-fund',
               '--install-strategy=nested', f'--lockfile-version={version}']
        proc = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stdout + proc.stderr)
        if version == 2 and fixed is None and npm_major < 12:
            subprocess.run(['npm', 'shrinkwrap', '--lockfile-version=2'], cwd=root, env=env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            lock = root/'npm-shrinkwrap.json'
        tree = json.loads(subprocess.check_output(['node', '-e', INSTALLED, 'legacy' if version == 1 else 'modern'],
                                                  cwd=root, env=env))
        return lock.read_bytes(), tree


def reported(content, version):
    with tempfile.TemporaryDirectory() as tmp:
        lock = Path(tmp)/lock_filename(version)
        lock.write_bytes(content)
        output = subprocess.check_output([sys.executable, '-B', str(ENGINE), 'project', '--root', tmp, 'dependencies'],
                                         env={**os.environ, 'PATH': '', 'PYTHONNOUSERSITE': '1', 'PYTHONPATH': ''})
        source, = json.loads(output)['sources']
    if source['issues'] or source['format'] != 'npm-lock' or source.get('format_version') != version:
        raise AssertionError(source)
    nodes = {c['id']: c['locator_sha256'] for c in source['components']}
    packages = {(c['locator_sha256'], c['name'], c['version']) for c in source['components']}
    edges = {(nodes[e['from']], nodes[e['to']], e['alias'], e['group']) for e in source['relationships']}
    return packages, edges


def native_facts(tree, version):
    def digest(loc):
        return hashlib.sha256(loc.encode()).hexdigest()
    packages = {(digest(loc), name, ver) for loc, name, ver in tree['packages']}
    edges = {(digest(parent), digest(child), alias, 'requires' if version == 1 else group)
             for parent, child, alias, group in tree['edges'] if version != 1 or parent}
    return packages, edges


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-fixtures', action='store_true')
    args = parser.parse_args()
    npm_major = int(subprocess.check_output(['npm', '--version'], text=True).strip().split('.')[0])
    with fixture_registry() as proxy:
        for version in (1, 2, 3):
            generated, tree = native(version, proxy, npm_major)
            expected = native_facts(tree, version)
            if reported(generated, version) != expected:
                raise AssertionError(f'npm v{version}: regenerated graph disagrees with installed modules')
            target = FIXTURES/f'v{version}'/lock_filename(version)
            fixed = generated if args.write_fixtures else target.read_bytes()
            _, installed = native(version, proxy, npm_major, fixed)
            if reported(fixed, version) != native_facts(installed, version) or native_facts(installed, version) != expected:
                raise AssertionError(f'npm v{version}: fixed graph disagrees with clean installation')
            if args.write_fixtures:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(fixed)
            print(f'npm lock v{version}: verified {len(expected[0])} install locations, {len(expected[1])} dependency edges')


if __name__ == '__main__':
    main()
