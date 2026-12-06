"""Read the owner-sealed discovery briefing and guide research by application maturity."""

from pathlib import PurePosixPath
from subprocess import CalledProcessError
from typing import TYPE_CHECKING

from private_client_graph.rsi.git_store import git

if TYPE_CHECKING:
    from .rsi_contracts import RsiStudyPolicy


DOCUMENTS = {
    'domain-product': 'README.md',
    'domain-model': 'docs/domain.md',
    'domain-evaluation': 'docs/evaluation.md',
    'domain-examples': 'docs/worked-examples.json',
}
_BRIEF = 'docs/research-brief.md'

MANDATE = (
    'Independently develop an effective agentic AI application under the canonical Eval Harness. '
    'The minimal starting application provides executable domain contracts. Begin by understanding the problem, '
    'product, domain model, available documentary inputs, runtime contracts and Evaluation criteria. '
    'The application can invoke DeepSeek Flash through its authorized model client. Use the sealed product '
    'documentation to understand that profile separately from the research and coding models. Design your own AI '
    'workflows and deterministic components. Justify architectural complexity through independent Evaluation. '
    'When foundational capabilities are absent, develop and test a coherent initial approach at a tractable scale. '
    'Refine useful capabilities as evidence accumulates. Keep each intervention falsifiable with observable acceptance '
    'and check potential regressions. Use architectural inquiry, collaboration and milestones where they improve '
    'the decision. Learn from the full campaign-local record, including negative and untested work.'
)

ROLE_MANDATES = {
    'direction': 'Set priorities for the current maturity. Distinguish foundational development from later '
                 'optimization and revise the direction when campaign evidence changes. Do not prescribe a solution.',
    'analysis': 'Distinguish missing capabilities from failures in an implemented capability. A valid empty baseline '
                'can motivate foundational work without a defect diagnosis. Ground observations in the product, '
                'authorized documentary input and campaign-local evidence, and consider rival explanations where relevant.',
    'design': 'Propose a coherent, falsifiable contrast at the right scale for the current architecture. State the '
              'observable capability and acceptance criteria. For complex work, consider milestones, dependencies '
              'and regressions. Use simple comparisons when they test a meaningful advance.',
    'selection': 'Use this campaign’s evidence and architectural findings to choose the most informative tractable '
                 'comparison. A foundational proposal can be appropriate before any narrow optimization. '
                 'Keep the scientific commitment and independent admission exact.',
}


def sealed_brief(policy: 'RsiStudyPolicy') -> str:
    return _read(policy, _BRIEF, maximum=2500)


def sealed_document(policy: 'RsiStudyPolicy', path: str) -> str:
    if not policy.is_architecture_discovery or path not in DOCUMENTS.values():
        raise ValueError('Choose an owner-sealed discovery document from the offered handles')
    return _read(policy, path, maximum=7800)


def verify_discovery_documents(policy: 'RsiStudyPolicy') -> None:
    sealed_brief(policy)
    for path in DOCUMENTS.values():
        sealed_document(policy, path)


def _read(policy: 'RsiStudyPolicy', path: str, *, maximum: int) -> str:
    if PurePosixPath(path).as_posix() != path:
        raise ValueError('Invalid sealed discovery document path')
    try:
        mode = git(policy.repository, 'ls-tree', policy.baseline, '--', path).split(b' ', 1)[0]
        if mode != b'100644':
            raise ValueError('The discovery briefing must be a sealed regular document')
        content = git(policy.repository, 'show', f'{policy.baseline}:{path}').decode()
    except (CalledProcessError, UnicodeDecodeError) as error:
        raise ValueError(f'Cannot read discovery document {path!r} at the owner-sealed starting revision') from error
    if not content.strip() or len(content) > maximum:
        raise ValueError(f'Discovery document {path!r} is empty or exceeds the bounded role context')
    return content
