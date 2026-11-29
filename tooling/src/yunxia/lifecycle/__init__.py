"""Reviewed Git sources, fixed registry identities and recoverable publication."""
from contextlib import contextmanager
from datetime import date
from pathlib import Path
import os
import shutil
import tempfile
from ..catalog import (BODY_FILENAME, BODY_FILENAMES, LEGACY_BODY_FILENAME, Catalog, body_filename, reference,
                       validate_reference, validate_review_record, validate_review_dependencies,
                       validate_committed_review_files, validate_text, require_repository)
from .. import calendar_policy, calendar_versions, gitstore
from ..common import CatalogError, read_json, safe_path, segment, sha256, json_bytes as encoded, atomic_write, atomic_create, canonical_sha256, parse_json, exclusive_guard


def write(path, content):
    atomic_write(path, content)


@contextmanager
def locked(root):
    gitstore.require_root(root)
    p = safe_path(root, '.yunxia-maintenance.lock')
    with exclusive_guard(safe_path(root, '.yunxia-maintenance.guard'), code='MAINTENANCE_LOCKED'):
        try:
            atomic_create(p, encoded({'pid':os.getpid()}))
        except FileExistsError:
            raise CatalogError('MAINTENANCE_LOCKED') from None
        try:
            yield
        finally:
            p.unlink()


def recover_lock(root):
    gitstore.require_root(root)
    p=safe_path(root,'.yunxia-maintenance.lock')
    with exclusive_guard(safe_path(root, '.yunxia-maintenance.guard'), code='MAINTENANCE_LOCKED'):
        if not p.exists():return {'lock_recovered':False}
        value=read_json(p)
        if not isinstance(value,dict) or type(value.get('pid')) is not int or value['pid']<=0:
            raise CatalogError('MAINTENANCE_LOCK_INVALID',[str(p)])
        try:os.kill(value['pid'],0)
        except OverflowError:
            raise CatalogError('MAINTENANCE_LOCK_INVALID',[str(p)]) from None
        except ProcessLookupError:
            p.unlink();return {'lock_recovered':True}
        except PermissionError:pass
        raise CatalogError('MAINTENANCE_LOCKED',[str(p)])


def valid_id(value):
    if not segment(value): raise CatalogError('INVALID_ID')
    return value


def _target_version(target, calendar):
    if calendar:
        if target is None or target == 'auto':
            return 'auto'
        calendar_versions.parse(target, 'release')
    return valid_id(target)


def _require_available_target(root, aid, target, calendar):
    if calendar and target == 'auto':
        return
    if (record_path(root, aid, target).exists()
            or (calendar and gitstore.tag_commit(root, f'{aid}/v{target}') is not None)):
        raise CatalogError('TARGET_VERSION_EXISTS', [target])


def folder(root, aid):
    require_repository(root)
    return safe_path(root, 'agreements/' + valid_id(aid))


def metadata(root, aid):
    m = read_json(safe_path(folder(root, aid), 'agreement.json'))
    if not isinstance(m, dict) or type(m.get('format_version')) is not int or m['format_version'] != 1 or m.get('agreement_id') != aid:
        raise CatalogError('AGREEMENT_FORMAT')
    if not all(isinstance(m.get(k), str) and m[k].strip() for k in ('name', 'purpose', 'kind', 'target_version')) or not segment(m['target_version']) or m.get('stage') not in ('draft', 'review', 'candidate'):
        raise CatalogError('AGREEMENT_FORMAT')
    if m.get('maintenance') not in ('active', 'paused', 'retired'):
        raise CatalogError('AGREEMENT_FORMAT')
    if not {'recommended', 'review', 'base'} <= m.keys():
        raise CatalogError('AGREEMENT_FORMAT')
    for key in ('recommended', 'base'):
        if m[key] is not None:
            validate_reference(m[key])
            if m[key]['agreement_id'] != aid:
                raise CatalogError('AGREEMENT_REFERENCE_MISMATCH', [key])
    validate_review_dependencies(m.get('review_dependencies', []))
    history=m.get('name_history', [])
    if not isinstance(history,list):raise CatalogError('NAME_HISTORY_INVALID')
    previous=None
    for entry in history:
        if (not isinstance(entry,dict) or set(entry)!={'from','to','reason','date'}
                or not all(isinstance(value,str) and value.strip() for value in entry.values())
                or entry['from']==entry['to'] or previous is not None and entry['from']!=previous):
            raise CatalogError('NAME_HISTORY_INVALID')
        try:date.fromisoformat(entry['date'])
        except ValueError:raise CatalogError('NAME_HISTORY_INVALID') from None
        previous=entry['to']
    if history and previous!=m['name']:raise CatalogError('NAME_HISTORY_INVALID')
    if m['review'] is not None:
        validate_review_record(m['review'])
    return m


