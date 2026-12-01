"""Minimal PEP 517 backend for the owned offline pip fixture."""
import base64
import csv
import hashlib
import io
from pathlib import Path
import tomllib
import zipfile


def write_wheel(directory, name, version, metadata_lines=()):
    """Build a metadata-only, pure-Python wheel for pip's offline resolver in this test."""
    stem = name.replace("-", "_") + "-" + version
    path = directory / (stem + "-py3-none-any.whl")
    prefix = stem + ".dist-info/"
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    fields = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}", *metadata_lines, ""]
    with zipfile.ZipFile(path, "w") as archive:
        for filename, text in (("METADATA", "\n".join(fields)),
                               ("WHEEL", "Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n")):
            entry = prefix + filename
            data = text.encode()
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            writer.writerow((entry, "sha256=" + digest, len(data)))
            archive.writestr(entry, data)
        writer.writerow((prefix + "RECORD", "", ""))
        archive.writestr(prefix + "RECORD", record.getvalue())
    return path.name



def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    info = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    metadata = ["Requires-Dist: " + req for req in info["dependencies"]]
    for extra, requirements in info["optional-dependencies"].items():
        metadata.append("Provides-Extra: " + extra)
        metadata.extend(f'Requires-Dist: {req}; extra == "{extra}"' for req in requirements)
    return write_wheel(Path(wheel_directory), info["name"], info["version"], metadata)
