"""Publication intents and receipts; retries verify existing side effects."""
import copy
from contextlib import nullcontext
from datetime import date, datetime, timezone
import io
import json
import os
from pathlib import Path
import zipfile
from . import VERSION, calendar_policy, calendar_versions, gitstore
from .catalog import Catalog, reference, validate_text
from .common import CatalogError, atomic_create, atomic_write, canonical_sha256, exclusive_guard, json_bytes, parse_json, read_json, safe_path, sha256


def _record(entry):
    return {k:copy.deepcopy(v) for k,v in entry.items()
            if not k.startswith('_') and k not in ('renderer','capabilities','output_name')}


def _files(candidate, version, builder, decision):
    files = {k:v for k,v in candidate['_payload'].items() if k != 'release.json'}
    source=copy.deepcopy(candidate['source']);source['tag']=f'{candidate["agreement_id"]}/v{version}'
    manifest = {'format_version':1, 'agreement':dict(reference(candidate),version=version),
                'display_name':candidate['display_name'], 'kind':candidate['kind'],
                'source':source, 'builder':builder,
                'publication_decision':decision, 'files':{k:sha256(v) for k,v in sorted(files.items())}}
    files['manifest.json'] = json_bytes(manifest)
    return files


def _archive(files):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as archive:
        for name,content in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3;info.external_attr=0o100644 << 16
            archive.writestr(info,content)
    return stream.getvalue()


def _decision(decision):
    if not isinstance(decision,dict) or set(decision) != {'date','confirmed_by','basis','candidate_sha256'} or not all(isinstance(x,str) and x.strip() for x in decision.values()):
        raise CatalogError('PUBLICATION_DECISION_REQUIRED')
    try: date.fromisoformat(decision['date'])
    except ValueError: raise CatalogError('PUBLICATION_DECISION_REQUIRED') from None


def _check_delivery_guide(guide):
    validate_text(guide, code='PUBLICATION_GUIDE_INVALID', paths=['adoption.md'])


def _prepared_record(record):
    prepared = copy.deepcopy(record)
    prepared.pop('withdrawal', None)
    prepared['status'] = prepared['publication']['state'] = 'prepared'
    prepared['publication'].pop('receipt', None)
    return prepared


def _intent_message(record, candidate_digest):
    """Bind the shared Git tag to the exact channel, decision, bytes and builder."""
    prepared = _prepared_record(record)
    builder = prepared['publication']['builder']
    return ('YunXia-publication-v1 ' + candidate_digest + ' ' + canonical_sha256(prepared)
            + ' ' + json.dumps(builder, sort_keys=True, separators=(',', ':')))


def _tag_reservations(root, entry):
    prefix = 'YunXia-publication-v1 ' + entry['_package_sha256'] + ' '
    aid = entry['agreement_id']
    reservations = {}
    for tag, (commit, message) in gitstore.tagged_intents(root, aid).items():
        if not message or not message.startswith(prefix):
            continue
        if commit != entry['source']['commit']:
            raise CatalogError('PUBLICATION_INTENT_CONFLICT', [tag])
        version = tag.removeprefix(f'{aid}/v')
        calendar_versions.parse(version, 'release')
        try:
            builder = parse_json(message[len(prefix):].split(' ', 1)[1])
            if (not isinstance(builder, dict)
                    or set(builder) != {'format_version','tool_version','implementation_sha256'}
                    or builder['format_version'] != 1 or not isinstance(builder['tool_version'], str)
                    or not isinstance(builder['implementation_sha256'], str)):
                raise ValueError
        except (IndexError, ValueError):
            raise CatalogError('PUBLICATION_INTENT_CONFLICT', [tag]) from None
        reservations[version] = builder
    return reservations


