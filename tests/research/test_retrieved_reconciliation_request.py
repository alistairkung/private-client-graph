import json

import httpx
import pytest
from pydantic import ValidationError

from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerOutput
from private_client_graph.extraction.reasoned_reconciliation import build_reconciliation_packet
from private_client_graph.models.source import Source
from private_client_graph.research.provider import ModelRequest, ModelSettings, invoke_deepseek


@pytest.mark.parametrize('empty', [False, True])
def test_retrieved_request_uses_one_hybrid_json_call_and_preserves_worker_payload(empty):
    from private_client_graph.extraction.retrieved_reconciliation import (
        RetrievedDocumentaryContext, RetrievedReconciliationPacket,
    )

    sources = [Source(id='deed', title='Deed', text='Omitted. Éloïse applies. Omitted.')]
    packet = build_reconciliation_packet(sources, {role: WorkerOutput(relationships=[], findings=[])
                                                  for role in WORKER_ROLES})
    groups = [] if empty else [{'source_id': 'deed', 'title': 'Deed', 'gap_after_last': True,
        'passages': [{'start': 9, 'end': 24, 'text': 'Éloïse applies.', 'gap_before': True}]}]
    context = RetrievedDocumentaryContext.model_validate({'sources': groups})
    request = ModelRequest(stage='reconciliation', source='', settings=ModelSettings(), hybrid_reconciliation=True,
        retrieved_reconciliation=RetrievedReconciliationPacket(workers=packet.workers, evidence=packet.evidence,
                                                               documentary_context=context))
    bodies = []

    def respond(message):
        bodies.append(json.loads(message.content))
        return httpx.Response(200, json={'id': 'fixture', 'model': 'deepseek-flash', 'object': 'chat.completion',
          'created': 0, 'choices': [{'index': 0, 'finish_reason': 'stop',
                                    'message': {'role': 'assistant', 'content': '{"relationships":[]}'}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = invoke_deepseek(request, api_key='fixture', http_client=client)

    assert result.payload == {'relationships': [], 'unresolved': []}
    body, = bodies
    assert 'Absence from the supplied excerpts' in body['messages'][0]['content']
    assert body['response_format'] == {'type': 'json_object'}
    assert json.loads(body['messages'][1]['content']) == {
        **packet.model_dump(mode='json', exclude={'sources'}),
        'documentary_context': {'kind': 'retrieved_excerpts', 'sources': groups},
    }
    with pytest.raises(ValidationError, match='exactly one'):
        ModelRequest.model_validate({**request.model_dump(), 'reconciliation': packet})