def _working_body(directory):
    names = [path.name for path in directory.iterdir() if path.name in BODY_FILENAMES]
    if not names:
        raise CatalogError('WORKING_DOCUMENT_MISSING', [str(directory / name) for name in BODY_FILENAMES])
    name = body_filename(names, code='WORKING_BODY_AMBIGUOUS', paths=[str(directory)])
    path = safe_path(directory, name)
    if not path.is_file():
        raise CatalogError('WORKING_DOCUMENT_INVALID', [str(path)])
    return path


def source_snapshot(root, aid):
    m = metadata(root, aid)
    if m['base'] is not None:
        Catalog(root).resolve(m['base'])
    p = folder(root, aid)
    files = {}
    body_name = _working_body(p).name
    required_texts = (body_name, 'README.md', 'design.md', 'review.md', 'adoption.md')
    names = list(required_texts)
    if safe_path(p, 'cases.json').exists():
        names.append('cases.json')
    templates = safe_path(p, 'templates')
    if templates.exists():
        if not templates.is_dir():
            raise CatalogError('WORKING_DOCUMENT_INVALID', ['templates'])
        for template in sorted(templates.rglob('*')):
            if template.name == '.DS_Store':
                continue
            rel = template.relative_to(p).as_posix()
            safe_path(p, rel)
            if template.is_file():
                names.append(rel)
    for name in names:
        f = safe_path(p, name)
        if not f.is_file():
            raise CatalogError('WORKING_DOCUMENT_MISSING', [str(f)])
        content = f.read_bytes()
        if not content.strip():
            raise CatalogError('WORKING_DOCUMENT_MISSING', [str(f)])
        if name in required_texts:
            code = 'CATALOG_TEXT_INVALID' if name == body_name else 'WORKING_DOCUMENT_INVALID'
            validate_text(content, code=code, paths=[str(f)])
        files[name] = sha256(content)
    agreement = {k: m[k] for k in ('agreement_id', 'name', 'kind', 'purpose', 'target_version')}
    if m['base'] is not None:
        agreement['base'] = m['base']
    snapshot = {'format_version':1, 'agreement': agreement, 'files': files}
    dependencies = {}
    for rel in validate_review_dependencies(m.get('review_dependencies', [])):
        dependency = safe_path(root, rel)
        if not dependency.is_file(): raise CatalogError('REVIEW_DEPENDENCY_MISSING', [rel])
        content = dependency.read_bytes()
        if not content.strip(): raise CatalogError('REVIEW_DEPENDENCY_MISSING', [rel])
        dependencies[rel] = sha256(content)
    if dependencies: snapshot['dependencies'] = dependencies
    return snapshot


