"""Read-only validation for distinct tool and protocol repositories."""
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote
from .catalog import Catalog
from .common import CatalogError, read_json
from .lifecycle import inspect, tree_matches
from . import gitstore, publication


def _check_latest(root, catalog, aid, transaction_paths):
    rel = 'agreements/' + aid + '/latest'
    path = root / rel
    try:
        _, files = publication.expected_latest(catalog, aid)
    except CatalogError as exc:
        return {'code': exc.code, 'paths': exc.paths, 'path': rel}
    try:
        if files is None:
            matches = not path.is_symlink() and not path.exists()
        else:
            matches = tree_matches(path, files)
    except (CatalogError, OSError):
        matches = False
    if not matches or any(p.is_symlink() or p.exists() for p in transaction_paths):
        return {'code': 'LATEST_SYNC_REQUIRED', 'path': rel,
                'retry': {'action': 'sync-latest', 'agreement_id': aid}}


def _document_paths(base, excluded):
    """Skip private transaction trees before enumerating any of their contents."""
    for directory, children, files in os.walk(base):
        parent = Path(directory)
        children[:] = [name for name in children if name not in ('__pycache__', '.DS_Store')
                       and parent/name not in excluded]
        for name in children + files:
            path = parent/name
            if name not in ('__pycache__', '.DS_Store') and path not in excluded:
                yield path


def check(root, run_tests=False, *, scope='tool'):
    gitstore.require_root(root)
    errors=[];links=0;agreements=[]
    excluded_latest_paths = set()
    if scope == 'protocol':
        catalog=Catalog(root)
        for rel, metadata in catalog.agreements.items():
            result=inspect(root,metadata['agreement_id'])
            agreements.append({'id':metadata['agreement_id'],'stage':result['agreement']['stage'],
                               'review_current_and_approved':result['review_current_and_approved']})
            aid = metadata['agreement_id']
            folder = root/'agreements'/aid
            transaction_paths = (folder/'.yunxia-latest-transaction.json', folder/'.yunxia-latest-previous')
            excluded_latest_paths.update(transaction_paths)
            latest_error = _check_latest(root, catalog, aid, transaction_paths)
            if latest_error:
                errors.append(latest_error)
                excluded_latest_paths.add(root / latest_error['path'])
        directories=('docs','agreements','registry','provenance')
        root_files=('README.md','AGENTS.md','repository.json','toolchain.lock.json')
        lock=root/'toolchain.lock.json'
        if lock.exists() and not lock.is_symlink():
            data=read_json(lock)
            if (not isinstance(data,dict) or set(data)!={'format_version','repository','commit'}
                    or type(data['format_version']) is not int or data['format_version']!=1
                    or not isinstance(data['repository'],str) or not data['repository'].strip()
                    or not isinstance(data['commit'],str) or not gitstore.OID.fullmatch(data['commit'])):
                errors.append({'code':'TOOLCHAIN_LOCK_INVALID'})
    elif scope == 'tool':
        from .sources import load_catalog
        catalog=load_catalog(root)
        directories=('docs','tooling','skills')
        root_files=('README.md','AGENTS.md','CHANGELOG.md','sources.lock.json')
        tracked=gitstore.run(root,['ls-files','--','repositories']).stdout.decode().splitlines()
        if tracked:errors.append({'code':'NESTED_REPOSITORY_TRACKED','paths':tracked})
        # check-ignore does not accept Git's literal pathspec mode; this path is
        # a fixed repository-relative constant, not user-supplied path syntax.
        if gitstore.run(root,['--no-literal-pathspecs','check-ignore','--quiet','--no-index','--','repositories/'],False).returncode:
            errors.append({'code':'NESTED_REPOSITORY_NOT_IGNORED','path':'repositories/'})
        for forbidden in ('agreements','registry','repository.json'):
            if (root/forbidden).exists():errors.append({'code':'PROTOCOL_CONTENT_IN_TOOL_REPOSITORY','path':forbidden})
    else:
        raise CatalogError('CHECK_SCOPE_INVALID')
    paths=[]
    for name in root_files:
        path=root/name
        if path.is_symlink():
            errors.append({'code':'SOURCE_SYMLINK','path':name})
        else:
            paths.append(path)
    for directory in directories:
        base=root/directory
        if base.is_symlink():
            errors.append({'code':'SOURCE_SYMLINK','path':directory})
            continue
        for p in _document_paths(base, excluded_latest_paths):
            if p.is_symlink():errors.append({'code':'SOURCE_SYMLINK','path':str(p.relative_to(root))});continue
            if p.is_file():paths.append(p)
    for p in paths:
        if not p.is_file():continue
        if p.suffix=='.json':
            try:read_json(p)
            except CatalogError:errors.append({'code':'INVALID_JSON','path':str(p.relative_to(root))})
        if p.suffix!='.md':continue
        try:
            markdown = p.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            errors.append({'code':'INVALID_MARKDOWN_ENCODING','path':str(p.relative_to(root))})
            continue
        content=re.sub(r'```[\s\S]*?```','',markdown)
        for target in re.findall(r'(?<!!)\[[^\]]+\]\(([^)]+)\)',content):
            target=target.strip('<>').split('#')[0]
            if not target or re.match(r'[A-Za-z][A-Za-z0-9+.-]*:',target):continue
            resolved=(p.parent/unquote(target)).resolve()
            if not resolved.exists():errors.append({'code':'BROKEN_LINK','path':str(p.relative_to(root)),'target':target})
            links+=1
    code=None
    if run_tests:
        code=0
        for suite in ('tooling/tests','tooling/integration'):
            result=subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',suite,'-v'],cwd=root,capture_output=True,text=True)
            sys.stderr.write(result.stderr)
            if result.returncode:
                code=result.returncode;errors.append({'code':'TEST_FAILURE','suite':suite})
    return {'valid':not errors,'scope':scope,'agreements':agreements,'fixed_snapshots':len(catalog.entries),
            'formal_releases':sum(e['status']=='released' for e in catalog.entries),
            'local_links_checked':links,'tests_exit_code':code,'errors':errors}