def _release_number(entry, catalog, requested, reservations, for_delivery):
    """An interrupted publication always owns its first number, even after midnight."""
    reserved = {e['version'] for e in catalog.entries if e['agreement_id'] == entry['agreement_id']
                and e.get('publication')
                and e['publication']['decision']['candidate_sha256'] == entry['_package_sha256']}
    reserved.update(reservations)
    target = entry['source']['target_version']
    if 'fixed_at' not in entry['source']:
        if catalog.repository.get('versioning') and not reserved:
            raise CatalogError('CALENDAR_CANDIDATE_REQUIRED')
        if requested is None:
            requested = target
        if requested != target:
            raise CatalogError('PUBLICATION_VERSION_MISMATCH')
        return requested
    if len(reserved) > 1:
        raise CatalogError('PUBLICATION_INTENT_CONFLICT', sorted(reserved))
    try:
        calendar_versions.parse(target, 'release')
        planned = target
    except CatalogError:
        planned = None  # Existing working drafts can still carry a pre-policy target.
    today = calendar_versions.day()
    version = requested or next(iter(reserved), planned or today)
    calendar_versions.parse(version, 'release')
    if (reserved and version not in reserved) or (planned and version != planned):
        raise CatalogError('PUBLICATION_VERSION_MISMATCH', [version])
    if version < calendar_versions.day(_time(entry['source']['fixed_at'])):
        raise CatalogError('PUBLICATION_DATE_MISMATCH', [version])
    if not reserved and (version < today or (for_delivery and version != today)):
        raise CatalogError('PUBLICATION_DATE_MISMATCH', [version])
    return version


def prepare(root, aid, candidate, version, method, channel, decision, *, for_delivery=False):
    if calendar_policy.enabled(root):
        guard = _common_dir(root)/'.yunxia-publication.guard'
        # Different worktrees share tags, including reservations for other civil days.
        with exclusive_guard(guard, code='MAINTENANCE_LOCKED'):
            return _prepare(root, aid, candidate, version, method, channel, decision, for_delivery)
    return _prepare(root, aid, candidate, version, method, channel, decision, for_delivery)


def _common_dir(root):
    path = gitstore.run(root, ['rev-parse','--path-format=absolute','--git-common-dir']).stdout
    return Path(os.fsdecode(path.removesuffix(b'\n')))


def _delivery_guard(root, aid):
    if not calendar_policy.enabled(root):
        return nullcontext()
    gitstore.validate_tag(f'{aid}/v0')
    return exclusive_guard(_common_dir(root)/f'.yunxia-delivery-{aid}.guard', code='MAINTENANCE_LOCKED')


def _linked_checkouts(root):
    common = _common_dir(root)
    trees = gitstore.run(root, ['worktree', 'list', '--porcelain', '-z']).stdout
    for tree in trees.split(b'\0\0'):
        fields = tree.split(b'\0')
        if not fields[0].startswith(b'worktree ') or b'bare' in fields or any(
                field.startswith(b'prunable') for field in fields):
            continue
        checkout = Path(os.fsdecode(fields[0][len(b'worktree '):]))
        if checkout != root and (checkout/'.git').exists() and _common_dir(checkout) == common:
            yield checkout


def _known_completion(root, record, *, include_withdrawal=False):
    """Recover the original receipt from a linked checkout or a retained branch."""
    if 'fixed_at' not in record['source']:
        return record
    aid, version = record['agreement_id'], record['version']
    rel = f'registry/{aid}/{version}.json'
    prepared = _prepared_record(record)
    known = record

    def consider(value, checkout, commit=None):
        nonlocal known
        if not isinstance(value, dict) or value.get('status') != 'released' or value == known:
            return
        # Only a well-formed record bound to our exact reserved tag can supply a receipt.
        entry = _record(Catalog(checkout, commit=commit).select(aid, version))
        if entry != value or _prepared_record(entry) != prepared:
            raise CatalogError('PUBLICATION_RECORD_CONFLICT', [rel])
        withdrawal = entry.get('withdrawal')
        if withdrawal and not include_withdrawal:
            raise CatalogError('PUBLICATION_WITHDRAWN', [rel])
        if known['status'] == 'released':
            if known['publication']['receipt'] != entry['publication']['receipt']:
                raise CatalogError('PUBLICATION_RECORD_CONFLICT', [rel])
            if known.get('withdrawal'):
                if withdrawal and withdrawal != known['withdrawal']:
                    raise CatalogError('WITHDRAWAL_RECORD_CHANGED', [rel])
                return  # An earlier release record cannot undo the withdrawal.
        known = entry

    for checkout in _linked_checkouts(root):
        path = safe_path(checkout, rel)
        if path.is_file():
            consider(read_json(path), checkout)
    # Stashes, notes and other private refs are not retained publication branches.
    commits = gitstore.run(root, ['log','--full-history','-m','--format=%H','--branches','--remotes','HEAD','--',rel])
    for commit in dict.fromkeys(commits.stdout.decode().splitlines()):
        try:
            raw = gitstore.read_blob(root, commit, rel)
        except CatalogError as error:
            if error.code == 'GIT_SOURCE_UNAVAILABLE':
                continue  # Commit deleted this path; its parents are also examined.
            raise
        try:
            value = parse_json(raw)
        except ValueError:
            raise CatalogError('PUBLICATION_RECORD_CONFLICT', [rel, commit]) from None
        consider(value, root, commit)
    return known