def create(root, aid, name, purpose, body, target, kind='license'):
    valid_id(aid)
    calendar = require_repository(root, check_history=True).get('versioning') == calendar_policy.POLICY
    target = _target_version(target, calendar)
    if not all(isinstance(x, str) and x.strip() for x in (name, purpose, kind)) or not body.strip():
        raise CatalogError('AGREEMENT_INPUT_REQUIRED')
    validate_text(body)
    p = folder(root, aid)
    if p.exists(): raise CatalogError('AGREEMENT_EXISTS')
    if calendar:
        _require_available_target(root, aid, target, calendar)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.new-agreement-', dir=p.parent) as temp:
        stage = Path(temp)/aid; stage.mkdir()
        name_of_body = BODY_FILENAME if kind == 'license' else LEGACY_BODY_FILENAME
        (stage/name_of_body).write_bytes(body)
        (stage/'agreement.json').write_bytes(encoded({'format_version':1,'agreement_id':aid,'name':name,'purpose':purpose,'kind':kind,'target_version':target,'stage':'draft','maintenance':'active','recommended':None,'review':None,'base':None}))
        for file, content in {'README.md':f'# {name}\n\n{purpose}\n', 'design.md':'# 设计依据\n\n尚待维护者填写具体设计决定与来源。\n', 'review.md':'# 审阅\n\n尚未完成审阅；未决事项待逐项记录。\n', 'adoption.md':'# 采用指南\n\n尚未完成采用路径核对；工具支持需单独登记并测试。\n'}.items():
            (stage/file).write_text(content)
        stage.rename(p)
    return {'created':aid,'stage':'draft','formal_release_created':False}


def review(root, aid, decision):
    m = metadata(root, aid)
    if m['maintenance']!='active':raise CatalogError('MAINTENANCE_INACTIVE')
    snapshot = source_snapshot(root, aid)
    if not isinstance(decision, dict) or set(decision) != {'source_sha256','reviewer','date','decision','basis','open_issues'}:
        raise CatalogError('REVIEW_FORMAT')
    if decision['source_sha256'] != canonical_sha256(snapshot):
        raise CatalogError('REVIEW_SOURCE_CHANGED')
    if not all(isinstance(decision[k], str) and decision[k].strip() for k in ('reviewer','basis','date')) or decision['decision'] not in ('approved','changes-required') or not isinstance(decision['open_issues'], list) or not all(isinstance(x, str) and x.strip() for x in decision['open_issues']):
        raise CatalogError('REVIEW_FORMAT')
    date.fromisoformat(decision['date'])
    if decision['decision'] == 'approved' and decision['open_issues']:
        raise CatalogError('REVIEW_HAS_OPEN_ISSUES')
    m['stage'] = 'review'
    m['review'] = dict(decision, source_snapshot=snapshot)
    write(folder(root,aid)/'agreement.json', encoded(m))
    return {'review_recorded':True,'decision':decision['decision']}


def inspect(root, aid):
    m = metadata(root, aid); snapshot = source_snapshot(root, aid)
    digest = canonical_sha256(snapshot)
    r = m.get('review')
    approved = isinstance(r, dict) and r.get('decision') == 'approved' and not r.get('open_issues') and r.get('source_sha256') == digest
    return {'agreement':m,'source_snapshot':snapshot,'source_sha256':digest,'review_current_and_approved':approved}


def put_new_tree(destination, files, *, before_install=None):
    if destination.exists() or destination.is_symlink(): raise CatalogError('FIXED_VERSION_EXISTS', [str(destination)])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.yunxia-stage-', dir=destination.parent) as temp:
        stage = Path(temp)/'next';stage.mkdir()
        for rel, data in files.items():
            target = safe_path(stage, rel); target.parent.mkdir(parents=True, exist_ok=True);target.write_bytes(data)
        if before_install is not None:
            before_install()
        stage.rename(destination)


def tree_matches(directory, files):
    """Compare a known package without opening unrelated destination contents."""
    expected = {}
    for rel, content in files.items():
        safe_path(directory, rel)
        parts = Path(rel).parts
        node = expected
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                return False
        if parts[-1] in node:
            return False
        node[parts[-1]] = content

    def match(parent, children):
        if parent.is_symlink() or not parent.is_dir():
            return False
        entries = {p.name: p for p in parent.iterdir()}
        if set(entries) != set(children):
            return False
        for name, content in children.items():
            p = entries[name]
            if p.is_symlink():
                return False
            if isinstance(content, dict):
                if not match(p, content):
                    return False
            elif not p.is_file() or p.stat().st_size != len(content) or p.read_bytes() != content:
                return False
        return True

    return match(directory, expected)


def record_path(root, aid, version):
    require_repository(root)
    return safe_path(root, f'registry/{valid_id(aid)}/{valid_id(version)}.json')


