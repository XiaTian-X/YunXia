"""Maintain the unpacked latest release beside an agreement's working material."""
from contextlib import contextmanager
import hashlib
import os
import stat
from pathlib import Path

from .common import CatalogError, atomic_create, exclusive_guard, json_bytes, parse_json, sha256
from .lifecycle import put_new_tree


def _exists(path):
    return os.path.lexists(path)


def _conflict(path):
    raise CatalogError('LATEST_DIRECTORY_CONFLICT', [str(path)])


def _manifest(raw, aid):
    try:
        document = parse_json(raw)
        hashes = document['files']
        valid = (document['agreement']['agreement_id'] == aid and isinstance(hashes, dict)
                 and hashes and 'manifest.json' not in hashes
                 and all(isinstance(k, str) and k not in ('.', '..') and Path(k).name == k
                         and k and '\\' not in k and isinstance(v, str) for k, v in hashes.items()))
    except (ValueError, KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise CatalogError('LATEST_MANIFEST_INVALID')
    return dict(hashes, **{'manifest.json': sha256(raw)})


@contextmanager
def _open_regular(path):
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        _conflict(path)
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
            _conflict(path)
        yield stream
        finished = os.fstat(stream.fileno())
    if ((opened.st_mode, opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns)
            != (finished.st_mode, finished.st_size, finished.st_mtime_ns, finished.st_ctime_ns)):
        _conflict(path)
    if not os.path.samestat(finished, path.lstat()):
        _conflict(path)


def _check_hash(path, expected):
    with _open_regular(path) as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            _conflict(path)


def _check_tree(directory, hashes, *, partial=False):
    if not stat.S_ISDIR(directory.lstat().st_mode):
        _conflict(directory)
    names = {p.name for p in directory.iterdir()}
    if names - hashes.keys() or (not partial and names != hashes.keys()):
        _conflict(directory)
    for name in sorted(names):
        path = directory/name
        _check_hash(path, hashes[name])
    return names


def _known_manifest(directory, aid, known, *, partial=False):
    if not stat.S_ISDIR(directory.lstat().st_mode) or not _exists(directory/'manifest.json'):
        _conflict(directory)
    with _open_regular(directory/'manifest.json') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() not in known:
            _conflict(directory)
        stream.seek(0)
        hashes = _manifest(stream.read(), aid)
    _check_tree(directory, hashes, partial=partial)
    return hashes


def _discard_previous(previous, hashes):
    # A retry may follow interruption between unlinks. Never discard an extra or
    # edited entry as part of cleanup.
    names = _check_tree(previous, hashes, partial=True)
    # Keep the registered file map available until all other files have gone.
    for name in sorted(names, key=lambda name: (name == 'manifest.json', name)):
        path = previous/name
        _check_hash(path, hashes[name])
        path.unlink()
    previous.rmdir()


def _recover(target, journal, previous, known):
    if not _exists(journal):
        if _exists(previous):
            _conflict(previous)
        return
    try:
        with _open_regular(journal) as stream:
            if os.fstat(stream.fileno()).st_size > 512:
                _conflict(journal)
            intent = parse_json(stream.read(513))
        if set(intent) != {'before', 'after'}:
            raise ValueError()
        before = intent['before']
        after = intent['after']
        if before not in known or (after is not None and after not in known):
            raise ValueError()
    except (ValueError, KeyError, AttributeError, TypeError):
        _conflict(journal)
    if _exists(previous):
        if not _exists(target) and after is not None:
            # Leave a changed previous tree at the recorded recovery location.
            _known_manifest(previous, target.parent.name, {before})
            previous.rename(target)
        else:
            if _exists(target):
                _known_manifest(target, target.parent.name, {after})
            if stat.S_ISDIR(previous.lstat().st_mode) and not any(previous.iterdir()):
                previous.rmdir()
            else:
                hashes = _known_manifest(previous, target.parent.name, {before}, partial=True)
                _discard_previous(previous, hashes)
    elif _exists(target):
        _known_manifest(target, target.parent.name, {before, after})
    elif after is not None:
        _conflict(journal)
    journal.unlink()


def update_latest(target: Path, files: dict[str, bytes] | None, known_manifests: set[str]) -> bool:
    """Install verified release bytes, or clear a previously verified mirror.

    The caller supplies manifest digests from completed releases of this one
    agreement, including withdrawn releases that may still be present on disk.
    """
    if target.name != 'latest' or target.parent.is_symlink():
        _conflict(target)
    journal = target.parent/'.yunxia-latest-transaction.json'
    previous = target.parent/'.yunxia-latest-previous'
    guard = target.parent/'.yunxia-latest.guard'
    if files is None and not any(_exists(p) for p in (target, journal, previous)):
        return False
    aid = target.parent.name
    after = None
    known = set(known_manifests)
    if files is not None:
        if not isinstance(files.get('manifest.json'), bytes):
            raise CatalogError('LATEST_MANIFEST_INVALID')
        hashes = _manifest(files['manifest.json'], aid)
        if {name: sha256(data) for name, data in files.items()} != hashes:
            raise CatalogError('LATEST_MANIFEST_INVALID')
        after = hashes['manifest.json']
        if after not in known:
            raise CatalogError('LATEST_MANIFEST_INVALID')
    if _exists(guard) and not stat.S_ISREG(guard.lstat().st_mode):
        _conflict(guard)
    with exclusive_guard(guard, code='LATEST_LOCKED', paths=[str(target)]):
        _recover(target, journal, previous, known)
        if not _exists(target):
            if files is None:
                return False
            put_new_tree(target, files)
            _check_tree(target, hashes)
            return True
        before_hashes = _known_manifest(target, aid, known)
        before = before_hashes['manifest.json']
        if before == after:
            return False
        atomic_create(journal, json_bytes({'before': before, 'after': after}))
        try:
            target.rename(previous)
            _check_tree(previous, before_hashes)
            if files is not None:
                put_new_tree(target, files)
                _check_tree(target, hashes)
        except BaseException:
            if _exists(previous) and not _exists(target):
                previous.rename(target)
            raise
        try:
            _discard_previous(previous, before_hashes)
        except BaseException:
            # If cleanup has not yet removed any original files, a failed
            # withdrawal can put the complete directory back, edits included.
            if (not _exists(target) and previous.is_dir() and not previous.is_symlink()
                    and before_hashes.keys() <= {p.name for p in previous.iterdir()}):
                previous.rename(target)
            raise
        journal.unlink()
        return True
