from email import policy
from email.parser import BytesParser
from hashlib import sha256
import json
from pathlib import Path

from httpx2 import Client, MockTransport, ReadTimeout, Response
import pytest

from local_development.workspace_pilot.u8_seed import ACCOUNT, FOLDER_NAME, seed
from local_development.workspace_pilot.seed import PilotError
from private_client_graph.application.pdf_acquisition import extract_pdf_source


def test_seed_recovers_indeterminate_create_and_repeats_without_duplicate(tmp_path):
    pdf = (Path(__file__).parent / 'fixtures/synthetic-proposal.pdf').read_bytes()
    row = {'source_id': 'test-source', 'title': 'Synthetic PDF',
           'pdf_sha256': sha256(pdf).hexdigest(), 'extracted_sha256': sha256(extract_pdf_source(pdf).encode()).hexdigest()}
    manifest = {'documents': [row]}
    scope = {}
    media = {}
    creates = []
    allocated = 0
    interrupted = False

    def google(request):
        nonlocal allocated, interrupted
        path = request.url.path
        if path.endswith('/userinfo'):
            return Response(200, json={'sub': 'expected', 'email_verified': True, 'email': ACCOUNT})
        if path.endswith('/generateIds'):
            allocated += 1
            return Response(200, json={'ids': [f'google-{allocated}']})
        if request.method == 'POST':
            if 'upload' in path:
                doc = BytesParser(policy=policy.default).parsebytes(
                    f'Content-Type: {request.headers["content-type"]}\r\n\r\n'.encode() + request.content)
                properties, content = doc.get_payload()
                obj = json.loads(properties.get_payload(decode=True))
                data = content.get_payload(decode=True)
            else:
                obj, data = json.loads(request.content), None
            key = obj['id']
            if key in scope:
                return Response(409)
            creates.append(key)
            scope[key] = obj | {'trashed': False, 'shared': False, 'version': '1'}
            if data is None:
                assert obj['name'] == FOLDER_NAME and 'parents' not in obj
                scope[key]['parents'] = ['synthetic-root']
            else:
                scope[key]['sha256Checksum'] = sha256(data).hexdigest()
                scope[key]['headRevisionId'] = 'revision-one'
                media[key] = data
                interrupted = True
                raise ReadTimeout('create outcome unknown')
            return Response(200, json={'id': key})
        if path.endswith('/files'):
            query = request.url.params['q']
            if ' in parents' in query:
                hits = [{'id': key} for key, obj in scope.items() if obj['parents'] == ['google-1']]
            else:
                hits = []
            return Response(200, json={'files': hits})
        key = path.rsplit('/', 1)[1]
        if request.url.params.get('alt') == 'media':
            # Model the metadata-only revision advance after initial acquisition.
            scope[key]['version'] = '2'
            return Response(200, content=media[key])
        return Response(200, json=scope[key])

    with Client(transport=MockTransport(google)) as http:
        with pytest.raises(ReadTimeout):
            seed(http, tmp_path, 'expected', manifest, {'test-source': pdf})
        assert interrupted and len(creates) == 2
        resumed = seed(http, tmp_path, 'expected', manifest, {'test-source': pdf})
        assert resumed['objects']['test-source']['version'] == '2'
        assert resumed['objects']['test-source']['content_revision'] == 'revision-one'
        assert seed(http, tmp_path, 'expected', manifest, {'test-source': pdf}) == resumed
        assert len(creates) == 2 and allocated == 2
        scope['google-2']['headRevisionId'] = 'revision-two'
        with pytest.raises(PilotError, match='binary revision changed'):
            seed(http, tmp_path, 'expected', manifest, {'test-source': pdf})
