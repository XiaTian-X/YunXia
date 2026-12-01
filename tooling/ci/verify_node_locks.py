"""Compare three native lock generators, installed Node modules and the offline Skill.

Use --tools DIR containing pinned CLI packages installed with npm --prefix DIR.
Only the bootstrap downloads tools. Fixtures and package resolution stay on loopback.
"""
import argparse
import base64
from contextlib import contextmanager
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from threading import Thread
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tooling/fixtures/dependencies/node-locks"
ENGINE = ROOT / "tooling/yunxia.py"
REGISTRY = "http://registry.yunxia.invalid"
MANAGERS = {
    "pnpm9": ("pnpm", "pnpm", "10.33.0", "pnpm-lock.yaml", "pnpm-lock", "9.0"),
    "yarn1": ("yarn", "yarn", "1.22.22", "yarn.lock", "yarn-classic", "1"),
    "yarn8": ("@yarnpkg/cli-dist", "yarn", "4.9.4", "yarn.lock", "yarn-berry", "8"),
}


def tarball(manifest):
    data = json.dumps(manifest, sort_keys=True).encode()
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        entry = tarfile.TarInfo("package/package.json")
        entry.size = len(data)
        archive.addfile(entry, BytesIO(data))
    encoded = BytesIO()
    with gzip.GzipFile(fileobj=encoded, mode="wb", compresslevel=9, mtime=0) as stream:
        stream.write(buffer.getvalue())
    return encoded.getvalue()


@contextmanager
def fixture_registry():
    routes = {}
    for package in json.loads((FIXTURES / "registry.json").read_bytes()):
        name, version = package["name"], package["version"]
        path = f"/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
        blob = tarball(package)
        routes[path] = ("application/octet-stream", blob)
        dist = {"tarball": REGISTRY + path, "shasum": hashlib.sha1(blob).hexdigest(),
                "integrity": "sha512-" + base64.b64encode(hashlib.sha512(blob).digest()).decode()}
        metadata = {"name": name, "dist-tags": {"latest": version},
                    "versions": {version: {**package, "dist": dist}}}
        routes["/" + name] = ("application/json", json.dumps(metadata).encode())

    class Handler(BaseHTTPRequestHandler):
        def do_CONNECT(self):
            # Berry tunnels even its HTTP registry requests. Serve that request
            # on this same socket; the fixture never forwards a connection.
            if self.path != "registry.yunxia.invalid:80":
                self.send_error(403)
                return
            self.send_response_only(200)
            self.end_headers()
            self.close_connection = False

        def do_GET(self):
            target = urlsplit(self.path)
            host = target.hostname or self.headers.get("Host", "").lower().removesuffix(":80")
            item = routes.get(unquote(target.path)) if host == urlsplit(REGISTRY).hostname else None
            if item is None:
                self.send_error(404)
                return
            mime, content = item
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args):
            pass

    # A stable synthetic registry URL goes into locks. A random loopback proxy
    # serves just the known routes; no registry DNS, credentials or network required.
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


INSTALLED_TREE = """
const fs = require('node:fs');
const {createRequire} = require('node:module');
const root = require('node:path').resolve('package.json');
const packages = {}, direct = {}, edges = [];
function visit(filename, isRoot) {
    const pkg = JSON.parse(fs.readFileSync(filename, 'utf8'));
    if (!isRoot) {
        if (pkg.name in packages) {
            if (packages[pkg.name] !== pkg.version) throw Error('Unexpected second version in fixture');
            return;
        }
        packages[pkg.name] = pkg.version;
    }
    const resolve = createRequire(filename).resolve;
    for (const group of isRoot ? ['dependencies', 'devDependencies'] : ['dependencies']) {
        for (const name of Object.keys(pkg[group] || {})) {
            if (isRoot) direct[name] = group;
            else edges.push([pkg.name, name]);
            visit(resolve(name + '/package.json'), false);
        }
    }
}
visit(root, true);
console.log(JSON.stringify({packages, direct, edges: edges.sort()}));
"""


def normalized_report(directory, kind):
    _, _, _, filename, expected_format, schema = MANAGERS[kind]
    env = {**os.environ, "PATH": "", "PYTHONNOUSERSITE": "1", "PYTHONPATH": ""}
    report = json.loads(subprocess.check_output(
        [sys.executable, "-B", str(ENGINE), "project", "--root", str(directory), "dependencies"], env=env))
    source, = [s for s in report["sources"] if s["path"] == filename]
    if source["issues"] or source["format"] != expected_format or str(source.get("format_version")) != schema:
        raise AssertionError(f"{kind}: {source['format']}, version {source.get('format_version')}, {source['issues']}")
    nodes = {c["id"]: c for c in source["components"]}
    packages = {c["name"]: c["version"] for c in nodes.values() if c.get("role") != "project"}
    edges, direct = [], {}
    for edge in source["relationships"]:
        parent, child = nodes[edge["from"]], nodes[edge["to"]]
        if parent.get("role") == "project":
            direct[child["name"]] = edge["group"]
        else:
            edges.append([parent["name"], child["name"]])
    facts = {"packages": packages, "edges": sorted(edges)}
    if kind == "pnpm9":
        facts["direct"] = direct
    elif kind == "yarn8":
        # Berry records workspace root edges, merging runtime and dev declarations.
        facts["direct"] = sorted(direct)
    return facts