def retained_withdrawal(root, entry):
    return _known_completion(root, _record(entry), include_withdrawal=True).get('withdrawal')


def _prepare(root, aid, candidate, version, method, channel, decision, for_delivery):
    from . import lifecycle as life
    if version is not None:
        life.valid_id(version)
    _decision(decision)
    if life.metadata(root,aid)['maintenance'] != 'active': raise CatalogError('MAINTENANCE_INACTIVE')
    catalog=Catalog(root)
    entry=catalog.select(aid,candidate)
    if entry['status'] != 'candidate': raise CatalogError('CANDIDATE_REQUIRED')
    if entry['_package_sha256'] != decision['candidate_sha256']: raise CatalogError('PUBLICATION_CANDIDATE_CHANGED')
    calendar = 'fixed_at' in entry['source']
    reservations = _tag_reservations(root, entry) if calendar else {}
    version = _release_number(entry, catalog, version, reservations, for_delivery)
    if method == 'verified-local-directory':
        destination=Path(channel)
        if destination.is_symlink(): raise CatalogError('PUBLICATION_PATH_INVALID')
        destination=destination.parent.resolve()/destination.name
        if destination==root.resolve() or root.resolve() in destination.parents:
            raise CatalogError('PUBLICATION_MUST_BE_OUTSIDE_REPOSITORY')
        channel=str(destination)
    elif method == 'github-release':
        from .github import GitHub
        GitHub(channel).verify_origin(root)
    else: raise CatalogError('PUBLICATION_CHANNEL_INVALID')
    path=life.record_path(root,aid,version)
    previous=read_json(path) if path.exists() else None
    builder={'format_version':1,'tool_version':VERSION,
             'implementation_sha256':canonical_sha256({name:sha256((Path(__file__).parent/name).read_bytes()) for name in ('publication.py','common.py')})}
    if previous:
        if not isinstance(previous.get('publication'), dict):
            raise CatalogError('FIXED_VERSION_EXISTS', [str(path)])
        if previous['publication']['decision']['candidate_sha256'] != entry['_package_sha256']:
            raise CatalogError('PUBLICATION_INTENT_CONFLICT', [str(path)])
        if previous.get('withdrawal') is not None: raise CatalogError('PUBLICATION_WITHDRAWN')
        builder=previous.get('publication',{}).get('builder',builder)
    elif version in reservations:
        builder=reservations[version]
    files=_files(entry,version,builder,decision)
    manifest_sha=sha256(files['manifest.json'])
    if method=='github-release':
        files={f'{aid}-{version}.zip':_archive(files)}
    assets={k:sha256(v) for k,v in files.items()}
    record=_record(entry)
    record.update(version=version,status='prepared',publication={
        'state':'prepared','method':method,'channel':channel,'decision':decision,
        'builder':builder,'manifest_sha256':manifest_sha,'assets':assets})
    record['source']['tag']=f'{aid}/v{version}'
    if previous:
        if _prepared_record(previous) != record: raise CatalogError('PUBLICATION_INTENT_CONFLICT',[str(path)])
        return previous,files
    # Reserve this version before the first external effect. The tag also pins its source.
    if gitstore.tag_commit(root, record['source']['tag']) is None:
        _check_delivery_guide(entry['_payload']['adoption.md'])
    if calendar:
        tag, commit = record['source']['tag'], record['source']['commit']
        message = _intent_message(record, entry['_package_sha256'])
        if gitstore.create_intent_tag(root, tag, commit, message) != (commit, message):
            raise CatalogError('PUBLICATION_INTENT_CONFLICT', [tag])
        try:
            life.write(path, json_bytes(record))
        except (OSError, KeyboardInterrupt):
            raise CatalogError('PUBLICATION_RECOVERY_REQUIRED', [str(path), tag]) from None
    else:
        gitstore.ensure_tag(root, record['source']['tag'], record['source']['commit'])
        life.write(path, json_bytes(record))
    return record,files


