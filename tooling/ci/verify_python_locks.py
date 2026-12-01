"""Regenerate the owned Python lock samples with uv and Poetry in an isolated project."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / 'tooling/fixtures/dependencies/python-locks'
VERSIONS = {'uv': '0.12.13', 'poetry': '2.2.1'}
PACKAGES = {'app': '0.1.0', 'core': '1.1.0', 'leaf': '1.0.4', 'qa': '2.0.0', 'docs': '3.0.0'}
PREFIX = 'yx-lock-'


def project_files(root, tool):
    for key, version in PACKAGES.items():
        directory = root if key == 'app' else root / 'libs' / key
        directory.mkdir(parents=True, exist_ok=True)
        deps = {'app': ['core', 'qa', 'docs'], 'core': ['leaf']}.get(key, [])
        rel = 'libs/' if key == 'app' else '../'
        if tool == 'uv':
            data = [f'[project]\nname="{PREFIX}{key}"\nversion="{version}"\nrequires-python=">=3.11"']
            if deps:
                data.append(f'dependencies=["{PREFIX}{deps[0]}"]')
            if key == 'app':
                data += [f'[project.optional-dependencies]\ndocs=["{PREFIX}docs"]',
                         f'[dependency-groups]\nqa=["{PREFIX}qa"]']
            data.append('[tool.uv]\npackage=false')
            if deps:
                data.append('[tool.uv.sources]')
                data.extend(f'{PREFIX}{dep}={{path="{rel}{dep}"}}' for dep in deps)
        else:
            data = [f'[tool.poetry]\nname="{PREFIX}{key}"\nversion="{version}"\ndescription="Owned lock fixture"\nauthors=["Fixture"]',
                    '[tool.poetry.dependencies]\npython=">=3.11"']
            if deps:
                data.append(f'{PREFIX}{deps[0]}={{path="{rel}{deps[0]}"}}')
            if key == 'app':
                data += [f'{PREFIX}docs={{path="{rel}docs",optional=true}}',
                         f'[tool.poetry.extras]\ndocs=["{PREFIX}docs"]',
                         f'[tool.poetry.group.qa.dependencies]\n{PREFIX}qa={{path="{rel}qa"}}']
        (directory / 'pyproject.toml').write_text('\n'.join(data) + '\n', encoding='utf-8')


def invoke(cmd, root, env, *, as_json=False):
    p = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f'{cmd[0]} {cmd[1]} failed ({p.returncode}): {p.stdout}{p.stderr}')
    return json.loads(p.stdout) if as_json else p.stdout


def regenerate(tool, target, env):
    project_files(target, tool)
    if tool == 'uv':
        invoke(['uv', 'lock', '--offline', '--no-index', '--python', sys.executable], target, env)
    else:
        invoke(['poetry', '--no-plugins', '--no-interaction', 'lock'], target, env)
    return target / (tool + '.lock')


def reported(lock, env):
    out = invoke([sys.executable, '-B', str(ROOT / 'tooling/yunxia.py'), 'project', '--root',
                  str(lock.parent), 'dependencies'], lock.parent,
                 {**env, 'PATH': '', 'PYTHONPATH': '', 'PYTHONNOUSERSITE': '1'}, as_json=True)
    source, = [s for s in out['sources'] if s['path'] == lock.name]
    if source['issues'] or source['unresolved']:
        raise AssertionError(source)
    nodes = {c['id']: c for c in source['components']}
    packages = {c['name']: c['version'] for c in nodes.values()}
    if lock.name == 'uv.lock':
        edges = {(nodes[e['from']]['name'], nodes[e['to']]['name'], e['group'], e.get('group_name'))
                 for e in source['relationships']}
        return packages, edges
    edges = {(nodes[e['from']]['name'], nodes[e['to']]['name'], 'normal') for e in source['relationships']}
    groups = {group: {c['name'] for c in nodes.values() if group in c['groups']} for group in ('main', 'qa')}
    optional = {c['name'] for c in nodes.values() if c['optional']}
    if set(source['root_extras']['docs']) != optional:
        raise AssertionError(source['root_extras'])
    return packages, edges, groups, optional


def uv_facts(root, env):
    data = invoke(['uv', 'tree', '--frozen', '--offline', '--universal', '--all-groups', '--format', 'json'],
                  root, env, as_json=True)['resolution']
    packages, edges = {}, set()
    for node in data.values():
        if node['kind'] == 'workspace':
            continue
        packages[node['name']] = node['version']
        kind = node['kind']
        if kind == 'package':
            group, group_name = 'normal', None
        else:
            (key, group_name), = kind.items()
            group = {'extra': 'extra', 'group': 'dependency_group'}[key]
        for dep in node['dependencies']:
            target = data[dep['id']]
            if kind != 'package' and node['name'] == target['name']:
                continue  # uv tree represents the selected extra as an additional node for the same package.
            edges.add((node['name'], target['name'], group, group_name))
    return packages, edges


def poetry_facts(root, env):
    prefix = ['poetry', '--no-plugins', '--no-interaction', '--no-ansi']

    def show(*args):
        return invoke([*prefix, 'show', '--format', 'json', *args], root, env, as_json=True)

    packages = {p['name']: p['version'].split()[0] for p in show('--all')}
    groups = {group: {p['name'] for p in show('--only', group)} for group in ('main', 'qa')}
    edges = {(name, dep, 'normal') for name in packages for dep in show(name).get('dependencies', {})}

    def install_set(*args):
        text = invoke([*prefix, 'install', '--dry-run', '--no-root', '--only', 'main', *args], root, env)
        return {line.strip().split()[2] for line in text.splitlines()
                if line.strip().startswith('- Installing ') and '): Skipped' not in line}

    optional = install_set('--extras', 'docs') - install_set()
    return packages, edges, groups, optional


def expected(tool):
    names = {PREFIX + n: version for n, version in PACKAGES.items()}
    if tool == 'uv':
        return names, {(PREFIX + 'core', PREFIX + 'leaf', 'normal', None),
                       (PREFIX + 'app', PREFIX + 'core', 'normal', None),
                       (PREFIX + 'app', PREFIX + 'qa', 'dependency_group', 'qa'),
                       (PREFIX + 'app', PREFIX + 'docs', 'extra', 'docs')}
    edge = (PREFIX + 'core', PREFIX + 'leaf', 'normal')
    del names[PREFIX + 'app']
    return names, {edge}, {'main': {PREFIX + 'core', PREFIX + 'leaf', PREFIX + 'docs'}, 'qa': {PREFIX + 'qa'}}, {PREFIX + 'docs'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-fixtures', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='yunxia-python-locks-') as tmp:
        base = Path(tmp)
        env = {**os.environ, 'UV_CACHE_DIR': str(base / 'uv-cache'), 'UV_PYTHON_DOWNLOADS': 'never',
               'UV_OFFLINE': '1', 'UV_NO_INDEX': '1', 'POETRY_CACHE_DIR': str(base / 'poetry-cache'),
               'POETRY_CONFIG_DIR': str(base / 'config'), 'POETRY_VIRTUALENVS_IN_PROJECT': 'true',
               'POETRY_KEYRING_ENABLED': 'false', 'PIP_NO_INDEX': '1',
               'HTTPS_PROXY': 'http://127.0.0.1:1', 'HTTP_PROXY': 'http://127.0.0.1:1',
               'ALL_PROXY': 'http://127.0.0.1:1', 'NO_PROXY': ''}
        env.pop('VIRTUAL_ENV', None)
        for tool, native in (('uv', uv_facts), ('poetry', poetry_facts)):
            version = invoke([tool, '--version'], base, env).strip()
            print(version, flush=True)
            required = VERSIONS[tool]
            correct = (version.split()[:2] == ['uv', required] if tool == 'uv'
                       else version == f'Poetry (version {required})')
            if not correct:
                raise RuntimeError(f'Expected {tool} {VERSIONS[tool]}.')
            project = base / tool
            generated = regenerate(tool, project, env)
            actual = native(project, env)
            if actual != expected(tool) or actual != reported(generated, env):
                raise AssertionError(f'{tool}: native packages, dependency edges or groups differ: {actual}')
            frozen = FIXTURES / tool / generated.name
            if args.write_fixtures:
                shutil.copyfile(generated, frozen)
            if frozen.read_bytes() != generated.read_bytes() or reported(frozen, env) != actual:
                raise AssertionError(f'{tool}: native evidence differs from fixed sample')
            print(f'{tool}: regenerated lock, native dependency selection and offline fixture agree')


if __name__ == '__main__':
    main()
