"""Exact Git object reads. No checkout, filters, historical code or rewritten ancestry."""
import os
import re
import subprocess
from pathlib import Path
from .common import CatalogError, valid_relative_path, sha256

OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
MAX_BLOB = 64 * 1024 * 1024


def run(root, args, check=True, *, config=None):
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1', GIT_GRAFT_FILE=os.devnull)
    if config:
        env['GIT_CONFIG_COUNT'] = str(len(config))
        for i, (key, value) in enumerate(config.items()):
            env[f'GIT_CONFIG_KEY_{i}'] = key
            env[f'GIT_CONFIG_VALUE_{i}'] = value
    result = subprocess.run(['git','--no-replace-objects','--literal-pathspecs','-C',str(root),*args],
                            capture_output=True, env=env)
    if check and result.returncode:
        raise CatalogError('GIT_OPERATION_FAILED', [args[0]])
    return result


def require_root(root):
    """Never let a missing nested repository fall back to its containing Git tree."""
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise CatalogError('GIT_REPOSITORY_ROOT_REQUIRED', [str(root)])
    result = run(root, ['rev-parse', '--show-toplevel'], False)
    if result.returncode or Path(os.fsdecode(result.stdout.removesuffix(b'\n'))).resolve() != root.resolve():
        raise CatalogError('GIT_REPOSITORY_ROOT_REQUIRED', [str(root)])
    return root


def head(root):
    value = run(root, ['rev-parse','--verify','HEAD^{commit}']).stdout.decode().strip()
    if not OID.fullmatch(value): raise CatalogError('GIT_COMMIT_INVALID')
    return value


def list_tree(root, commit, prefix=None):
    if not isinstance(commit,str) or not OID.fullmatch(commit):raise CatalogError('GIT_COMMIT_INVALID')
    args=['ls-tree','-rz',commit]
    if prefix is not None:
        if not valid_relative_path(prefix):raise CatalogError('GIT_PATH_INVALID')
        args+=['--',prefix]
    result={}
    for row in run(root,args).stdout.split(b'\0'):
        if not row:continue
        meta,path=row.split(b'\t',1)
        mode,kind,oid=meta.decode().split()
        result[path.decode('utf-8')]=(mode,kind,oid)
    return result


def read_blob(root, commit, path, expected=None):
    if not isinstance(commit,str) or not OID.fullmatch(commit): raise CatalogError('GIT_COMMIT_INVALID')
    if not valid_relative_path(path): raise CatalogError('GIT_PATH_INVALID', [str(path)])
    result = run(root, ['cat-file','-t',commit], False)
    if result.returncode or result.stdout.strip()!=b'commit':
        raise CatalogError('GIT_SOURCE_UNAVAILABLE', [commit])
    # Git's tree path lookup never follows symlinks or gitlinks. Literal pathspecs
    # prevent wildcard interpretation; -l supplies blob size without another call.
    rows = run(root, ['ls-tree','-lz',commit,'--',path]).stdout.split(b'\0')
    matches=[]
    for row in rows:
        if not row:continue
        meta,name=row.split(b'\t',1)
        if name.decode('utf-8')==path:matches.append(meta.decode().split())
    if len(matches)!=1:raise CatalogError('GIT_SOURCE_UNAVAILABLE',[commit,path])
    mode,kind,oid,size=matches[0]
    if mode not in ('100644','100755') or kind!='blob':raise CatalogError('GIT_SOURCE_NOT_REGULAR',[path])
    if int(size)>MAX_BLOB:raise CatalogError('GIT_SOURCE_TOO_LARGE',[path])
    content = run(root,['cat-file','blob',oid]).stdout
    if content.startswith(b'version https://git-lfs.github.com/spec/v1\n'):
        raise CatalogError('GIT_LFS_UNSUPPORTED',[path])
    if expected is not None and sha256(content)!=expected:
        raise CatalogError('GIT_SOURCE_HASH_MISMATCH',[path])
    return content