def _receipt(record, assets, release_id, url, delivered_at=None):
    if (not isinstance(url,str) or not url.strip()
            or (record['publication']['method']=='github-release' and (type(release_id) is not int or release_id<=0))
            or (record['publication']['method']=='verified-local-directory' and release_id is not None)):
        raise CatalogError('PUBLICATION_RECEIPT_INVALID')
    instant = calendar_versions.now()
    receipt = {'verified_at':instant.isoformat(timespec='microseconds'),
            'release_id':release_id,'url':url,'tag_commit':record['source']['commit'],'assets':assets}
    if delivered_at is not None:
        frozen = _time(record['source']['fixed_at'])
        if not calendar_versions.delivery_times_in_order(frozen, delivered_at, instant, record['publication']['method']):
            raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [record['version']])
        receipt['delivered_at'] = delivered_at.isoformat(timespec='microseconds')
    return receipt


def _complete(root, record, receipt):
    from . import lifecycle as life
    path=life.record_path(root,record['agreement_id'],record['version'])
    current=read_json(path)
    if current != record: raise CatalogError('PUBLICATION_RECORD_CONFLICT',[str(path)])
    if record['status']=='released':
        return record
    final=copy.deepcopy(record);final['status']='released'
    final['publication'].update(state='published',receipt=receipt)
    try:life.write(path,json_bytes(final))
    except (OSError,KeyboardInterrupt):
        raise CatalogError('PUBLICATION_RECOVERY_REQUIRED',[str(path)]) from None
    if read_json(path) != final:raise CatalogError('PUBLICATION_RECOVERY_REQUIRED',[str(path)])
    return final


def sync_after_decision(root, aid, result):
    """Report the recorded publication or withdrawal even if latest needs a retry."""
    try:
        latest = _sync_latest(root, aid)['latest']  # The publishing/withdrawing operation holds the guard.
        return {**result, 'latest': latest}
    except CatalogError as exc:
        cause = {'error': exc.code, 'paths': exc.paths}
    except (OSError, KeyboardInterrupt) as exc:
        cause = {'error': type(exc).__name__}
    return {**result, 'error': 'LATEST_SYNC_REQUIRED', 'latest_sync_error': cause,
            'retry': {'action': 'sync-latest', 'agreement_id': aid}}


def _time(value):
    return calendar_versions.instant(value, code='PUBLICATION_TIME_UNCERTAIN')


def _check_delivery_day(version, instant):
    actual = calendar_versions.day(instant)
    if actual != version:
        raise CatalogError('PUBLICATION_DATE_MISMATCH', [version, actual])


def _read_delivery_bounds(path, binding):
    if not path.exists():
        return None
    if not path.is_file():
        raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(path)])
    evidence = read_json(path)
    if (not isinstance(evidence, dict) or any(evidence.get(k) != v for k, v in binding.items())
            or 'before' not in evidence or evidence.keys() - binding.keys() - {'before', 'after'}):
        raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(path)])
    before = _time(evidence['before'])
    if 'after' in evidence and _time(evidence['after']) < before:
        raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(path)])
    return evidence


