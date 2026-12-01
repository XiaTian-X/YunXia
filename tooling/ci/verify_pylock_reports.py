"""Compare standard locks and installation reports with pip on an owned wheel-only fixture."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from threading import Thread
from urllib.parse import urlsplit
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / 'tooling/fixtures/dependencies/python-reports'
PIP_VERSION = '26.2.1'
HOST = 'wheels.yunxia.invalid'
VERSIONS = {'yx-report-core': '1.1.0', 'yx-report-leaf': '0.3.0', 'yx-report-docs': '2.0.0'}
REQUIREMENTS = ['yx-report-leaf==0.3.0', 'yx-report-docs==2.0.0; extra == "docs"']


def wheels(directory):
    write = runpy.run_path(str(ROOT / 'tooling/fixtures/dependencies/python/fixture_backend.py'))['write_wheel']
    for name, version in VERSIONS.items():
        metadata = ['Provides-Extra: docs', *['Requires-Dist: ' + v for v in REQUIREMENTS]] if name == 'yx-report-core' else []
        filename = write(directory, name, version, metadata)
        path = directory / filename
        # A fixed ZIP timestamp keeps hashes comparable across machines and Python versions.
        with ZipFile(path) as old:
            files = [(key, old.read(key)) for key in old.namelist()]
        with ZipFile(path, 'w') as archive:
            for key, content in files:
                archive.writestr(ZipInfo(key, (2020, 1, 1, 0, 0, 0)), content)


@contextmanager
def wheel_proxy(directory):
    # pip sees a stable synthetic URL; the proxy only serves this test's three wheels.
    files = {p.name: p.read_bytes() for p in directory.glob('*.whl')}
    index = ''.join(f'<a href="{name}">{name}</a>\n' for name in sorted(files)).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.hostname != HOST:
                self.send_error(404)
                return
            if url.path == '/wheels/':
                data, mime = index, 'text/html'
            else:
                data, mime = files.get(url.path.removeprefix('/wheels/')), 'application/octet-stream'
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def analyzed(path):
    # Exercise the ordinary Skill import entry point without an installed packaging library.
    result = subprocess.check_output([sys.executable, '-B', str(ROOT / 'tooling/yunxia.py'), 'project',
                                      '--root', str(path.parent), 'dependencies', '--input', str(path)],
                                     env={**os.environ, 'PATH': '', 'PYTHONPATH': '', 'PYTHONNOUSERSITE': '1'})
    source = json.loads(result)['sources'][-1]
    if source['issues']:
        raise AssertionError(source['issues'])
    return source


def check_pair(lock, report, wheelhouse):
    # The wheel bytes independently determine the expected artifact checksums.
    expected = {name: hashlib.sha256((wheelhouse / (name.replace('-', '_') + '-' + ver + '-py3-none-any.whl')).read_bytes()).hexdigest()
                for name, ver in VERSIONS.items()}
    expected_urls = {name: hashlib.sha256(
        f"http://{HOST}/wheels/{name.replace('-', '_')}-{ver}-py3-none-any.whl".encode()).hexdigest()
                     for name, ver in VERSIONS.items()}
    locked, selected = analyzed(lock), analyzed(report)
    for source in (locked, selected):
        if source['relationships'] or source['graph_evidence'] != 'not_provided':
            raise AssertionError('pip records no audited package edges in these fixture outputs')
        # Each fixture selects precisely one wheel for each expected package.
        if (len(source['components']) != len(VERSIONS) or
                any(len(c['artifacts']) != 1 or c['artifacts'][0]['kind'] != 'wheel'
                    for c in source['components'])):
            raise AssertionError('Unexpected package or artifact count in the wheel-only fixture')
        versions = {c['name']: c['version'] for c in source['components']}
        hashes = {c['name']: c['artifacts'][0]['hashes']['sha256'] for c in source['components']}
        locations = {c['name']: c['artifacts'][0]['url_sha256'] for c in source['components']}
        if versions != VERSIONS or hashes != expected or locations != expected_urls:
            raise AssertionError(f'Selected versions, artifact hashes or fixture URLs differ: {versions}, {hashes}')
    core, = [c for c in selected['components'] if c['requested']]
    if (core['name'] != 'yx-report-core' or core['requested_extras'] != ['docs'] or core['is_direct']
            or [r['requirement'] for r in core['declared_requirements']] != REQUIREMENTS):
        raise AssertionError(f'pip request or declared conditional dependencies differ: {core}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-fixtures', action='store_true')
    args = parser.parse_args()
    version = subprocess.check_output([sys.executable, '-m', 'pip', '--version'], text=True).split()[1]
    if version != PIP_VERSION:
        raise RuntimeError(f'Use Python with pip=={PIP_VERSION}, found {version}')
    with tempfile.TemporaryDirectory(prefix='yx-pylock-reports-') as tmp:
        root = Path(tmp)
        wheelhouse = root / 'wheelhouse'
        wheelhouse.mkdir()
        wheels(wheelhouse)
        with wheel_proxy(wheelhouse) as proxy:
            pip = [sys.executable, '-m', 'pip', '--isolated', '--disable-pip-version-check', '--no-cache-dir',
                   '--no-input', '--proxy', proxy, '--trusted-host', HOST]
            packages = ['--no-index', '--only-binary=:all:', '--find-links', f'http://{HOST}/wheels/']
            env = {**os.environ, 'PIP_CONFIG_FILE': os.devnull, 'NO_PROXY': '', 'no_proxy': ''}
            lock, report = root / 'pylock.release.toml', root / 'pip-report.json'
            requested = 'yx-report-core[docs]==1.1.0'
            def invoke(*args):
                subprocess.run([*pip, *args], cwd=root, env=env, check=True)
            invoke('lock', *packages, '--output', lock.name, requested)
            invoke('install', *packages, '--dry-run', '--ignore-installed', '--report', report.name, requested)
            # Install the fixed lock from the synthetic server to verify its paths and hashes.
            fixed_lock = lock if args.write_fixtures else FIXTURES / lock.name
            invoke('install', *packages, '--ignore-installed', '--target', str(root / 'installed'), '-r', str(fixed_lock))
            from importlib.metadata import distributions
            installed = {d.metadata['Name']: d.version for d in distributions(path=[str(root / 'installed')])}
            if installed != VERSIONS:
                raise AssertionError(f'Unexpected frozen installation: {installed}')
        check_pair(lock, report, wheelhouse)
        if args.write_fixtures:
            for path in (lock, report):
                (FIXTURES / path.name).write_bytes(path.read_bytes())
        check_pair(FIXTURES / lock.name, FIXTURES / report.name, wheelhouse)
        print(f'pip {version}: rebuilt pylock and install report, installed fixed lock, verified selections and hashes')


if __name__ == '__main__':
    main()
