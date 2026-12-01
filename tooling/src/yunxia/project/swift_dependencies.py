"""Read locked SwiftPM pins. Package.resolved contains no dependency edges or licenses."""
import hashlib
import re
from urllib.parse import urlsplit


def _name(value):
    return isinstance(value, str) and re.fullmatch(r'[\w-][\w.-]{0,255}', value) is not None


def _local(location):
    return location.startswith(('/', '\\\\')) or re.match(r'^[A-Za-z]:[/\\]', location) is not None


def _legacy_identity(location):
    # Older stores derive identity from the repository basename. Never report a URL,
    # its userinfo/query, or a local directory as the inferred name.
    if _local(location):
        path = location.replace('\\', '/')
    elif '://' in location:
        try:
            path = urlsplit(location).path
        except ValueError:
            return None
    else:
        path = location.partition(':')[2].partition('?')[0].partition('#')[0]
    name = path.rstrip('/').rsplit('/', 1)[-1].removesuffix('.git').lower()
    return name if _name(name) else None


def _valid_state_value(key, value):
    if not isinstance(value, str) or not 0 < len(value) <= 256:
        return False
    if key == 'version':
        return re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[\w.-]+)?(?:\+[\w.-]+)?', value) is not None
    if key == 'revision':
        return re.fullmatch(r'[0-9A-Fa-f]{1,64}', value) is not None
    # Git branch names can contain printable punctuation such as @. Reject
    # revision operators, absolute paths and characters forbidden in refs.
    if (not value.isprintable() or value.startswith('-') or value.endswith('.')
            or '..' in value or '@{' in value or any(c in value for c in ' ~^:?*[\\')):
        return False
    return all(part and not part.startswith('.') and not part.endswith('.lock') for part in value.split('/'))


def _pin_state(pin, state, schema, issue):
    if not isinstance(state, dict):
        issue('invalid_swift_pin_state')
        return
    for key in ('version', 'revision', 'branch'):
        value = state.get(key)
        if value is None:
            continue
        if _valid_state_value(key, value):
            pin[key] = value
        else:
            issue('unreadable_swift_pin_' + key)
    if 'version' in pin and 'branch' in pin:
        issue('conflicting_swift_pin_state')
    if 'revision' not in pin and (schema == 1 or 'branch' in pin or 'version' not in pin):
        issue('missing_swift_pin_revision')


def swift_report(doc):
    report = {'format': 'swift-resolved', 'evidence_kind': 'locked', 'components': [],
              'relationships': [], 'graph_evidence': 'not_provided', 'issues': []}
    schema = doc.get('version') if isinstance(doc, dict) else None
    if type(schema) is not int or schema not in (1, 2, 3):
        report['issues'].append({'reason': 'unsupported_swift_resolved_version'})
        return report
    report['format_version'] = schema
    container = doc.get('object') if schema == 1 else doc
    if not isinstance(container, dict) or not isinstance(container.get('pins'), list):
        report['issues'].append({'reason': 'invalid_swift_pins'})
        return report

    identities = set()
    for index, record in enumerate(container['pins']):
        ref = f'pin-{index + 1}'

        def issue(reason):
            report['issues'].append({'reason': reason, 'field': ref})

        if not isinstance(record, dict):
            issue('invalid_swift_pin')
            continue
        pin = {'id': ref, 'name': None}
        location = record.get('repositoryURL' if schema == 1 else 'location')
        if isinstance(location, str) and location:
            pin['source_sha256'] = hashlib.sha256(location.encode('utf-8', 'surrogatepass')).hexdigest()
        if schema == 1:
            identity = _legacy_identity(location) if isinstance(location, str) and location else None
            display = record.get('package')
            if _name(display):
                pin['name'] = display
            if isinstance(location, str) and location:
                pin['source_kind'] = 'localSourceControl' if _local(location) else 'remoteSourceControl'
        else:
            identity = record.get('identity')
            kind = record.get('kind')
            if kind in ('localSourceControl', 'remoteSourceControl', 'registry'):
                pin['source_kind'] = kind
            else:
                issue('unknown_swift_pin_kind')
        if not isinstance(location, str) or (not location and pin.get('source_kind') != 'registry'):
            issue('missing_swift_pin_location')
        if _name(identity):
            normalized = identity.lower()
            pin.update(identity=normalized, name=pin['name'] or normalized)
            if normalized in identities:
                issue('duplicate_swift_pin_identity')
            identities.add(normalized)
        else:
            issue('missing_or_unreadable_swift_identity')
        _pin_state(pin, record.get('state'), schema, issue)
        report['components'].append(pin)
    return report