def _local_calendar_delivery(root, record, files):
    """Bound the instant of the atomic directory rename, retaining evidence for receipt recovery."""
    from . import lifecycle as life
    version = record['version']
    pub = record['publication']
    target = Path(pub['channel'])
    filename = '.yunxia-delivery-' + pub['manifest_sha256'] + '.json'
    witness = safe_path(_common_dir(root), filename)
    binding = {'channel': pub['channel'], 'manifest_sha256': pub['manifest_sha256']}
    shared = _read_delivery_bounds(witness, binding)
    evidence = shared
    # 0.7.0 kept interrupted transactions inside the initiating checkout. Read
    # peer witnesses without cleaning up another checkout's private evidence.
    local_previous = None
    for checkout in (root, *_linked_checkouts(root)):
        previous = safe_path(checkout, filename)
        old = _read_delivery_bounds(previous, binding)
        if old is None:
            continue
        if evidence is not None and _time(old['before']) != _time(evidence['before']):
            raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(previous), str(witness)])
        # For the same rename, an earlier observation proves a tighter upper
        # bound. A later observation (even on the next day) cannot loosen it.
        if evidence is None or ('after' in old and
                ('after' not in evidence or _time(old['after']) < _time(evidence['after']))):
            evidence = old
        if checkout == root:
            local_previous = previous
    if shared is None and evidence is not None:
        atomic_create(witness, json_bytes(evidence))
    elif evidence != shared:
        atomic_write(witness, json_bytes(evidence))
    if local_previous is not None:
        local_previous.unlink()
    if record['status'] == 'released':
        if not life.tree_matches(target, files):
            raise CatalogError('PUBLICATION_DELIVERY_CHANGED', [str(target)])
        delivered_at = _time(pub['receipt']['delivered_at'])
        if evidence is not None:
            before = _time(evidence['before'])
            if (before > delivered_at or calendar_versions.day(before) != version
                    or ('after' in evidence and delivered_at > _time(evidence['after']))):
                raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(witness)])
        return delivered_at, witness

    if target.exists():
        observed = calendar_versions.now()
        if evidence is None:
            # Matching bytes or a filesystem mtime do not establish a first delivery day.
            raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(target)])
        if 'after' not in evidence and not life.tree_matches(target, files):
            raise CatalogError('PUBLICATION_DELIVERY_CHANGED', [str(target)])
    else:
        if evidence is not None:
            raise CatalogError('PUBLICATION_RECOVERY_REQUIRED', [str(witness), str(target)])
        _check_delivery_guide(files['adoption.md'])
        _check_delivery_day(version, calendar_versions.now())

        def before_install():
            nonlocal evidence
            before = calendar_versions.now()
            _check_delivery_day(version, before)
            evidence = dict(binding, before=before.isoformat())
            atomic_create(witness, json_bytes(evidence))
            # The journal write can itself span midnight; the rename has not run yet.
            if calendar_versions.day() != version:
                witness.unlink()
                raise CatalogError('PUBLICATION_DATE_MISMATCH', [version])

        life.put_new_tree(target, files, before_install=before_install)
        observed = calendar_versions.now()

    before = _time(evidence.get('before'))
    if 'after' not in evidence:
        # A crash between rename and this write only proves [before, now].
        evidence['after'] = observed.isoformat()
        atomic_write(witness, json_bytes(evidence))
    after = _time(evidence['after'])
    if after < before or calendar_versions.day(after) != calendar_versions.day(before):
        raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [str(witness), str(target)])
    _check_delivery_day(version, after)
    if not life.tree_matches(target, files):
        raise CatalogError('PUBLICATION_DELIVERY_CHANGED', [str(target)])
    return after, witness


def publish_local(root, aid, candidate, version, destination, decision):
    with _delivery_guard(root, aid):
        return _publish_local(root, aid, candidate, version, destination, decision)


def _publish_local(root, aid, candidate, version, destination, decision):
    from . import lifecycle as life
    record,files=prepare(root,aid,candidate,version,'verified-local-directory',str(destination),decision,for_delivery=True)
    known = _known_completion(root, record)
    target=Path(record['publication']['channel'])
    delivered_at, witness = None, None
    if 'fixed_at' in record['source']:
        try:
            delivered_at, witness = _local_calendar_delivery(root, known, files)
        except (OSError, KeyboardInterrupt):
            raise CatalogError('PUBLICATION_RECOVERY_REQUIRED', [str(target), record['version']]) from None
    else:
        if target.exists() and not life.tree_matches(target,files):raise CatalogError('FIXED_VERSION_EXISTS',[str(target)])
        if not target.exists():
            if known['status'] != 'released':
                _check_delivery_guide(files['adoption.md'])
            life.put_new_tree(target,files)
        if not life.tree_matches(target,files):raise CatalogError('PUBLICATION_DELIVERY_CHANGED',[str(target)])
    receipt = known['publication'].get('receipt') or _receipt(
        record, record['publication']['assets'], None, str(target), delivered_at)
    _complete(root, record, receipt)
    result = {
        'released': reference(record), 'delivery_verified': True, 'channel': str(target)
    }
    if delivered_at is not None:
        result['delivered_at'] = receipt['delivered_at']
    result = sync_after_decision(root, aid, result)
    if witness is not None:
        try:
            witness.unlink(missing_ok=True)
        except (OSError, KeyboardInterrupt):
            result.setdefault('error', 'PUBLICATION_RECOVERY_REQUIRED')
            result['pending_delivery_witness'] = str(witness)
            result.setdefault('retry', {'action':'publish', 'agreement_id':aid, 'version':record['version']})
    return result


def _remote_assets(backend, release, expected, allow_missing=False, *, public=False):
    from .github import validate_asset
    assets=backend.assets(release)
    if not isinstance(assets,list):raise CatalogError('GITHUB_RESPONSE_INVALID')
    by_name={}
    for asset in assets:
        validate_asset(asset)
        name=asset.get('name')
        if name in by_name or name not in expected:raise CatalogError('PUBLICATION_ASSET_CONFLICT')
        by_name[name]=asset
    missing=set(expected)-set(by_name)
    if missing and not allow_missing:raise CatalogError('PUBLICATION_ASSET_MISSING',sorted(missing))
    for name,asset in by_name.items():
        content=backend.download_public(asset) if public else backend.download(asset)
        if not isinstance(content,bytes):raise CatalogError('GITHUB_RESPONSE_INVALID')
        if sha256(content)!=expected[name]:raise CatalogError('PUBLICATION_ASSET_CONFLICT',[name])
    return by_name


