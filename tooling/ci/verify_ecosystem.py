"""Regenerate owned dependency fixtures in a temporary directory with the named ecosystem tool."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tooling/fixtures/dependencies"
ENGINE = ROOT / "tooling/yunxia.py"


def dependency_sources(project):
    # Both the static test and the live comparison require the Skill itself to work without native tools.
    command = [sys.executable, "-B", str(ENGINE), "project", "--root", str(project), "dependencies"]
    raw = subprocess.check_output(command, env={**os.environ, "PATH": "", "PYTHONPATH": "", "PYTHONNOUSERSITE": "1"})
    sources = json.loads(raw)["sources"]
    for source in sources:
        if source["issues"]:
            raise AssertionError(f"{source['path']}: {source['issues']}")
    return {source["path"]: source for source in sources}


def normalized_facts(ecosystem, project):
    sources = dependency_sources(project)
    if ecosystem == "rust":
        lock = sources["Cargo.lock"]
        names = {c["id"]: c["name"] for c in lock["components"]}
        manifest = sources["Cargo.toml"]
        declared = {c["id"]: c["name"] for c in manifest["components"]}
        return {
            "packages": {c["name"]: c["version"] for c in lock["components"]},
            "edges": sorted([names[e["from"]], names[e["to"]]] for e in lock["relationships"]),
            "declarations": sorted([e["alias"], declared[e["to"]], e["group"]] for e in manifest["relationships"]),
        }
    if ecosystem == "node":
        return {
            "packages": {c["name"].removeprefix("node_modules/"): c["version_hint"]
                         for c in sources["package-lock.json"]["components"]},
            "declarations": {c["name"]: c["group"] for c in sources["package.json"]["components"]},
        }
    return {
        "project_requirements": sorted(c["requirement_hint"] for c in sources["pyproject.toml"]["components"]),
        "requirements_txt": sorted(c["requirement_hint"] for c in sources["requirements.txt"]["components"]),
    }


def rust(project):
    (project / "Cargo.lock").unlink()
    subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=project, check=True)
    document = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--offline"], cwd=project))
    packages = {p["id"]: p for p in document["packages"]}
    root = packages[document["resolve"]["root"]]
    return {
        "packages": {p["name"]: p["version"] for p in packages.values()},
        "edges": sorted([packages[n["id"]]["name"], packages[d["pkg"]]["name"]]
                        for n in document["resolve"]["nodes"] for d in n["deps"]),
        "declarations": sorted([d["rename"] or d["name"], d["name"], d["kind"] or "normal"]
                               for d in root["dependencies"]),
    }


def node(project):
    # Pack our two authored packages locally. Nothing is fetched and package scripts never run.
    npm = ["npm", "--offline", "--ignore-scripts", "--no-audit", "--no-fund",
           "--cache", str(project.parent / "npm-cache")]
    (project / "package-lock.json").unlink()
    for package in ("helper", "checks"):
        subprocess.run([*npm, "pack", "./" + package], cwd=project, check=True)
    subprocess.run([*npm, "install", "--lockfile-version=3", "--include=dev"], cwd=project, check=True)

    def installed(option):
        tree = json.loads(subprocess.check_output([*npm, "ls", "--json", "--depth=0", option], cwd=project))
        return {k: v["version"] for k, v in tree["dependencies"].items()}

    all_packages = installed("--include=dev")
    production = installed("--omit=dev")
    return {"packages": all_packages, "declarations": {
        name: "dependencies" if name in production else "devDependencies" for name in all_packages}}


def python(project):
    wheelhouse = project.parent / "wheelhouse"
    wheelhouse.mkdir()
    write_wheel = runpy.run_path(str(project / "fixture_backend.py"))["write_wheel"]
    write_wheel(wheelhouse, "yx-fixture-leaf", "0.3.0")
    write_wheel(wheelhouse, "yx-fixture-core", "1.2.0", ["Requires-Dist: yx-fixture-leaf==0.3.0"])
    write_wheel(wheelhouse, "yx-fixture-check", "2.0.0")
    info = tomllib.loads((project / "pyproject.toml").read_text())["project"]

    def resolve(*args):
        out = project.parent / "pip-report.json"
        cmd = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir",
               "install", "--dry-run", "--no-index", "--find-links", str(wheelhouse),
               "--only-binary=:all:", "--no-build-isolation", "--ignore-installed", "--report", str(out), *args]
        subprocess.run(cmd, cwd=project, check=True)
        report = json.loads(out.read_text())
        if report["version"] != "1":
            raise ValueError("Unsupported pip install report")
        return {item["metadata"]["name"] + "==" + item["metadata"]["version"]: item["requested"]
                for item in report["install"]}

    required = resolve("-r", "requirements.txt")
    base_project = resolve(".")
    with_qa = resolve(".[qa]")
    root = info["name"] + "==" + info["version"]
    if base_project.pop(root) is not True or with_qa.pop(root) is not True:
        raise AssertionError("pip did not resolve the requested project")
    # Both base inputs in this fixture describe the same runtime installation.
    # Installing only .[qa] would also succeed if an optional requirement had
    # accidentally become mandatory in pyproject.toml.
    if base_project.keys() != required.keys() or not base_project.keys() <= with_qa.keys():
        raise AssertionError(f"pip base selection differs: {required}, {base_project}, {with_qa}")
    direct = sorted(name for name, requested in required.items() if requested)
    indirect = sorted(name for name, requested in required.items() if not requested)
    expected = json.loads((project / "expected.json").read_text())
    # Prove the wheel-only transitive package is present in both pip selections. The
    # Skill should report just the requirements declared by the project manifests.
    if indirect != expected["pip_transitive"] or not set(indirect) <= with_qa.keys():
        raise AssertionError(f"pip transitive selections differ: {required}, {with_qa}")
    return {"project_requirements": sorted(with_qa.keys() - set(indirect)), "requirements_txt": direct}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ecosystem", choices=("rust", "node", "python"))
    ecosystem = parser.parse_args().ecosystem
    native = {"rust": (["cargo", "--version"], rust), "node": (["npm", "--version"], node),
              "python": ([sys.executable, "-m", "pip", "--version"], python)}
    command, verify = native[ecosystem]
    subprocess.run(command, check=True)
    with tempfile.TemporaryDirectory(prefix="yunxia-native-") as tmp:
        project = Path(tmp) / "project"
        shutil.copytree(FIXTURES / ecosystem, project)
        expected = json.loads((project / "expected.json").read_text())["facts"]
        fixed = normalized_facts(ecosystem, project)
        actual = verify(project)
        regenerated = normalized_facts(ecosystem, project)
        for label, result in (("fixed report", fixed), ("native tool", actual), ("regenerated report", regenerated)):
            if result != expected:
                raise AssertionError(f"{ecosystem} {label}: expected {expected}, got {result}")
    print(f"{ecosystem}: fixed inputs, native resolution and offline Skill agree")


if __name__ == "__main__":
    main()
