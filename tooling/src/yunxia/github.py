"""Explicit GitHub release transport. No implicit tag creation or asset replacement."""
import json
import base64
import re
import subprocess
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener
from uuid import uuid4
from . import gitstore
from .common import CatalogError, parse_json, valid_relative_path


def validate_release(value):
    if (not isinstance(value, dict) or type(value.get('id')) is not int or value['id'] <= 0
            or not isinstance(value.get('tag_name'), str) or not value['tag_name'].strip()
            or type(value.get('draft')) is not bool
            or not isinstance(value.get('html_url'), str) or not value['html_url'].strip()):
        raise CatalogError('GITHUB_RESPONSE_INVALID')
    return value


def validate_asset(value):
    if (not isinstance(value, dict) or type(value.get('id')) is not int or value['id'] <= 0
            or not isinstance(value.get('name'), str) or not value['name']):
        raise CatalogError('GITHUB_RESPONSE_INVALID')
    return value


class GitHub:
    def __init__(self, repository):
        if not isinstance(repository, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
            raise CatalogError('GITHUB_REPOSITORY_INVALID')
        self.repository = repository
        self.base = 'repos/' + repository

    def verify_origin(self, root):
        result = gitstore.run(root, ['remote', 'get-url', 'origin'], False)
        if result.returncode:
            raise CatalogError('PUBLICATION_ORIGIN_MISMATCH')
        self._check_origin_url(result.stdout.decode().strip())

    def _check_origin_url(self, origin):
        # Git's scp-style SSH URL has no scheme. Parse its URI equivalent.
        origin = re.sub(r'^git@github\.com:', 'ssh://git@github.com/', origin, flags=re.I)
        try:
            url = urlsplit(origin)
            address = (url.scheme, url.hostname, url.port)
            github = address in {('https', 'github.com', None), ('https', 'github.com', 443),
                                 ('ssh', 'github.com', None), ('ssh', 'github.com', 22),
                                 ('ssh', 'ssh.github.com', 443)}
            path = url.path.removesuffix('/').casefold()
            target = '/' + self.repository.casefold()
            matches = github and not url.query and not url.fragment and path in (target, target + '.git')
        except ValueError:
            matches = False
        if not matches:
            raise CatalogError('PUBLICATION_ORIGIN_MISMATCH', [self.repository])

    def ensure_annotated_tag(self, root, tag, commit, *, create):
        """Preserve the reservation annotation when making its one Git ref public."""
        gitstore.verify_tag(root, tag, commit)
        ref = 'refs/tags/' + tag
        expected = gitstore.run(root, ['rev-parse', '--verify', ref+'^{tag}']).stdout.decode().strip()
        if gitstore.run(root, ['rev-parse', '--verify', expected+'^{commit}']).stdout.decode().strip() != commit:
            raise CatalogError('PUBLICATION_TAG_CONFLICT', [tag])
        endpoint = self.base + '/git/ref/tags/' + quote(tag, safe='/')
        remote = self.api(endpoint, missing=True)
        if remote is None and create:
            self.verify_source(commit)
            self.verify_origin(root)
            # Git can configure several push destinations independently of fetch.
            destinations = gitstore.run(root, ['remote','get-url','--push','--all','origin']).stdout.decode().splitlines()
            if len(destinations) != 1:
                raise CatalogError('PUBLICATION_ORIGIN_MISMATCH', [self.repository])
            self._check_origin_url(destinations[0])
            # A one-use pushInsteadOf expansion binds the already resolved URL.
            # The URL may carry credentials. Supply it through process config
            # and keep both the checked destination and object fixed for the push.
            destination = 'yunxia-publish-' + uuid4().hex
            gitstore.run(root, ['-c','credential.https://github.com.helper=!gh auth git-credential',
                                'push','--no-verify','--no-follow-tags','--recurse-submodules=no',
                                destination,expected+':'+ref], check=False,
                         config={f'url.{destinations[0]}.pushInsteadOf': destination})
            # A request may have taken effect despite a transport error.
            remote = self.api(endpoint, missing=True)
        if remote is None:
            raise CatalogError('PUBLICATION_DEPENDENCY_TAG_NOT_PUSHED', [tag])
        obj = remote.get('object') if isinstance(remote, dict) else None
        if not isinstance(obj, dict) or remote.get('ref') != ref or obj.get('type') != 'tag' or obj.get('sha') != expected:
            raise CatalogError('PUBLICATION_TAG_CONFLICT', [tag])

    def require_public_repository(self):
        record = self.api(self.base)
        if not isinstance(record, dict) or record.get('visibility') != 'public':
            raise CatalogError('PUBLICATION_REPOSITORY_NOT_PUBLIC', [self.repository])

    def api(self, endpoint, method='GET', payload=None, missing=False, binary=False):
        command = ['gh', 'api', '--hostname', 'github.com', '--method', method, endpoint]
        if binary:
            command += ['-H', 'Accept: application/octet-stream']
        data = None
        if payload is not None:
            command += ['--input', '-']
            data = json.dumps(payload).encode()
        result = subprocess.run(command, input=data, capture_output=True)
        if result.returncode:
            try:
                error = parse_json(result.stdout)
            except (ValueError, UnicodeError):
                error = {}
            if missing and isinstance(error,dict) and str(error.get('status')) == '404':
                return None
            raise CatalogError('GITHUB_REQUEST_FAILED', [endpoint])
        if binary:
            return result.stdout
        try:
            response=parse_json(result.stdout)
            if not isinstance(response,(dict,list)):raise ValueError()
            return response
        except (ValueError, UnicodeError):
            raise CatalogError('GITHUB_RESPONSE_INVALID', [endpoint]) from None

    def verify_registry(self, commit, path, expected):
        record = self.api(self.base + '/contents/' + quote(path, safe='/') + '?ref=' + commit, missing=True)
        try:
            content = base64.b64decode(record['content'], validate=False) if isinstance(record,dict) and record.get('encoding') == 'base64' else None
        except (KeyError, ValueError, TypeError):
            content = None
        if content != expected:
            raise CatalogError('PUBLICATION_REGISTRY_NOT_PUSHED', [path])

    def verify_source(self, commit):
        record=self.api(self.base+'/git/commits/'+commit,missing=True)
        if record is None:raise CatalogError('PUBLICATION_SOURCE_NOT_PUSHED',[commit])
        if not isinstance(record,dict) or record.get('sha')!=commit:
            raise CatalogError('GITHUB_RESPONSE_INVALID')

    def verify_history_ref(self, ref, commit):
        """A readable SHA alone does not make preserved history cloneable."""
        if (not isinstance(ref,str) or not ref.startswith('refs/heads/history/')
                or not valid_relative_path(ref)
                or not isinstance(commit,str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',commit)):
            raise CatalogError('GITHUB_REFERENCE_INVALID')
        record=self.api(self.base+'/git/ref/'+quote(ref[len('refs/'):],safe='/'),missing=True)
        if record is None:raise CatalogError('PUBLICATION_HISTORY_NOT_PUSHED',[ref])
        obj=record.get('object') if isinstance(record,dict) else None
        if (not isinstance(obj,dict) or record.get('ref')!=ref or obj.get('type')!='commit'
                or not isinstance(obj.get('sha'),str) or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})',obj['sha'])):
            raise CatalogError('GITHUB_RESPONSE_INVALID')
        if obj['sha']!=commit:raise CatalogError('PUBLICATION_HISTORY_CONFLICT',[ref])

    def tag_commit(self, tag):
        result = self.api(self.base + '/git/ref/tags/' + quote(tag, safe='/'), missing=True)
        if result is None:
            return None
        if not isinstance(result,dict):raise CatalogError('GITHUB_RESPONSE_INVALID')
        obj = result.get('object', {})
        for _ in range(8):
            if not isinstance(obj,dict):raise CatalogError('GITHUB_RESPONSE_INVALID')
            if obj.get('type') == 'commit':
                if not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', str(obj.get('sha'))):
                    raise CatalogError('GITHUB_RESPONSE_INVALID')
                return obj['sha']
            if obj.get('type') != 'tag' or not re.fullmatch(r'[0-9a-f]{40,64}', str(obj.get('sha'))):
                break
            record=self.api(self.base + '/git/tags/' + obj['sha'])
            if not isinstance(record,dict):raise CatalogError('GITHUB_RESPONSE_INVALID')
            obj=record.get('object', {})
        raise CatalogError('GITHUB_TAG_INVALID')

    def ensure_tag(self, tag, commit):
        actual = self.tag_commit(tag)
        if actual is None:
            # The source object must already have been pushed by the maintainer.
            self.verify_source(commit)
            self.api(self.base + '/git/refs', 'POST', {'ref': 'refs/tags/' + tag, 'sha': commit})
            actual = self.tag_commit(tag)
        if actual != commit:
            raise CatalogError('PUBLICATION_TAG_CONFLICT')

    def release(self, tag):
        # Listing also sees draft releases, which the tags endpoint may omit.
        page = 1
        while True:
            entries = self.api(self.base + f'/releases?per_page=100&page={page}')
            if not isinstance(entries, list) or any(not isinstance(row,dict) for row in entries):
                raise CatalogError('GITHUB_RESPONSE_INVALID')
            for row in entries:validate_release(row)
            matches = [row for row in entries if row.get('tag_name') == tag]
            if len(matches) > 1:
                raise CatalogError('PUBLICATION_RELEASE_CONFLICT')
            if matches:
                return validate_release(matches[0])
            if len(entries) < 100:
                return None
            page += 1

    def create_draft(self, tag, commit, title, notes):
        return validate_release(self.api(self.base + '/releases', 'POST', {
            'tag_name': tag, 'target_commitish': commit, 'name': title,
            'body': notes, 'draft': True, 'prerelease': False, 'make_latest': 'false'}))

    def assets(self, release):
        validate_release(release)
        result = []
        page = 1
        while True:
            rows = self.api(self.base + f"/releases/{release['id']}/assets?per_page=100&page={page}")
            if not isinstance(rows, list) or any(not isinstance(row,dict) for row in rows):
                raise CatalogError('GITHUB_RESPONSE_INVALID')
            result.extend(validate_asset(row) for row in rows)
            if len(rows) < 100:
                return result
            page += 1

    def download(self, asset):
        validate_asset(asset)
        return self.api(self.base + f"/releases/assets/{asset['id']}", binary=True)

    def download_public(self, asset):
        validate_asset(asset)
        url = f"https://api.github.com/{self.base}/releases/assets/{asset['id']}"
        request = Request(url, headers={'Accept': 'application/octet-stream', 'User-Agent': 'YunXia'})
        # Use a fresh opener without gh credentials, cookies or application auth handlers.
        try:
            with build_opener().open(request, timeout=30) as response:
                return response.read()
        except (OSError, HTTPException):
            raise CatalogError('PUBLICATION_PUBLIC_DOWNLOAD_FAILED', [asset['name']]) from None

    def upload(self, tag, name, content):
        with tempfile.TemporaryDirectory(prefix='yunxia-upload-') as folder:
            path = Path(folder)/name
            path.write_bytes(content)
            result = subprocess.run(['gh', 'release', 'upload', tag, str(path), '--repo', 'github.com/'+self.repository], capture_output=True)
            if result.returncode:
                # An upload may already have succeeded. The caller must query on retry.
                raise CatalogError('GITHUB_UPLOAD_UNCERTAIN', [name])

    def publish(self, release):
        validate_release(release)
        return validate_release(self.api(self.base + f"/releases/{release['id']}", 'PATCH', {'draft': False, 'make_latest': 'false'}))