def _github_delivery_time(release, assets):
    """Only attribute a date when both bounds for the complete public set agree."""
    published = _time(release.get('published_at'))
    lower = upper = published
    for asset in assets.values():
        if asset.get('state') != 'uploaded':
            raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [asset['name']])
        created = _time(asset.get('created_at'))
        updated = _time(asset.get('updated_at'))
        if updated < created:
            raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [asset['name']])
        lower = max(lower, created)
        upper = max(upper, updated)
    if calendar_versions.day(lower) != calendar_versions.day(upper):
        raise CatalogError('PUBLICATION_TIME_UNCERTAIN', [release['tag_name']])
    return upper


def _committed_registry(root, record, backend):
    catalog=Catalog(root);commit=gitstore.head(root)
    selected=catalog.select(record['agreement_id'],record['version'])
    if _record(selected)!=record:raise CatalogError('PUBLICATION_RECORD_CONFLICT',[selected['_manifest']])
    pending=[selected];seen=set();families=set();contents={};tags={};untagged_sources=set()
    control_paths=['repository.json']
    if catalog.migration is not None:
        control_paths.append(catalog.repository['migration'])
        untagged_sources.add(catalog.migration['retained_history']['commit'])
    for rel in control_paths:
        content=catalog.inputs[rel]
        try:committed=gitstore.read_blob(root,commit,rel)
        except CatalogError:raise CatalogError('PUBLICATION_REGISTRY_NOT_COMMITTED',[rel]) from None
        if committed!=content:raise CatalogError('PUBLICATION_REGISTRY_NOT_COMMITTED',[rel])
        contents[rel]=content
    while pending:
        entry=pending.pop();rel=entry['_manifest']
        if rel in seen:continue
        seen.add(rel)
        content=catalog.inputs[rel]
        try:committed=gitstore.read_blob(root,commit,rel)
        except CatalogError:raise CatalogError('PUBLICATION_REGISTRY_NOT_COMMITTED',[rel]) from None
        if committed!=content:raise CatalogError('PUBLICATION_REGISTRY_NOT_COMMITTED',[rel])
        contents[rel]=content
        # Preserved candidates and revision bases must be usable after cloning
        # the published registry, including their independently pinned tags.
        if rel!=selected['_manifest'] and entry['source']['tag'] is not None:
            tags[entry['source']['tag']]=(entry['source']['commit'], 'fixed_at' in entry['source'])
        if entry['source']['tag'] is None:untagged_sources.add(entry['source']['commit'])
        base=entry['source'].get('snapshot',{}).get('agreement',{}).get('base')
        if base is not None:pending.append(catalog.resolve(base))
        publication=entry.get('publication')
        if publication is not None:
            pending.extend(e for e in catalog.entries if e['agreement_id']==entry['agreement_id']
                           and e['status']=='candidate' and e['_package_sha256']==publication['decision']['candidate_sha256'])
        aid=entry['agreement_id']
        if aid not in families:
            families.add(aid);metadata_path=f'agreements/{aid}/agreement.json'
            try:
                metadata_content=gitstore.read_blob(root,commit,metadata_path)
                metadata=parse_json(metadata_content)
            except (CatalogError,ValueError,UnicodeError):
                raise CatalogError('PUBLICATION_REGISTRY_NOT_COMMITTED',[metadata_path]) from None
            if (not isinstance(metadata,dict) or metadata.get('agreement_id')!=aid
                    or metadata_content!=catalog.inputs.get(metadata_path)):
                raise CatalogError('PUBLICATION_REGISTRY_NOT_COMMITTED',[metadata_path])
            contents[metadata_path]=metadata_content
            for key in ('base','recommended'):
                if metadata.get(key) is not None:pending.append(catalog.resolve(metadata[key]))
    for rel,content in sorted(contents.items()):backend.verify_registry(commit,rel,content)
    for source_commit in sorted(untagged_sources):backend.verify_source(source_commit)
    if catalog.migration is not None:
        retained=catalog.migration['retained_history']
        backend.verify_history_ref(retained['ref'],retained['commit'])
    for tag,(expected, calendar) in sorted(tags.items()):
        if calendar:
            backend.ensure_annotated_tag(root, tag, expected, create=False)
            continue
        actual=backend.tag_commit(tag)
        if actual is None:raise CatalogError('PUBLICATION_DEPENDENCY_TAG_NOT_PUSHED',[tag])
        if actual!=expected:raise CatalogError('PUBLICATION_TAG_CONFLICT',[tag])
    return commit


