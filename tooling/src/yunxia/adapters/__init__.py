"""Names of generated license files in adoption projects."""
from pathlib import PurePath
import re
from .scope_license import primary_license_name


def valid_alternate_name(name):
    return isinstance(name, str) and re.fullmatch(r'LICENSE\.[A-Za-z0-9][A-Za-z0-9._-]*\.(?:txt|md)', name) is not None


def matches_license_format(name, files):
    return PurePath(name).suffix == PurePath(primary_license_name(files)).suffix
