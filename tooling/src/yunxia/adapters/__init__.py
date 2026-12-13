"""Names of generated license files in adoption projects."""
from pathlib import PurePath
import re
from .scope_license import primary_license_name


BRAND_ID = 'yunxia-brand-mark-display-license'


def renderer_for(agreement_id):
    """Keep the mark-specific checks mandatory even for manually edited support rows."""
    return 'brand-mark-v1' if agreement_id == BRAND_ID else 'scope-license-v1'


def valid_alternate_name(name):
    return isinstance(name, str) and re.fullmatch(r'LICENSE\.[A-Za-z0-9][A-Za-z0-9._-]*\.(?:txt|md)', name) is not None


def matches_license_format(name, files):
    return PurePath(name).suffix == PurePath(primary_license_name(files)).suffix
