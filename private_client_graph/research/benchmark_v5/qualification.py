"""Consensus and formal proof checks over one immutable Source revision."""
from collections import Counter, defaultdict

from benchmark_v3.exploratory_consensus import Citation, Review
from private_client_graph.graph import ENDPOINT_TYPES
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.source import Source

from .contracts import Adjudication, CaseCriterion, CriterionResult, FormalTarget, MultiSource, Reference, Vote
from .vote_comparison import documentary_vote_reviews


def exact(citation: Citation, sources: dict[str, str]) -> bool:
    return bool(citation.quote.strip()) and citation.quote in sources.get(citation.source_id, '')


def votes(reviews: dict[str, Review]) -> tuple[Vote, ...]:
    propositions: dict[SemanticEdge, Counter[str]] = defaultdict(Counter)
    for review in reviews.values():
        for opinion in review.relationships:
            propositions[opinion.edge][opinion.position] += 1
    return tuple(Vote(edge=edge, counts={
        **{position: counts[position] for position in ('support', 'reject', 'uncertain')},
        'omitted': len(reviews) - counts.total(),
    }) for edge, counts in sorted(propositions.items()))


def majority_edges(reviews: dict[str, Review], threshold: int, families: dict[str, str] | None = None) -> set[SemanticEdge]:
    majority = {vote.edge for vote in votes(reviews) if vote.counts['support'] >= threshold}
    if families is None:
        return majority
    supporting_families: dict[SemanticEdge, set[str]] = defaultdict(set)
    for seat, review in reviews.items():
        for opinion in review.relationships:
            if opinion.position == 'support':
                supporting_families[opinion.edge].add(families[seat])
    return {edge for edge in majority if len(supporting_families[edge]) >= 2}


def adjudication_input(reviews: dict[str, Review], sources: tuple[Source, ...],
                       threshold: int, *, families: dict[str, str] | None = None) -> list[dict]:
    texts = {source.id: source.text for source in sources}
    eligible = majority_edges(reviews, threshold, families)
    propositions: dict[SemanticEdge, dict] = {
        edge: {'edge': edge, 'proposed_routes': [], 'documentary_objections': []}
        for edge in sorted(eligible)
    }
    for review in reviews.values():
        for opinion in review.relationships:
            row = propositions.get(opinion.edge)
            if row is None:
                continue
            routes = [[member.model_dump() for member in route.members] for route in opinion.routes
                      if all(exact(member, texts) for member in route.members)]
            if opinion.position == 'support':
                for route in routes:
                    if route not in row['proposed_routes']:
                        row['proposed_routes'].append(route)
            else:
                objection = {'reason': opinion.reason, 'routes': routes}
                if objection not in row['documentary_objections']:
                    row['documentary_objections'].append(objection)
    return list(propositions.values())


def qualify(sources: tuple[Source, ...], cutoff, reviews: dict[str, Review],
            threshold: int, adjudication: Adjudication, *, derive_single_source: bool = False,
            families: dict[str, str] | None = None) -> Reference:
    comparison = documentary_vote_reviews(reviews, sources) if families is not None else reviews
    matrix = votes(comparison)
    expected = majority_edges(comparison, threshold, families)
    rulings = {row.edge: row for row in adjudication.rulings}
    if set(rulings) != expected or len(rulings) != len(adjudication.rulings):
        raise ValueError('Adjudication must rule exactly once on every majority proposition')
    texts = {source.id: source.text for source in sources}
    inspected = set(adjudication.inspected_sources)
    if not inspected <= texts.keys() or len(inspected) != len(adjudication.inspected_sources):
        raise ValueError('Adjudication inspected Source IDs are invalid')
    graph: list[SemanticEdge] = []
    proofs = []
    projected = {}
    types: dict[str, set[str]] = defaultdict(set)
    for edge, ruling in sorted(rulings.items()):
        if derive_single_source and ruling.single_source_check == 'found' and not ruling.alternatives:
            raise ValueError('A claimed single-Source proof without an approved route requires independent clarification')
        if any(not exact(member, texts) or member.source_id not in inspected for member in ruling.support):
            raise ValueError('Documentary support must be exact and attributable to an inspected Source')
        if ruling.decision != 'supported':
            if ruling.alternatives:
                raise ValueError('Only supported propositions may have approved alternatives')
            continue
        if not ruling.support or not edge[0].strip() or not edge[2].strip():
            raise ValueError('A supported graph proposition requires documentary support')
        graph.append(edge)
        for name, kind in zip((edge[0], edge[2]), ENDPOINT_TYPES[edge[1]], strict=True):
            types[name].add(kind)
        if not ruling.alternatives:
            continue
        route_keys = set()
        single_source = False
        for route in ruling.alternatives:
            pairs = frozenset((member.source_id, member.quote) for member in route.members)
            if (len(route.contributions) != len(route.members) or len(pairs) != len(route.members)
                    or pairs in route_keys or any(not exact(member, texts) or member.source_id not in inspected
                                                  for member in route.members)):
                raise ValueError('A formal route requires distinct exact inspected members and their contributions')
            route_keys.add(pairs)
            single_source |= len({member.source_id for member in route.members}) == 1
        if (ruling.single_source_check == 'found') != single_source:
            if not derive_single_source:
                raise ValueError('A found single-Source proof must appear as an approved alternative')
            if not single_source:
                raise ValueError('A claimed single-Source proof without an approved route requires independent clarification')
            projected[edge] = ruling.model_copy(update={'single_source_check': 'found'})
        multi: MultiSource = ('single_source_alternative' if single_source else
                 'qualified' if ruling.single_source_check == 'complete_no_alternative'
                 and inspected == texts.keys() else 'check_incomplete')
        proofs.append(FormalTarget(edge=edge, alternatives=ruling.alternatives, multi_source=multi))
    if any(len(kinds) > 1 for kinds in types.values()):
        raise ValueError('Supported propositions disagree on entity types')
    if projected:
        adjudication = adjudication.model_copy(update={
            'rulings': tuple(projected.get(ruling.edge, ruling) for ruling in adjudication.rulings)})
    return Reference(sources=sources, cutoff=cutoff, reviews=reviews, votes=matrix, adjudication=adjudication,
                     graph_edges=tuple(graph), proofs=tuple(proofs))


def criteria_results(criteria: tuple[CaseCriterion, ...], reference: Reference | None) -> tuple[CriterionResult, ...]:
    results = []
    for criterion in criteria:
        actual = _count(criterion, reference) if reference else 0
        met = actual >= criterion.minimum and (criterion.maximum is None or actual <= criterion.maximum)
        results.append(CriterionResult(criterion=criterion, actual=actual, met=met and reference is not None))
    return tuple(results)


def _count(criterion: CaseCriterion, reference: Reference) -> int:
    if criterion.unit == 'sources':
        return len(reference.sources)
    if criterion.unit == 'relationships':
        return sum(criterion.predicate is None or edge[1] == criterion.predicate for edge in reference.graph_edges)
    return sum((criterion.predicate is None or proof.edge[1] == criterion.predicate)
               and (criterion.unit != 'multi_source_targets' or proof.multi_source == 'qualified')
               for proof in reference.proofs)
