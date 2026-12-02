"""Stable single-comparison inputs and their mapping to target-local report IDs."""
import json
from collections.abc import Iterator
from dataclasses import dataclass

from private_client_graph.research.artifacts import checksum

from .inputs import Item
from .judging import CandidatePair, JudgePacket, Judgment, Quotation
from .source_context import QuotationOccurrence


@dataclass(frozen=True)
class Comparison:
    id: str
    target: Item
    pair: CandidatePair
    packet: JudgePacket

    @property
    def exact_context(self) -> bool:
        return bool(self.packet.exact_context_pairs)

    def target_judgment(self, judgment: Judgment) -> Judgment:
        """Restore display IDs only after validating against the stable request."""
        ids = self.pair.model_dump()

        def local(identity: str) -> str:
            return self.pair.quotation_id + identity.removeprefix('Q1')

        decisions = []
        for decision in judgment.decisions:
            occurrences = []
            for occurrence in decision.occurrences:
                citations = tuple(citation.model_copy(update={'span_id': local(citation.span_id)})
                                  for citation in occurrence.citations)
                occurrences.append(occurrence.model_copy(update={'id': local(occurrence.id), 'citations': citations}))
            decisions.append(decision.model_copy(update={**ids, 'occurrences': tuple(occurrences)}))

        reviews = []
        for review in judgment.exact_context_reviews:
            flags = tuple(flag.model_copy(update={
                'occurrence_id': local(flag.occurrence_id),
                'citation': flag.citation.model_copy(update={'span_id': local(flag.citation.span_id)}),
            }) for flag in review.flags)
            reviews.append(review.model_copy(update={**ids, 'flags': flags}))
        return Judgment(decisions=tuple(decisions), exact_context_reviews=tuple(reviews))


def individual_comparisons(item: Item, *, judge: dict) -> Iterator[Comparison]:
    packet = item.packet
    if packet is None:
        return
    members = {quote.id: quote for quote in item.members}
    quotations = {quote.id: quote for quote in item.quotations}
    for pairs, exact_context in ((packet.pairs, False), (packet.exact_context_pairs, True)):
        for pair in pairs:
            member, quotation = members[pair.member_id], quotations[pair.quotation_id]
            source = quotation.source
            if source not in item.source_commitments:
                raise ValueError('Pair assessment requires a frozen commitment for the original Source')
            request = _packet_for_pair(item, member, quotation, exact_context=exact_context)
            material = {
                'judge': judge,
                'target': [item.id, item.condition, item.edge],
                'original_source': [item.source_ids[source], item.source_commitments[source]],
                'comparison': request.model_dump(mode='json'),
            }
            digest = checksum(json.dumps(material, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode())
            yield Comparison(digest, item, pair, request)


def _packet_for_pair(item: Item, member: Quotation, quote: Quotation, *, exact_context: bool) -> JudgePacket:
    pair = CandidatePair(member_id='M1', quotation_id='Q1')
    occurrences = tuple(_canonical_occurrence(occurrence, quote.id) for occurrence in item.occurrences[quote.id])
    return JudgePacket(
        relationship=item.edge,
        members=(member.model_copy(update={'id': 'M1', 'source': 'S1'}),),
        quotations=(quote.model_copy(update={'id': 'Q1', 'source': 'S1'}),),
        occurrences={'Q1': occurrences},
        pairs=() if exact_context else (pair,),
        exact_context_pairs=(pair,) if exact_context else (),
    )


def _canonical_occurrence(occurrence: QuotationOccurrence, original_id: str) -> QuotationOccurrence:
    spans = tuple(span.model_copy(update={'id': 'Q1' + span.id.removeprefix(original_id)})
                  for span in occurrence.spans)
    return occurrence.model_copy(update={'id': 'Q1' + occurrence.id.removeprefix(original_id), 'spans': spans})