def publish_github(root, aid, candidate, version, repository, decision, backend=None):
    with _delivery_guard(root, aid):
        return _publish_github(root, aid, candidate, version, repository, decision, backend)


def _publish_github(root, aid, candidate, version, repository, decision, backend):
    from .github import GitHub, validate_release
    backend=backend or GitHub(repository)
    record,files=prepare(root,aid,candidate,version,'github-release',repository,decision,for_delivery=True)
    known = _known_completion(root, record)
    _committed_registry(root,record,backend)
    backend.require_public_repository()
    tag,commit=record['source']['tag'],record['source']['commit']
    calendar = 'fixed_at' in record['source']
    version = record['version']
    release=backend.release(tag)
    if release is not None:
        validate_release(release)
    if release is None and known['status']=='released':
        raise CatalogError('PUBLICATION_NOT_PUBLIC')
    if known['status'] != 'released' and (release is None or release.get('draft') is True):
        source = record['source']
        _check_delivery_guide(gitstore.read_blob(root, source['commit'], source['files']['adoption.md'],
                                                record['files']['adoption.md']))
    if calendar and (release is None or release.get('draft') is True):
        _check_delivery_day(version, calendar_versions.now())
    create_tag = known['status'] != 'released' and (release is None or release.get('draft') is True)
    if calendar:
        backend.ensure_annotated_tag(root, tag, commit, create=create_tag)
    elif create_tag:
        backend.ensure_tag(tag,commit)
    elif backend.tag_commit(tag) != commit:
        raise CatalogError('PUBLICATION_TAG_CONFLICT', [tag])
    if release is None:
        release=backend.create_draft(tag,commit,f'{record["display_name"]} {version}',record.get('notes',''))
    validate_release(release)
    if release.get('tag_name')!=tag:raise CatalogError('PUBLICATION_RELEASE_CONFLICT')
    # If a published release disappears, a retry must not create a new publication silently.
    if known['status']=='released':
        expected_id=known['publication']['receipt']['release_id']
        if release.get('id')!=expected_id or release.get('draft') is not False:
            raise CatalogError('PUBLICATION_RELEASE_CONFLICT')
    expected=record['publication']['assets']
    if release.get('draft') is True:
        existing=_remote_assets(backend,release,expected,allow_missing=True)
        missing=set(expected)-set(existing)
        for name in sorted(missing):backend.upload(tag,name,files[name])
        _remote_assets(backend,release,expected)
        if calendar:
            _check_delivery_day(version, calendar_versions.now())
        validate_release(backend.publish(release))
    release_id=release['id']
    release=backend.release(tag)
    if release is None:raise CatalogError('PUBLICATION_NOT_PUBLIC')
    validate_release(release)
    if release['draft'] is not False:raise CatalogError('PUBLICATION_NOT_PUBLIC')
    if release['tag_name']!=tag or release['id']!=release_id:raise CatalogError('PUBLICATION_RELEASE_CONFLICT')
    if calendar:
        backend.ensure_annotated_tag(root, tag, commit, create=False)
    elif backend.tag_commit(tag)!=commit:
        raise CatalogError('PUBLICATION_TAG_CONFLICT')
    public_assets = _remote_assets(backend,release,expected,public=True)
    delivered_at = None
    if calendar:
        if known['status'] == 'released':
            delivered_at = _time(known['publication']['receipt']['delivered_at'])
        else:
            delivered_at = _github_delivery_time(release, public_assets)
            _check_delivery_day(version, delivered_at)
    receipt=known['publication'].get('receipt') or _receipt(record,expected,release['id'],release.get('html_url',''),delivered_at)
    _complete(root,record,receipt)
    result = {
        'released': reference(record), 'delivery_verified': True, 'channel': repository,
        'registry_sync_required': record['status'] != 'released',
        'release_id': release['id'], 'url': release.get('html_url', '')
    }
    if delivered_at is not None:
        result['delivered_at'] = receipt['delivered_at']
    return sync_after_decision(root, aid, result)


