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


def _legacy_record_exists(root, aid, version, tag, source):
    from . import gitstore
    from .catalog import Catalog
    from .common import CatalogError, parse_json
    from .publication import _linked_checkouts

    rel = f'registry/{aid}/{version}.json'

    def matches(record):
        origin = record.get('source') if isinstance(record, dict) else None
        return (isinstance(origin, dict) and (origin.get('tag'), origin.get('commit')) == (tag, source)
                and record.get('version') == version and record.get('agreement_id') == aid
                and record.get('status') in ('candidate', 'prepared', 'released'))

    def verified(revision):
        try:
            value = parse_json(gitstore.read_blob(root, revision, rel))
            return matches(value) and matches(Catalog(root, commit=revision).select(aid, version))
        except (CatalogError, ValueError):
            return False

    # Detached peers can retain a completed operation, but an uncommitted
    # registry write is not a durable pre-policy record.
    tips = {'HEAD'}
    for peer in _linked_checkouts(root):
        tip = gitstore.run(peer, ['rev-parse', '--verify', 'HEAD^{commit}'], False)
        if tip.returncode == 0:
            tips.add(tip.stdout.decode('ascii').strip())
    history = gitstore.run(root, ['log', '--full-history', '-m', '--format=%H', '--branches', '--remotes',
                                  *sorted(tips), '--', rel])
    return any(verified(revision) for revision in dict.fromkeys(history.stdout.decode().splitlines()))


def _check_legacy_reservations(root, catalog):
    """A pre-calendar tag may be the only surviving half of a freeze or preparation."""
    from . import gitstore
    from .common import CatalogError, parse_json, segment

    registered = {entry['source']['tag'] for entry in catalog.entries}
    for agreement in catalog.agreements.values():
        aid = agreement['agreement_id']
        prefix = f'{aid}/v'
        for tag, (source, message) in gitstore.tagged_intents(root, aid).items():
            version = tag.removeprefix(prefix)
            if (tag in registered or not tag.startswith(prefix) or not segment(version)
                    or message != 'Fixed protocol version ' + tag):
                continue
            try:
                metadata = parse_json(gitstore.read_blob(root, source, f'agreements/{aid}/agreement.json'))
            except CatalogError as error:
                if error.code == 'GIT_SOURCE_UNAVAILABLE':
                    continue
                raise
            if (isinstance(metadata, dict) and metadata.get('agreement_id') == aid
                    and isinstance(metadata.get('review'), dict) and metadata['review'].get('decision') == 'approved'
                    and not _legacy_record_exists(root, aid, version, tag, source)):
                raise CatalogError('CALENDAR_UPGRADE_PENDING_VERSION', [tag, f'registry/{aid}/{version}.json'])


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
        _check_legacy_reservations(root, catalog)
        marker['versioning'] = POLICY
        atomic_write(path, json_bytes(marker), mode=path.stat().st_mode & 0o777)
    return {'repository_id': repository_id, 'versioning': POLICY, 'changed': changed}