def _snapshot_inputs(root, aid, commit, info, status, notes, *, recovering=False):
    """Reproduce the complete working snapshot from its retained Git source."""
    m = info['agreement']
    metadata_bytes = gitstore.read_blob(root, commit, f'agreements/{aid}/agreement.json')
    try:
        committed = parse_json(metadata_bytes)
    except (ValueError, UnicodeError):
        raise CatalogError('REVIEW_NOT_COMMITTED') from None
    if not isinstance(committed, dict) or (status == 'candidate' and committed.get('review') != m['review']):
        raise CatalogError('REVIEW_NOT_COMMITTED')
    # A reserved ordinary draft binds the original metadata blob, but its
    # material identity does not include a subsequent review or recommendation.
    if status == 'fixed-draft' and not recovering and committed != m:
        raise CatalogError('DRAFT_NOT_COMMITTED')
    snapshot = info['source_snapshot']
    agreement = {k: committed.get(k) for k in ('agreement_id','name','kind','purpose','target_version')}
    if committed.get('base') is not None:
        agreement['base'] = committed['base']
    if agreement != snapshot['agreement']:
        raise CatalogError('REVIEW_SOURCE_CHANGED')
    if sorted(validate_review_dependencies(committed.get('review_dependencies', []))) != sorted(m.get('review_dependencies', [])):
        raise CatalogError('REVIEW_SOURCE_CHANGED')
    for rel, expected in snapshot.get('dependencies', {}).items():
        gitstore.read_blob(root, commit, rel, expected)
    validate_committed_review_files(root, commit, aid, snapshot['files'], code='REVIEW_SOURCE_CHANGED')
    body_name = body_filename(snapshot['files'])
    source_files = {name: f'agreements/{aid}/{name}' for name in (body_name, 'adoption.md')}
    files = {}
    for rel, expected in snapshot['files'].items():
        blob = gitstore.read_blob(root, commit, f'agreements/{aid}/{rel}', expected)
        if rel in source_files:
            files[rel] = sha256(blob)
    source = {'commit': commit, 'files': source_files, 'metadata_sha256': sha256(metadata_bytes),
              'source_sha256': info['source_sha256'], 'snapshot': snapshot,
              'target_version': m['target_version']}
    record = {'format_version': 2, 'agreement_id': aid, 'display_name': m['name'], 'kind': m['kind'],
              'sha256': files[body_name], 'status': status, 'publication': None,
              'source': source, 'files': files}
    if notes is not None:
        record['notes'] = notes
        files['notes.md'] = sha256(notes.encode())
    if status == 'candidate':
        record['review'] = m['review']
        files['review.json'] = sha256(encoded(m['review']))
    if source_snapshot(root, aid) != snapshot:
        raise CatalogError('REVIEW_SOURCE_CHANGED')
    return record


def _fixed_result(root, record):
    return {'frozen': reference(record), 'status': record['status'], 'publication': None,
            'source_commit': record['source']['commit'], 'tag': record['source']['tag'],
            'registry': str(record_path(root, record['agreement_id'], record['version']))}


def _snapshot_request(digest, review, notes):
    return canonical_sha256({'source_sha256': digest, 'review': review, 'notes': notes})


def _entry_request(entry):
    return _snapshot_request(entry['source']['source_sha256'], entry.get('review'), entry.get('notes'))


def _snapshot_message(stage, stamp, request):
    return f'YunXia-snapshot-v1 {stage} {stamp} {request}'


def verify_snapshot_tag(root, record):
    stage = 'rc' if record['status'] == 'candidate' else 'draft'
    source = record['source']
    expected = _snapshot_message(stage, source['fixed_at'], _entry_request(record))
    if gitstore.tagged_intent(root, source['tag']) != (source['commit'], expected):
        raise CatalogError('SNAPSHOT_TAG_CONFLICT', [source['tag']])


