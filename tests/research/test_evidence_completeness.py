"""Exercise the additive contract through canonical publication."""
import json

import pytest
from pydantic import ValidationError

from private_client_graph.extraction.evidence_completeness import (
    COMPLETENESS_PROMPT, CompletenessResponse, build_completeness_packet, enrich_evidence,
)
from private_client_graph.extraction.reflector import VerifiedReflectionDecision
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.source import Source


@pytest.fixture
def parent():
    sources = [Source(id='s1', title='Record', text='Ada was appointed trustee of Fir Trust. Ada accepted on 4 May.'),
               Source(id='s2', title='Register', text='The appointment was entered on 5 May. Jo was a beneficiary.')]
    candidates = SourcedExtractionResult(relationships=[
        SourcedRelationshipCandidate(source_name='Ada', relationship_type='trustee_of', target_name='Fir Trust',
                                     source_id='s1', supporting_text='Ada was appointed trustee of Fir Trust.'),
        SourcedRelationshipCandidate(source_name='Jo', relationship_type='beneficiary_of', target_name='Fir Trust',
                                     source_id='s2', supporting_text='Jo was a beneficiary.')])
    decisions = [VerifiedReflectionDecision.model_validate({'relationship_id':'r003', 'status':'unresolved',
        'rationale':'Effective date is uncertain.', 'relationship':{
            'source_name':'Ada','target_name':'Fir Trust','relationship_type':'trustee_of'}})]
    return build_canonical_state(candidates.relationships, sources=sources), candidates, decisions


def additions(packet):
    ids = {edge.type:edge.id for edge in packet.relationships}
    return [{'relationship_id':ids['trustee_of'],'source_id':'s1','quotation':'Ada accepted on 4 May.',
             'explanation':'Records acceptance.'},
            {'relationship_id':ids['trustee_of'],'source_id':'s2','quotation':'The appointment was entered on 5 May.',
             'explanation':'Records entry in the register.'},
            {'relationship_id':ids['beneficiary_of'],'source_id':'s2','quotation':'Jo was a beneficiary.',
             'explanation':'States Jo’s beneficiary status.'}]


def test_additions_preserve_exact_topology_and_uncertainty(parent):
    state, candidates, decisions = parent
    packet = build_completeness_packet(state, decisions)
    result = enrich_evidence(state, candidates, packet, CompletenessResponse.model_validate({'additions': additions(packet)}))
    assert result.state.entities == state.entities
    assert [r.model_dump(exclude={'evidence_ids'}) for r in result.state.relationships] == [
        r.model_dump(exclude={'evidence_ids'}) for r in state.relationships]
    assert len(result.added) == 2 and len(result.duplicates) == 1
    assert set(result.state.sources[0].model_dump()) == {'id','title','text'}
    assert packet.unresolved[0].rationale == decisions[0].rationale
    assert packet.unresolved[0].relationship_id == additions(packet)[0]['relationship_id']
    assert len(result.candidates.relationships) == 4


@pytest.mark.parametrize('field,value', [('relationship_id','unknown'),('source_id','unknown'),
                                        ('source_id','s2'),('quotation','a made-up claim')])
def test_invalid_proposal_is_rejected_before_construction(parent, field, value):
    state, candidates, decisions = parent
    packet = build_completeness_packet(state, decisions)
    raw = additions(packet)
    raw[1][field] = ('s1' if field == 'source_id' and value == 's2' else value)
    with pytest.raises(ValueError):
        enrich_evidence(state, candidates, packet, CompletenessResponse.model_validate({'additions':raw}))
    assert len(state.evidence) == len(candidates.relationships) == 2


@pytest.mark.parametrize('extra', ['remove_relationships','new_relationships','relationships','uncertainty',
                                  'remove_evidence','replace_evidence','type'])
def test_schema_rejects_graph_mutation_fields(extra):
    with pytest.raises(ValidationError):
        CompletenessResponse.model_validate({'additions':[], extra:[]})


def test_prompt_examples_match_response_contract_and_empty_publishes_parent(parent):
    examples = [CompletenessResponse.model_validate(json.loads(line)) for line in COMPLETENESS_PROMPT.splitlines()
                if line.startswith('{')]
    assert [len(example.additions) for example in examples] == [1, 2, 0]
    state, candidates, decisions = parent
    result = enrich_evidence(state, candidates, build_completeness_packet(state, decisions), examples[-1])
    assert result.state == state and result.candidates == candidates
