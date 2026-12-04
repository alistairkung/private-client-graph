"""Seed only the dedicated synthetic U8 folder using the isolated Drive operator grant."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import subprocess
from typing import Any

from httpx2 import Client, HTTPError

from private_client_graph.application.discovery.google import item_id
from private_client_graph.application.pdf_acquisition import extract_pdf_source
from private_client_graph.research.benchmark_v4 import load_workload

from .seed import DRIVE, FOLDER, PilotError, get, operator_token, require, save
from .u8_pdfs import CORPUS, COUNT, FOLDER_NAME, digest

ACCOUNT = 'pcg.synthetic.test@gmail.com'
_FIELDS = 'id,name,mimeType,parents,trashed,version,headRevisionId,appProperties,shared,sha256Checksum'
_UPLOAD = 'https://www.googleapis.com/upload/drive/v3/files'
_NAMESPACE = 'pcg-u8-pdf-v1'


def _create(http: Client, metadata: dict, media: bytes | None):
    if media is None:
        return http.post(DRIVE, json=metadata)
    boundary = b'pcg-u8-verified-pdf-upload'
    body = b'\r\n'.join([
        b'--' + boundary, b'Content-Type: application/json; charset=UTF-8', b'', json.dumps(metadata).encode(),
        b'--' + boundary, b'Content-Type: application/pdf', b'', media, b'--' + boundary + b'--', b'',
    ])
    return http.post(_UPLOAD, params={'uploadType': 'multipart'}, content=body,
                     headers={'Content-Type': 'multipart/related; boundary=' + boundary.decode()})


def _inventory(http: Client, query: str) -> list[dict]:
    result: list[dict] = []
    seen = set()
    cursor = ''
    for _ in range(20):
        params = {'q': query, 'fields': 'nextPageToken,incompleteSearch,files(id)', 'pageSize': '100'}
        if cursor:
            params['pageToken'] = cursor
        page = get(http, DRIVE, **params)
        require(not page.get('incompleteSearch'), 'Incomplete Drive inventory')
        result.extend(page.get('files', []))
        cursor = page.get('nextPageToken')
        if not cursor:
            return result
        require(cursor not in seen, 'Drive repeated a pagination token')
        seen.add(cursor)
    raise PilotError('Drive inventory exceeded its bound')


def _without_version(row: dict) -> dict:
    return {key: value for key, value in row.items() if key != 'version'}


class _Installation:
    def __init__(self, http: Client, directory: Path, operator_subject: str, corpus_digest: str):
        self.http = http
        self.path = directory / 'drive-manifest.json'
        identity = {'corpus': CORPUS, 'subject': operator_subject, 'email': ACCOUNT, 'corpus_digest': corpus_digest}
        self.state: dict[str, Any] = (json.loads(self.path.read_text()) if self.path.exists()
                                      else identity | {'objects': {}})
        require(all(self.state.get(key) == value for key, value in identity.items()),
                'U8 manifest account or corpus mismatch')
        self.created = 0

    def ensure(self, key: str, name: str, mime: str, parent: str | None,
               pdf: bytes | None = None, document: dict | None = None) -> dict:
        tag = f'{_NAMESPACE}-{key}'
        objects = self.state['objects']
        if key not in objects:
            pending = self.state.get('pending')
            if pending is None:
                require(not _inventory(self.http, f"appProperties has {{ key='pcgSeed' and value='{tag}' }}"),
                        'Existing U8 object requires its original private manifest')
                if key == 'folder':
                    require(not _inventory(self.http, f"name = '{name}' and trashed = false"),
                            'A folder with the dedicated U8 name already exists')
                allocated = get(self.http, DRIVE + '/generateIds', count='1', space='drive')['ids']
                require(len(allocated) == 1, 'Drive did not reserve one object identity')
                pending = {'key': key, 'id': item_id(allocated[0])}
                self.state['pending'] = pending
                save(self.path, self.state)
            require(pending['key'] == key, 'U8 seed has a different create pending')
            key_id = item_id(pending['id'])
            metadata = {'id': key_id, 'name': name, 'mimeType': mime, 'appProperties': {'pcgSeed': tag}}
            if parent is not None:
                metadata['parents'] = [parent]
            # Omitting parents creates the folder in My Drive root with drive.file access.
            response = _create(self.http, metadata, pdf)
            if response.status_code != 409:
                require(response.raise_for_status().json()['id'] == key_id, 'Drive created an unexpected object')
                self.created += 1
        else:
            key_id = item_id(objects[key]['drive_id'])

        row = get(self.http, DRIVE + '/' + key_id, fields=_FIELDS)
        require(row.get('id') == key_id and row.get('name') == name and row.get('mimeType') == mime
                and (parent is None or row.get('parents') == [parent]) and row.get('trashed') is False and row.get('shared') is False
                and row.get('appProperties', {}).get('pcgSeed') == tag, 'U8 Drive metadata drift')
        parents = row.get('parents', [])
        require(isinstance(parents, list) and len(parents) == 1, 'U8 Drive object must have one parent')
        verified = {'drive_id': key_id, 'parent': item_id(parents[0])}
        if pdf is not None and document is not None:
            downloaded = self.http.get(DRIVE + '/' + key_id, params={'alt': 'media'}).raise_for_status().content
            require(row.get('sha256Checksum') == document['pdf_sha256'] and downloaded == pdf
                    and digest(extract_pdf_source(downloaded)) == document['extracted_sha256'],
                    'U8 Drive media or extracted text drift')
            latest = get(self.http, DRIVE + '/' + key_id, fields=_FIELDS)
            require(_without_version(latest) == _without_version(row), 'U8 Drive binary revision changed during read')
            original = objects.get(key, {})
            verified = {**document, **verified, 'version': original.get('version', latest['version']),
                        'content_revision': item_id(latest['headRevisionId'])}
        if key not in objects:
            objects[key] = verified
            del self.state['pending']
            save(self.path, self.state)
        elif pdf is not None and 'content_revision' not in objects[key]:
            # The first local seed recorded only Drive metadata versions. Bind
            # the first binary revision after verifying the previously committed bytes.
            require(objects[key] == {name: value for name, value in verified.items() if name != 'content_revision'},
                    'Seeded U8 object changed before binary revision verification')
            return verified
        require(objects[key] == verified, 'Seeded U8 object or binary revision changed')
        return verified


def seed(http: Client, directory: Path, operator_subject: str, manifest: dict, media: dict[str, bytes]) -> dict:
    identity = get(http, 'https://openidconnect.googleapis.com/v1/userinfo')
    require(identity.get('email_verified') is True and identity.get('email') == ACCOUNT
            and identity.get('sub') == operator_subject, 'Unexpected synthetic Drive operator')
    with (directory / '.u8-seed.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        committed = digest(json.dumps(manifest, sort_keys=True, separators=(',', ':')))
        install = _Installation(http, directory, operator_subject, committed)
        folder = install.ensure('folder', FOLDER_NAME, FOLDER, None)
        folder_id = folder['drive_id']
        def verify_document(row: dict) -> dict:
            return install.ensure(row['source_id'], row['title'], 'application/pdf',
                                  folder_id, media[row['source_id']], row)

        staged_documents = manifest['documents']
        objects = install.state['objects']
        complete = 'pending' not in install.state and all(row['source_id'] in objects for row in staged_documents)
        if complete:
            # Complete folders are read-only. Bound parallel reads to the preview batch size.
            with ThreadPoolExecutor(max_workers=5) as reader:
                documents = list(reader.map(verify_document, staged_documents))
        else:
            documents = [verify_document(row) for row in staged_documents]
        listed = [item_id(row['id']) for row in _inventory(http, f"'{folder_id}' in parents and trashed = false")]
        require(len(listed) == len(documents) and set(listed) == {row['drive_id'] for row in documents},
                'Drive folder membership differs from the U8 corpus')
        # Upgrade the first local manifest, if needed, only after verifying the whole folder.
        upgrades = {row['source_id']: row for row in documents if row != objects[row['source_id']]}
        if upgrades:
            objects.update(upgrades)
            save(install.path, install.state)
        print(f'Verified {len(documents)} U8 PDFs in one dedicated folder. Created {install.created} objects.')
        return install.state


def load_staged(directory: Path, custody: Path) -> tuple[dict, dict[str, bytes]]:
    manifest = json.loads((directory / 'corpus.json').read_text())
    workload = load_workload(custody)
    sources = workload.consensus_state.sources
    documents = manifest['documents']
    require(manifest['corpus'] == CORPUS and manifest['source_file_sha256'] ==
            workload.roster.definition.consensus.source_file_sha256 and len(sources) == len(documents) == COUNT,
            'Unexpected staged U8 corpus')
    media = {}
    for ordinal, (source, row) in enumerate(zip(sources, documents, strict=True), 1):
        filename = f'{ordinal:02d}-{source.id}.pdf'
        require((ordinal, source.id, source.title, filename, digest(source.text)) ==
                (row['ordinal'], row['source_id'], row['title'], row['filename'], row['original_sha256']),
                'Staged document differs from the frozen U8 release')
        pdf = (directory / 'pdf' / filename).read_bytes()
        extracted = extract_pdf_source(pdf)
        require(digest(pdf) == row['pdf_sha256'] and digest(extracted) == row['extracted_sha256']
                and extracted == source.text, 'Staged U8 media differs from its verified Source')
        media[source.id] = pdf
    return manifest, media


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('custody', type=Path)
    parser.add_argument('existing_pilot', type=Path)
    parser.add_argument('operator', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    require(args.corpus.stat().st_mode & 0o077 == 0 and args.operator.stat().st_mode & 0o077 == 0,
            'Use private operator and corpus directories')
    prior = json.loads((args.existing_pilot / 'manifest.json').read_text())
    require(prior['email'] == ACCOUNT and prior['sub'], 'The existing pilot identity differs from pcg.synthetic.test')
    manifest, media = load_staged(args.corpus, args.custody)
    token = operator_token(args.operator)
    with Client(headers={'Authorization': 'Bearer ' + token}, trust_env=False, timeout=15) as http:
        seed(http, args.corpus, prior['sub'], manifest, media)


if __name__ == '__main__':
    try:
        main()
    except PilotError as exc:
        raise SystemExit(str(exc)) from None
    except (HTTPError, OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit('U8 seed stopped. Check the isolated operator grant, staged corpus and private journal.') from None