def _matching_snapshot(tags, aid, stage, requested, request):
    """A surviving reservation in another worktree can complete the original snapshot."""
    matches = []
    prefix = f'{aid}/v'
    for tag, (commit, message) in tags.items():
        if not tag.startswith(prefix) or not message:
            continue
        version = tag[len(prefix):]
        if requested not in (None, version):
            continue
        parts = message.split(' ')
        if len(parts) != 4 or parts[:2] != ['YunXia-snapshot-v1', stage] or parts[3] != request:
            continue
        stamp = calendar_versions.instant(parts[2], code='SNAPSHOT_TAG_CONFLICT', paths=[tag])
        calendar_versions.parse(version, stage)
        if version.partition('-')[0] != calendar_versions.day(stamp):
            raise CatalogError('SNAPSHOT_TAG_CONFLICT', [tag])
        matches.append((stamp, version, commit, parts[2]))
    return max(matches) if matches else None


def _reserve_snapshot(root, aid, stage, requested, entries, planned, commit, request):
    # Different worktrees share refs; serialize the final lookup and selection so
    # one request racing across midnight cannot claim separate days' first tags.
    common = gitstore.run(root, ['rev-parse', '--path-format=absolute', '--git-common-dir']).stdout
    guard = Path(os.fsdecode(common).rstrip('\n'))/'.yunxia-snapshot.guard'
    prefix = f'{aid}/v'
    with exclusive_guard(guard, code='MAINTENANCE_LOCKED'):
        tags = gitstore.tagged_intents(root, aid)
        if _matching_snapshot(tags, aid, stage, requested, request):
            return None  # A shared reservation appeared while checking committed inputs.
        occupied = set(entries) | {name[len(prefix):] for name in tags if name.startswith(prefix)}
        if requested in occupied:
            raise CatalogError('FIXED_VERSION_EXISTS', [requested])
        instant = calendar_versions.now()
        if stage == 'rc':
            try:
                calendar_versions.parse(planned, 'release')
            except CatalogError:
                pass  # Automatic target or a preserved pre-calendar working draft.
            else:
                if planned in occupied:
                    raise CatalogError('TARGET_VERSION_EXISTS', [planned])
                if planned < calendar_versions.day(instant):
                    raise CatalogError('CALENDAR_TARGET_IN_PAST', [planned])
        chosen = calendar_versions.next_snapshot(occupied, stage, instant)
        if requested is not None and requested != chosen:
            raise CatalogError('CALENDAR_VERSION_EXPECTED', [chosen])
        stamp = instant.isoformat(timespec='microseconds')
        message = _snapshot_message(stage, stamp, request)
        if gitstore.create_intent_tag(root, prefix+chosen, commit, message) != (commit, message):
            return None  # Another Git writer won the reference; inspect its ownership.
        return chosen, stamp


def _approved_candidate_notes(aid, info, notes):
    path = f'agreements/{aid}/release-notes.md'
    expected = info['source_snapshot'].get('dependencies', {}).get(path)
    if isinstance(notes, Path):
        # Reviewed inputs retain their exact line endings. Older CLI requests
        # used universal newlines, which also form part of their retry identity.
        with notes.open(encoding='utf-8', newline='' if expected is not None else None) as stream:
            notes = stream.read()
    if not isinstance(notes, str) or not notes.strip():
        raise CatalogError('RELEASE_NOTES_REQUIRED')
    if not info['review_current_and_approved']:
        raise CatalogError('REVIEW_REQUIRED_OR_STALE')
    if expected is not None and sha256(notes.encode('utf-8')) != expected:
        raise CatalogError('REVIEWED_NOTES_MISMATCH', [path])
    return notes