def verify_publication(root, aid, version, backend=None):
    from .github import GitHub, validate_release
    from . import lifecycle as life
    entry=Catalog(root).select(aid,version);record=_record(entry)
    if record['status']!='released':raise CatalogError('PUBLICATION_NOT_COMPLETE')
    pub=record['publication']
    if pub['method']=='verified-local-directory':
        # Reconstruct from the preserved candidate selected by the publication decision.
        candidates=[e for e in Catalog(root).entries if e['agreement_id']==aid and e['status']=='candidate'
                    and e['_package_sha256']==pub['decision']['candidate_sha256']]
        if len(candidates)!=1:raise CatalogError('PUBLICATION_CANDIDATE_MISSING')
        files=_files(candidates[0],version,pub['builder'],pub['decision'])
        if not life.tree_matches(Path(pub['channel']),files):raise CatalogError('PUBLICATION_DELIVERY_CHANGED')
        result = {'publication_verified':True, 'channel':pub['channel']}
        if 'delivered_at' in pub['receipt']:
            result['delivered_at'] = pub['receipt']['delivered_at']
        return result
    backend=backend or GitHub(pub['channel'])
    _committed_registry(root,record,backend)
    backend.require_public_repository()
    tag=record['source']['tag'];release=backend.release(tag)
    if release is None:raise CatalogError('PUBLICATION_NOT_PUBLIC')
    validate_release(release)
    if release['tag_name']!=tag or release.get('id')!=pub['receipt']['release_id'] or release.get('draft') is not False:
        raise CatalogError('PUBLICATION_NOT_PUBLIC')
    if 'fixed_at' in record['source']:
        backend.ensure_annotated_tag(root, tag, record['source']['commit'], create=False)
    elif backend.tag_commit(tag)!=record['source']['commit']:
        raise CatalogError('PUBLICATION_TAG_CONFLICT')
    _remote_assets(backend,release,pub['assets'],public=True)
    result = {'publication_verified':True,'registry_sync_verified':True,'channel':pub['channel']}
    if 'delivered_at' in pub['receipt']:
        result['delivered_at'] = pub['receipt']['delivered_at']
    return result


def _latest_entry(entries, aid):
    """Resolve a protocol's most recently completed, non-withdrawn release."""
    latest_at = None
    newest = []
    for entry in entries:
        if entry['agreement_id'] != aid or entry['status'] != 'released' or entry.get('withdrawal'):
            continue
        try:
            stamp = datetime.fromisoformat(entry['publication']['receipt']['verified_at'])
            if stamp.tzinfo is None:
                raise ValueError
            stamp = stamp.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            raise CatalogError('LATEST_RECEIPT_TIME_INVALID', [entry['_manifest']]) from None
        if latest_at is None or stamp > latest_at:
            latest_at, newest = stamp, [entry]
        elif stamp == latest_at:
            newest.append(entry)
    if not newest:
        return None
    if len(newest) != 1:
        raise CatalogError('LATEST_RELEASE_ORDER_AMBIGUOUS', sorted(e['_manifest'] for e in newest))
    return newest[0]


def expected_latest(catalog, aid):
    entry = _latest_entry(catalog.entries, aid)
    if entry is None:
        return None, None
    pub = entry['publication']
    # Catalog has verified this release against its fixed candidate and receipt.
    files = _files(entry, entry['version'], pub['builder'], pub['decision'])
    if sha256(files['manifest.json']) != pub['manifest_sha256']:
        raise CatalogError('PUBLICATION_MANIFEST_MISMATCH', [entry['_manifest']])
    return reference(entry), files


def sync_latest(root, aid):
    with _delivery_guard(root, aid):
        return _sync_latest(root, aid)


def _sync_latest(root, aid):
    from . import lifecycle as life
    from .latest import update_latest
    target = life.folder(root, aid) / 'latest'
    catalog = Catalog(root)
    if not any(m['agreement_id'] == aid for m in catalog.agreements.values()):
        raise CatalogError('AGREEMENT_NOT_FOUND', [aid])
    ref, files = expected_latest(catalog, aid)
    if ref is not None:
        selected = catalog.resolve(ref)
        if retained_withdrawal(root, selected) is not None:
            raise CatalogError('LATEST_WITHDRAWAL_NOT_IN_CHECKOUT', [selected['_manifest']])
    known = {e['publication']['manifest_sha256'] for e in catalog.entries
             if e['agreement_id'] == aid and e['status'] == 'released'}
    return {'latest': ref, 'latest_updated': update_latest(target, files, known)}