def native_install(kind, tools, proxy, fixed=None):
    package, binary, pinned, filename, _, _ = MANAGERS[kind]
    tool = tools / "node_modules" / package
    metadata = json.loads((tool / "package.json").read_bytes())
    if metadata["version"] != pinned:
        raise ValueError(f"Expected {package}@{pinned}, found {metadata['version']}")
    cli = ["node", str(tool / metadata["bin"][binary])]
    with tempfile.TemporaryDirectory(prefix="yunxia-lock-") as tmp:
        project = Path(tmp) / "app"
        project.mkdir()
        manifest = json.loads((FIXTURES / "project.json").read_bytes())
        manifest["packageManager"] = f"{binary}@{pinned}"
        (project / "package.json").write_text(json.dumps(manifest))
        lock = project / filename
        if fixed is not None:
            lock.write_bytes(fixed)
        # Keep every native store, application tarball and lock outside the checkout.
        env = {**os.environ, "CI": "1", "COREPACK_ENABLE_PROJECT_SPEC": "0",
               "YARN_ENABLE_TELEMETRY": "0", "XDG_CACHE_HOME": str(Path(tmp) / "xdg-cache"),
               "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "http_proxy": proxy, "https_proxy": proxy,
               "NO_PROXY": "", "no_proxy": "", "npm_config_userconfig": os.devnull}
        observed = subprocess.check_output([*cli, "--version"], cwd=project, env=env, text=True).strip()
        if observed != pinned:
            raise ValueError(f"Expected {binary} {pinned} but ran {observed}")
        if binary == "pnpm":
            (project / ".npmrc").write_text(f"registry={REGISTRY}/\nproxy={proxy}\nhttps-proxy={proxy}\n"
                                             "audit=false\nfetch-retries=0\nmanage-package-manager-versions=false\n")
            options = ["install", "--frozen-lockfile" if fixed is not None else "--no-frozen-lockfile",
                       "--ignore-scripts", "--store-dir", str(Path(tmp)/"store")]
        elif kind == "yarn1":
            options = ["install", "--ignore-scripts", "--non-interactive", "--no-progress", "--no-default-rc",
                       "--network-timeout", "5000", "--cache-folder", str(Path(tmp)/"cache"),
                       "--registry", REGISTRY + "/", "--proxy", proxy, "--https-proxy", proxy]
            if fixed is not None:
                options.append("--frozen-lockfile")
        else:
            (project / ".yarnrc.yml").write_text(
                f"npmRegistryServer: {REGISTRY}\nunsafeHttpWhitelist: [registry.yunxia.invalid]\n"
                f"httpProxy: {proxy}\nhttpsProxy: {proxy}\n"
                "enableTelemetry: false\nenableGlobalCache: false\nenableScripts: false\n"
                "enableImmutableInstalls: false\nnodeLinker: node-modules\n")
            env["YARN_GLOBAL_FOLDER"] = str(Path(tmp) / "global")
            options = ["install"]
            if fixed is not None:
                options.append("--immutable")
        subprocess.run([*cli, *options], check=True, cwd=project, env=env)
        native = json.loads(subprocess.check_output(["node", "-e", INSTALLED_TREE], cwd=project, env=env))
        result = lock.read_bytes()
        if fixed is not None and result != fixed:
            raise AssertionError(f"{kind}: native frozen install rewrote the fixture lock")
        return result, native, normalized_report(project, kind)


def verify(kind, tools, proxy, write):
    _, binary, pinned, filename, _, _ = MANAGERS[kind]
    expected = json.loads((FIXTURES / "expected.json").read_bytes())
    locked_facts = expected.copy()
    if kind == "yarn1":
        del locked_facts["direct"]  # Classic has no workspace root record.
    elif kind == "yarn8":
        locked_facts["direct"] = sorted(expected["direct"])
    fixture = FIXTURES / kind / filename
    generated, native, parsed = native_install(kind, tools, proxy)
    if native != expected or parsed != locked_facts:
        raise AssertionError(f"{kind}: regenerated lock or installed graph differs: {parsed}, {native}")
    # A semantic graph cannot detect broken tarball URLs or integrities. Reinstall
    # the checked-in lock on a fresh store with the native manager's frozen mode.
    fixed = generated if write else fixture.read_bytes()
    _, native, parsed = native_install(kind, tools, proxy, fixed)
    if native != expected or parsed != locked_facts:
        raise AssertionError(f"{kind}: fixed lock or installed graph differs: {parsed}, {native}")
    if write:
        fixture.parent.mkdir(exist_ok=True)
        fixture.write_bytes(generated)
    print(f"{kind}: verified {binary}@{pinned}, regenerated and cold-installed fixed lock")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", required=True, type=Path, help="npm --prefix path containing three exact CLIs")
    parser.add_argument("--write-fixtures", action="store_true")
    args = parser.parse_args()
    with fixture_registry() as proxy:
        for kind in MANAGERS:
            verify(kind, args.tools.resolve(), proxy, args.write_fixtures)


if __name__ == "__main__":
    main()