def _calendar_snapshot(root, aid, version, notes, stage):
    status = 'candidate' if stage == 'rc' else 'fixed-draft'
    if version is not None:
        calendar_versions.parse(version, stage)
    catalog = Catalog(root)
    info = inspect(root, aid)
    if info['agreement']['maintenance'] != 'active':
        raise CatalogError('MAINTENANCE_INACTIVE')
    if status == 'candidate':
        notes = _approved_candidate_notes(aid, info, notes)
    review_record = info['agreement']['review'] if status == 'candidate' else None
    request = _snapshot_request(info['source_sha256'], review_record, notes)
    entries = {e['version']: e for e in catalog.entries if e['agreement_id'] == aid}
    prefix = f'{aid}/v'
    while True:
        tags = gitstore.tagged_intents(root, aid)
        reserved = _matching_snapshot(tags, aid, stage, version, request)
        if reserved:
            _, chosen, commit, stamp = reserved
            if chosen in entries:
                return _fixed_result(root, entries[chosen])
        else:
            if version in entries or (version is not None and prefix+version in tags):
                raise CatalogError('FIXED_VERSION_EXISTS', [version])
            commit = gitstore.head(root)
        try:
            descriptor = parse_json(gitstore.read_blob(root, commit, 'repository.json'))
        except (ValueError, UnicodeError):
            raise CatalogError('CALENDAR_POLICY_NOT_COMMITTED') from None
        if not isinstance(descriptor, dict) or descriptor.get('versioning') != calendar_policy.POLICY:
            raise CatalogError('CALENDAR_POLICY_NOT_COMMITTED')
        planned = info['agreement']['target_version']
        calendar_policy.validate_target(root, aid, planned, commit)
        record = _snapshot_inputs(root, aid, commit, info, status, notes, recovering=reserved is not None)
        if not reserved:
            reservation = _reserve_snapshot(root, aid, stage, version, entries, planned, commit, request)
            if reservation is None:
                continue
            chosen, stamp = reservation
        record['version'] = chosen
        record['source'].update(tag=prefix+chosen, fixed_at=stamp)
        verify_snapshot_tag(root, record)
        target = record_path(root, aid, chosen)
        try:
            atomic_create(target, encoded(record))
        except FileExistsError:
            if read_json(target) != record:
                raise CatalogError('FIXED_VERSION_EXISTS', [chosen]) from None
        return _fixed_result(root, record)


def fix_draft(root, aid, version=None, notes=None):
    """Fix a committed working draft without recording approval or publication."""
    if not calendar_policy.enabled(root):
        raise CatalogError('CALENDAR_POLICY_REQUIRED')
    if notes is not None and (not isinstance(notes, str) or not notes.strip()):
        raise CatalogError('RELEASE_NOTES_REQUIRED')
    return _calendar_snapshot(root, aid, version, notes, 'draft')


def freeze(root, aid, version, notes):
    if calendar_policy.enabled(root):
        return _calendar_snapshot(root, aid, version, notes, 'rc')

    valid_id(version)
    Catalog(root)
    info = inspect(root, aid)
    m = info['agreement']
    if m['maintenance'] != 'active': raise CatalogError('MAINTENANCE_INACTIVE')
    notes = _approved_candidate_notes(aid, info, notes)
    if version == m['target_version']: raise CatalogError('CANDIDATE_VERSION_EQUALS_TARGET')
    target = record_path(root, aid, version)
    if target.exists(): raise CatalogError('FIXED_VERSION_EXISTS', [str(target)])
    if record_path(root, aid, m['target_version']).exists(): raise CatalogError('TARGET_VERSION_EXISTS')
    tag = f'{aid}/v{version}'
    commit = gitstore.tag_commit(root, tag) or gitstore.head(root)
    record = _snapshot_inputs(root, aid, commit, info, 'candidate', notes)
    record['version'] = version
    record['source']['tag'] = tag
    gitstore.ensure_tag(root, tag, commit)
    write(target, encoded(record))
    return _fixed_result(root, record)


def publish(root, aid, candidate, version, destination, decision):
    from ..publication import publish_local
    return publish_local(root, aid, candidate, version, destination, decision)


def prepare_publication(root, aid, candidate, version, destination, decision, github=None):
    from ..publication import prepare
    method = 'github-release' if github else 'verified-local-directory'
    channel = github if github else str(destination)
    record, files = prepare(root, aid, candidate, version, method, channel, decision)
    return {'prepared':reference(record), 'status':record['status'],
            'registry':str(record_path(root,aid,record['version'])), 'assets':record['publication']['assets'],
            'registry_commit_required':True}


def publish_github(root, aid, candidate, version, repository, decision, backend=None):
    from ..publication import publish_github as run
    return run(root, aid, candidate, version, repository, decision, backend)


def verify_publication(root, aid, version, backend=None):
    from ..publication import verify_publication as run
    return run(root, aid, version, backend)