def validate_tag(tag):
    if not isinstance(tag,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*/v[A-Za-z0-9][A-Za-z0-9._-]*',tag):
        raise CatalogError('GIT_TAG_INVALID')


def tag_commit(root, tag):
    """Resolve an existing fixed tag without recreating its object or annotation."""
    validate_tag(tag)
    result=run(root,['rev-parse','--verify','refs/tags/'+tag+'^{commit}'],False)
    if result.returncode:
        if run(root,['show-ref','--verify','--quiet','refs/tags/'+tag],False).returncode==0:
            raise CatalogError('GIT_TAG_CONFLICT',[tag])
        return None
    value=result.stdout.decode().strip()
    if not OID.fullmatch(value):raise CatalogError('GIT_TAG_CONFLICT',[tag])
    return value


def verify_tag(root, tag, commit):
    if not isinstance(commit,str) or not OID.fullmatch(commit): raise CatalogError('GIT_COMMIT_INVALID')
    actual=tag_commit(root,tag)
    if actual is None: raise CatalogError('GIT_TAG_MISSING',[tag])
    if actual!=commit: raise CatalogError('GIT_TAG_CONFLICT',[tag])
    return True


def _intent_tags(root, ref):
    # Annotated tags carry an allocation receipt. Lightweight tags and other
    # objects still occupy the name, but do not prove that this caller owns it.
    fields = ('%(refname:lstrip=2)%00%(objecttype)%00%(objectname)%00%(*objecttype)%00'
              '%(*objectname)%00%(contents:size)%00%(contents:lines=1)')
    refs = {}
    for row in run(root, ['for-each-ref', '--format='+fields, ref]).stdout.split(b'\n'):
        if not row:
            continue
        name, kind, oid, inner_kind, inner_oid, size, first_line = row.split(b'\0', 6)
        message = None
        if kind == b'tag' and inner_kind == b'commit' and int(size) in (len(first_line), len(first_line)+1):
            message = first_line.decode('utf-8', errors='surrogateescape')
        commit = inner_oid if kind == b'tag' else oid
        refs[name.decode('utf-8', errors='surrogateescape')] = commit.decode(), message
    return refs


def tagged_intents(root, aid):
    validate_tag(f'{aid}/v0')
    return _intent_tags(root, f'refs/tags/{aid}/')


def tagged_intent(root, tag):
    validate_tag(tag)
    return _intent_tags(root, 'refs/tags/'+tag).get(tag)


def _tagger_config(root):
    """Resolve Git's committer identity without importing user config into tag writes."""
    identity_env = {'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_NOSYSTEM',
                    'GIT_COMMITTER_NAME', 'GIT_COMMITTER_EMAIL'}
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') or k in identity_env}
    result = subprocess.run(['git', '-C', str(root), 'var', 'GIT_COMMITTER_IDENT'],
                            env=env, capture_output=True)
    ident = re.fullmatch(rb'([^\r\n<>]+) <([^\r\n<>]+)> -?[0-9]+ [+-][0-9]{4}\n?', result.stdout)
    if result.returncode or ident is None:
        raise CatalogError('GIT_TAGGER_IDENTITY_REQUIRED')
    return ['-c', 'committer.name=' + os.fsdecode(ident[1]),
            '-c', 'committer.email=' + os.fsdecode(ident[2])]


def create_intent_tag(root, tag, commit, message):
    """Atomically reserve a tag in the shared Git repository; return its owner."""
    validate_tag(tag)
    if not isinstance(commit, str) or not OID.fullmatch(commit):
        raise CatalogError('GIT_COMMIT_INVALID')
    if not isinstance(message, str) or not message or any(c in message for c in '\n\r\0'):
        raise CatalogError('GIT_TAG_INVALID')
    existing = tagged_intent(root, tag)
    if existing is not None:
        return existing
    result = run(root, [*_tagger_config(root), '-c', 'tag.gpgSign=false', 'tag', '-a', '--cleanup=verbatim',
                        tag, commit, '-m', message], check=False)
    owner = tagged_intent(root, tag)
    if owner is None:
        raise CatalogError('GIT_OPERATION_FAILED', ['tag'])
    if not result.returncode and owner != (commit, message):
        raise CatalogError('GIT_TAG_CONFLICT', [tag])
    return owner


def ensure_tag(root, tag, commit):
    validate_tag(tag)
    if not isinstance(commit,str) or not OID.fullmatch(commit): raise CatalogError('GIT_COMMIT_INVALID')
    exists=tag_commit(root,tag) is not None
    if not exists:
        run(root,[*_tagger_config(root),'-c','tag.gpgSign=false','tag','-a',tag,commit,'-m','Fixed protocol version '+tag])
    verify_tag(root,tag,commit)
    return {'tag':tag,'commit':commit,'created':not exists}
