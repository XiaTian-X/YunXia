"""Check declared version choices against the verified, offline protocol catalog."""
from copy import deepcopy
from html import escape
import unicodedata

from .. import calendar_versions
from ..catalog import reference, validate_reference
from ..common import CatalogError, sha256


OFFICIAL_REPOSITORY = 'XiaTian-X/YunXia-Agreements'
# Both protocols introduced the option in this release. Earlier grants stay fixed.
FOLLOW_FROM = {'yunxia-license': '2026.12.12', 'yunxia-brand-mark-display-license': '2026.12.12'}


def validate_shape(choice):
    """State validation must not depend on today's catalog or withdrawal status."""
    if (not isinstance(choice, dict) or set(choice) != {'policy', 'base', 'statement'}
            or choice['policy'] not in ('fixed', 'follow')):
        raise CatalogError('VERSION_CHOICE_FORMAT')
    validate_reference(choice['base'])
    statement = choice['statement']
    if (not isinstance(statement, str)
            or any(unicodedata.category(c) in ('Cc', 'Cs') and c not in '\n\r\t' for c in statement)):
        raise CatalogError('VERSION_CHOICE_STATEMENT_REQUIRED')
    visible = ''.join(c for c in statement if not c.isspace() and unicodedata.category(c) != 'Cf')
    if visible.casefold() in ('', 'latest', '最新', '最新版', '最新版本'):
        raise CatalogError('VERSION_CHOICE_STATEMENT_REQUIRED')


def _evidence(entry):
    """Catalog already verifies frozen objects, tags, reviews and publication assets."""
    if entry['status'] != 'released':
        raise CatalogError('VERSION_CHOICE_RELEASE_REQUIRED')
    publication = entry.get('publication')
    if not isinstance(publication, dict) or publication.get('state') != 'published':
        raise CatalogError('VERSION_CHOICE_RELEASE_REQUIRED')
    receipt = publication.get('receipt')
    if (not isinstance(receipt, dict) or not receipt.get('tag_commit')
            or receipt['tag_commit'] != entry['source']['commit']
            or not receipt.get('assets') or receipt['assets'] != publication.get('assets')):
        raise CatalogError('VERSION_CHOICE_RECEIPT_REQUIRED')
    tag = f"{entry['agreement_id']}/v{entry['version']}"
    if (publication.get('method') != 'github-release' or publication.get('channel') != OFFICIAL_REPOSITORY
            or receipt.get('url') != f'https://github.com/{OFFICIAL_REPOSITORY}/releases/tag/{tag}'):
        raise CatalogError('VERSION_CHOICE_OFFICIAL_RELEASE_REQUIRED')
    if sha256(entry['_text']) != entry['sha256']:
        raise CatalogError('AGREEMENT_TEXT_HASH_MISMATCH')
    delivered = calendar_versions.instant(receipt.get('delivered_at'), code='VERSION_CHOICE_RECEIPT_REQUIRED')
    return {'delivered_at': receipt['delivered_at'], 'beijing_day': calendar_versions.day(delivered),
            'url': receipt['url'], 'tag_commit': receipt['tag_commit']}


def validate(choice, actual_ref, catalog):
    """Validate a new adoption. Implicit fixed selections use the existing workflow."""
    if choice is None:
        return None
    validate_shape(choice)
    validate_reference(actual_ref)
    base = choice['base']
    aid = base['agreement_id']
    if aid != actual_ref['agreement_id']:
        raise CatalogError('VERSION_CHOICE_AGREEMENT_MISMATCH')
    if choice['policy'] == 'fixed' and base != actual_ref:
        raise CatalogError('VERSION_CHOICE_FIXED_MISMATCH')
    baseline = catalog.resolve(base)
    selected = catalog.resolve(actual_ref)
    original = _evidence(baseline)
    actual = _evidence(selected)
    if choice['policy'] == 'follow':
        if aid not in FOLLOW_FROM or original['beijing_day'] < FOLLOW_FROM[aid]:
            raise CatalogError('VERSION_CHOICE_FOLLOW_UNAVAILABLE')
        if actual_ref != base and actual['beijing_day'] <= original['beijing_day']:
            raise CatalogError('VERSION_CHOICE_NOT_LATER')
    if any(row.get('withdrawal') is not None for row in (baseline, selected)):
        raise CatalogError('VERSION_CHOICE_WITHDRAWN')
    return {'base': original, 'selected': actual}