def withdraw(root, aid, version, decision):
    from ..publication import _delivery_guard, retained_withdrawal, sync_after_decision
    if not isinstance(decision,dict) or set(decision) != {'date','reason','confirmed_by'} or not all(isinstance(x,str) and x.strip() for x in decision.values()):
        raise CatalogError('WITHDRAWAL_FORMAT')
    date.fromisoformat(decision['date'])
    with _delivery_guard(root, aid):
        entry = Catalog(root).select(aid,version)
        if entry['status'] != 'released': raise CatalogError('WITHDRAWAL_REQUIRES_RELEASE')
        path = record_path(root,aid,version)
        record = read_json(path)
        previous = retained_withdrawal(root, entry)
        if previous is not None and previous != decision:
            raise CatalogError('WITHDRAWAL_ALREADY_RECORDED')
        m = metadata(root,aid)
        if m['recommended'] == reference(record):
            m['recommended'] = None
            write(folder(root,aid)/'agreement.json',encoded(m))
        if record.get('withdrawal') is None:
            record['withdrawal'] = decision
            write(path,encoded(record))
        return sync_after_decision(root, aid, {'withdrawn':reference(record),'existing_adoptions_changed':False})


def revise(root, aid, base, target):
    calendar = calendar_policy.enabled(root)
    target = _target_version(target, calendar)
    m = metadata(root,aid); entry = Catalog(root).select(aid,base)
    if m['maintenance']!='active':raise CatalogError('MAINTENANCE_INACTIVE')
    _require_available_target(root, aid, target, calendar)
    body = _working_body(folder(root, aid)).read_bytes()
    if body != entry['_text']: raise CatalogError('WORKING_TEXT_DIFFERS_FROM_BASE')
    m.update(target_version=target,stage='draft',review=None,base=reference(entry))
    write(folder(root,aid)/'agreement.json',encoded(m))
    return {'target_version':target,'base':reference(entry),'text_unchanged':True}


def rename(root, aid, name, reason):
    if not all(isinstance(value,str) and value.strip() for value in (name,reason)):
        raise CatalogError('RENAME_INPUT_REQUIRED')
    m=metadata(root,aid)
    if m['maintenance']!='active':raise CatalogError('MAINTENANCE_INACTIVE')
    previous=m['name']
    if previous==name:return {'renamed':aid,'name':name,'changed':False}
    m.setdefault('name_history',[]).append({'from':previous,'to':name,'reason':reason,
                                          'date':date.today().isoformat()})
    m.update(name=name,stage='draft',review=None)
    write(folder(root,aid)/'agreement.json',encoded(m))
    return {'renamed':aid,'name':name,'previous_name':previous,'changed':True,
            'text_unchanged':True,'fixed_versions_preserved':True,'review_required':True}


def recommend(root, aid, version, reason):
    from ..publication import _delivery_guard, retained_withdrawal
    if not isinstance(reason,str) or not reason.strip(): raise CatalogError('RECOMMENDATION_REASON_REQUIRED')
    with _delivery_guard(root, aid):
        m = metadata(root,aid)
        ref = None
        if version is not None:
            if m['maintenance'] == 'retired':
                raise CatalogError('MAINTENANCE_INACTIVE')
            entry = Catalog(root).select(aid, version)
            if entry['status'] != 'released' or retained_withdrawal(root, entry) is not None:
                raise CatalogError('RECOMMENDATION_REQUIRES_RELEASE')
            ref = reference(entry)
        m['recommended'] = ref
        m['recommendation_reason'] = reason
        write(folder(root,aid)/'agreement.json',encoded(m))
    return {'recommended':ref,'existing_project_adoptions_changed':False}


def maintain(root,aid,status,reason):
    if status not in ('active','paused','retired') or not isinstance(reason,str) or not reason.strip():
        raise CatalogError('MAINTENANCE_REASON_REQUIRED')
    m=metadata(root,aid)
    m.update(maintenance=status,maintenance_reason=reason)
    if status=='retired':m['recommended']=None
    write(folder(root,aid)/'agreement.json',encoded(m))
    return {'maintenance':status,'fixed_versions_preserved':True}
