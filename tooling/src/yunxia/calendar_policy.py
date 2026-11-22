"""Repository opt-in for agreement date versions. Historical catalogs keep their format."""

POLICY = 'calendar-shanghai-v1'


def validate_target(root, aid, target, commit=None):
    """An old working target may survive activation, but new targets must be dates."""
    from . import calendar_versions, gitstore
    from .common import CatalogError, parse_json, segment

    if target == 'auto':
        return
    try:
        calendar_versions.parse(target, 'release')
        return
    except CatalogError:
        pass
    if commit and segment(aid) and segment(target):
        rel = f'agreements/{aid}/agreement.json'
        # Follow only parents that carried this target continuously. The simplified
        # DAG skips unrelated commits but preserves transitions at policy adoption,
        # agreement edits, and merges. An old, superseded target cannot reappear.
        history = gitstore.run(root, ['rev-list', '--topo-order', '--simplify-merges', '--parents',
                                      commit, '--', 'repository.json', rel]).stdout.splitlines()
        reachable = {history[0].split()[0]} if history else set()
        for line in history:
            revision, *parents = line.split()
            if revision not in reachable:
                continue
            revision = revision.decode('ascii')
            try:
                previous = parse_json(gitstore.read_blob(root, revision, rel))
                if previous.get('agreement_id') != aid or previous.get('target_version') != target:
                    continue
                marker = parse_json(gitstore.read_blob(root, revision, 'repository.json'))
            except CatalogError as error:
                if error.code == 'GIT_SOURCE_UNAVAILABLE':
                    continue
                raise
            except (ValueError, AttributeError):
                raise CatalogError('REPOSITORY_HISTORY_CHANGED', [rel]) from None
            if isinstance(marker, dict) and 'versioning' not in marker:
                return
            if isinstance(marker, dict) and marker.get('versioning') == POLICY:
                reachable.update(parents)
    raise CatalogError('INVALID_CALENDAR_VERSION', [str(target)])


def enabled(root):
    from .catalog import require_repository
    return require_repository(root).get('versioning') == POLICY


def enable(root, repository_id):
    from .catalog import Catalog, require_repository
    from .common import CatalogError, atomic_write, json_bytes, safe_path

    marker = require_repository(root)
    if marker['repository_id'] != repository_id:
        raise CatalogError('REPOSITORY_ID_MISMATCH', ['repository.json'])
    # Prove the resulting catalog is usable before persisting the one-way change.
    catalog = Catalog(root, validate_calendar_upgrade=True)
    path = safe_path(root, 'repository.json')
    if catalog.repository != marker or path.read_bytes() != catalog.inputs.get('repository.json'):
        raise CatalogError('REPOSITORY_IDENTITY_CHANGED', ['repository.json'])
    changed = 'versioning' not in marker
    if changed:
        marker['versioning'] = POLICY
        atomic_write(path, json_bytes(marker), mode=path.stat().st_mode & 0o777)
    return {'repository_id': repository_id, 'versioning': POLICY, 'changed': changed}
