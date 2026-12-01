"""Compare an actual AGP flavored release graph with the checked-in offline evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'tooling/fixtures/dependencies/android'
EXPORTER = ROOT / 'skills/yunxia/scripts/export-gradle-dependencies.gradle'
ENGINE = ROOT / 'tooling/yunxia.py'


def graph(source):
    """Ignore input-local node IDs and order, but keep variant identity and edge kinds."""
    nodes = {c['id']: (c.get('project'), c.get('group'), c['name'], c.get('version'))
             for c in source['components']}
    edges = {(nodes[e['from']], e['kind'], nodes[e['to']])
             for e in source['relationships'] + source['constraints']}
    return source['android'], nodes[source['root']], set(nodes.values()), edges


def read_report(root, path, expected_issues=()):
    cmd = [sys.executable, '-B', str(ENGINE), 'project', '--root', str(root), 'dependencies',
           '--input', str(path)]
    output = json.loads(subprocess.check_output(cmd))
    source, = [s for s in output['sources'] if s['input_kind'] == 'import']
    if {i['reason'] for i in source['issues']} != set(expected_issues):
        raise ValueError(f"Unexpected coverage issues: {source['issues']}")
    return source


def read_lock(directory):
    cmd = [sys.executable, '-B', str(ENGINE), 'project', '--root', str(directory), 'dependencies']
    sources = json.loads(subprocess.check_output(cmd))['sources']
    lock, = [s for s in sources if s['path'] == 'gradle.lockfile']
    assert lock['format'] == 'gradle-lock' and not lock['issues'] and not lock['relationships']
    return {(c['group'], c['name'], c['version'], tuple(c['configurations'])) for c in lock['components']}


def main():
    gradle = shutil.which('gradle')
    if gradle is None:
        raise SystemExit('The Android live job requires Gradle 8.13 on PATH.')
    with tempfile.TemporaryDirectory(prefix='yunxia-agp-') as tmp:
        directory = Path(tmp)
        project = directory / 'project'
        shutil.copytree(FIXTURE, project)
        for module in ('shipping', 'debugOnly', 'community'):
            (project / module).mkdir()
        for location in ('repo/org/example/codec/1.0/codec-1.0.jar', 'shipping/local-only.jar'):
            with ZipFile(project / location, 'w') as jar:
                jar.writestr('META-INF/MANIFEST.MF', 'Manifest-Version: 1.0\r\n\r\n')

        args = [gradle, '--console=plain', '--no-configuration-cache', '-I', str(EXPORTER)]
        if os.environ.get('YUNXIA_GRADLE_OFFLINE') == '1':
            args.append('--offline')
        read_root = directory / 'report-consumer'
        read_root.mkdir()
        frozen = read_report(read_root, FIXTURE / 'report.json')
        for variant, projects in [('storeRelease', {':app', ':shipping'}),
                                  ('communityRelease', {':app', ':community', ':shipping'}),
                                  ('storeDebug', {':app', ':debugOnly'})]:
            path = directory / (variant + '.json')
            configuration = variant + 'RuntimeClasspath'
            cmd = args + [':app:yunxiaExportAndroidResolution', '-PyunxiaVariant=' + variant,
                          '-PyunxiaOutput=' + str(path), ':app:dependencies', '--configuration', configuration,
                          '--write-locks']
            build = subprocess.run(cmd, cwd=project, capture_output=True, text=True)
            if build.returncode:
                raise SystemExit(build.stdout + build.stderr)
            source = read_report(read_root, path)
            assert {n['project'] for n in source['components'] if n['kind'] == 'project'} == projects
            assert source['android']['configuration'] == configuration
            assert source['gradle_version'] == '8.13' and source['android_plugin_version'] == '8.11.1'
            for name in (':shipping', ':debugOnly', ':community'):
                assert ('project ' + name in build.stdout) == (name in projects), build.stdout
            assert ('org.example:codec:1.0' in build.stdout) == (':shipping' in projects), build.stdout
            if variant == 'storeRelease':
                assert graph(source) == graph(frozen), 'AGP release graph differs from frozen evidence'
                assert read_lock(project / 'app') == read_lock(FIXTURE / 'locked') == {
                    ('org.example', 'codec', '1.0', (configuration,))}
            print(f"{variant}: {configuration}, {len(source['components'])} selected nodes")
        # Only releaseImplementation includes :shipping, which contributes a local
        # JAR absent from Gradle's component graph. The report must expose the gap.
        for variant, expected in [('storeRelease', ['file_dependencies_not_in_resolution_graph']),
                                  ('storeDebug', [])]:
            path = directory / (variant + '-with-jar.json')
            cmd = args + [':app:yunxiaExportAndroidResolution', '-PfixtureLocalJar',
                          '-PyunxiaVariant=' + variant, '-PyunxiaOutput=' + str(path)]
            subprocess.run(cmd, cwd=project, check=True, stdout=subprocess.DEVNULL)
            read_report(read_root, path, expected)
            assert 'local-only.jar' not in path.read_text()
        unknown = directory / 'unknown.json'
        cmd = args + [':app:yunxiaExportAndroidResolution', '-PyunxiaVariant=imaginaryRelease',
                      '-PyunxiaOutput=' + str(unknown)]
        failure = subprocess.run(cmd, cwd=project, capture_output=True, text=True)
        assert failure.returncode and 'Unknown Android main variant' in failure.stderr and not unknown.exists()


if __name__ == '__main__':
    main()