def _files(entry):
    # Include separately supplied templates and the reviewed guide in comparisons.
    snapshot = entry['source'].get('snapshot', {})
    return {**snapshot.get('files', {}), **entry['files']}


def describe(catalog, ref, choice=None):
    """Report edition changes only. No selection, grant or remote check is performed."""
    if ref is None:
        raise CatalogError('AGREEMENT_NOT_SELECTED')
    current = catalog.resolve(ref)
    if choice is not None:
        validate_shape(choice)
    policy = choice['policy'] if choice else 'fixed'
    base = choice['base'] if choice else ref
    original = catalog.resolve(base)
    result = {'selected': reference(current), 'base': reference(original), 'policy': policy,
              'snapshot_only': True, 'updates': [], 'alternatives': [], 'blocked': []}
    try:
        validate(choice, ref, catalog)
    except CatalogError as exc:
        # Preserve the recorded choice even if a withdrawal now blocks new adoptions.
        if exc.code != 'VERSION_CHOICE_WITHDRAWN':
            raise
    evidence = {}
    unavailable = set()
    for entry in catalog.entries:
        if entry['agreement_id'] != ref['agreement_id']:
            continue
        if entry['status'] != 'released' and entry is not current:
            continue
        try:
            evidence[entry['version']] = _evidence(entry)
            if entry.get('withdrawal') is not None:
                raise CatalogError('VERSION_CHOICE_WITHDRAWN')
        except CatalogError as exc:
            unavailable.add(entry['version'])
            result['blocked'].append({'agreement': reference(entry), 'reason': exc.code,
                                      'withdrawal': deepcopy(entry.get('withdrawal'))})
    selected = result['selected_evidence'] = evidence.get(ref['version'])
    baseline = result['base_evidence'] = evidence.get(base['version'])
    review = bool({ref['version'], base['version']} & unavailable)
    result['policy_status'] = 'review_required' if review else ('recorded' if choice else 'default_fixed')
    before = _files(current)
    for entry in catalog.entries:
        if entry['agreement_id'] != ref['agreement_id'] or entry['version'] == ref['version']:
            continue
        proof = evidence.get(entry['version'])
        if not proof or entry['version'] in unavailable:
            continue
        later = selected and proof['beijing_day'] > selected['beijing_day']
        eligible = (baseline and policy == 'follow' and
                    (reference(entry) == base or proof['beijing_day'] > baseline['beijing_day']))
        if selected and not (later or eligible):
            continue
        if review:
            authorization = 'review_required'
        elif eligible:
            authorization = 'within_declared_policy'
        else:
            authorization = 'separate_authorization_required'
        after = _files(entry)
        target = 'updates' if later else 'alternatives'
        result[target].append({
            'agreement': reference(entry), 'authorization': authorization, 'evidence': proof,
            'capabilities': list(entry['capabilities']), 'notes': entry.get('notes', ''),
            'changed_files': sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)),
        })
    for group in ('updates', 'alternatives'):
        result[group].sort(key=lambda item: item['evidence']['beijing_day'], reverse=True)
    return result


def lines(choice, actual_ref, catalog):
    """Public declaration for explicit choices. No private confirmation data is rendered."""
    if choice is None:
        return []
    evidence = validate(choice, actual_ref, catalog)
    policy = '固定版本' if choice['policy'] == 'fixed' else '明示跟随后续版本'
    result = [f'- 版本策略：{policy}']
    for label, ref, proof in (('基准版', choice['base'], evidence['base']),
                              ('实际选用版', actual_ref, evidence['selected'])):
        result.append(f"- {label}：`{ref['agreement_id']}` / `{ref['version']}`，正文 SHA-256 "
                      f"`{ref['sha256']}`，[首次正式交付]({proof['url']})为北京时间 {proof['beijing_day']}。")
    if choice['policy'] == 'follow':
        result.append('在下列原声明允许的范围内，接收者可保留基准版或选择同一协议首次正式交付日'
                      '晚于基准版的官方正式版。每次使用须完整遵守所选一版，原授权范围和例外不变。')
    # Keep the raw HTML block on one line even when the statement contains blank
    # lines, so a Markdown parser cannot treat any part as a separate heading/link.
    statement = escape(choice['statement'], quote=False).replace('\r\n', '\n').replace('\r', '\n')
    result += ['', '许可人的原选版声明', '', '<pre>' + statement.replace('\n', '&#10;') + '</pre>', '']
    return result
