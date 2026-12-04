"""Continue a verified development Matter through the same qualification graph."""
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import TypeAdapter

from private_client_graph.research.artifacts import BudgetExceeded, checksum
from private_client_graph.research.retained_inputs import value_digest

from .case import CasePlan, _panels, preflight_case
from .contracts import BenchmarkUtility, CaseRequest, CaseResult, Contract, Key, Limits, MatterPlan, ModelRoute, Reference
from .diagnostic_continuation import _separate_custody
from .evidence_resources import CaseOpenRouter
from .providers import CaseProvider, OpenRouter, construction_route
from .qualification import criteria_results
from .remediation import RemediationFailure
from .storage import (AttemptFailure, Cancelled, Journal, LiveAuthority, bind_live_authority, case_dir,
                      locked, private_root, put_record, read_record)
from .workflow import State, case_graph, planned_capacity


_KIND = 'v5-construction-continuation'


class ContinuationPlan(Contract):
    version: Literal['pcg-v5-construction-continuation-v3'] = 'pcg-v5-construction-continuation-v3'
    parent_case: Key
    parent_commitment: str
    case: CasePlan
    execution_digest: str

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


@dataclass(frozen=True)
class _RetainedConstruction:
    commitment: str
    request: CaseRequest
    result: CaseResult
    matter: MatterPlan
    frozen: dict
    inventory: list[dict]
    disputes: dict | None

    def initial_state(self) -> State:
        assert self.result.admission is not None and self.result.objective_outcome is not None
        reference = self.result.admission.reference
        utility = self.result.objective_outcome.utility
        assert utility is not None
        return {'matter': self.matter.model_dump(mode='json'), 'sources': self.frozen['sources'],
                'authored': {source.id: {'title': source.title, 'text': source.text} for source in reference.sources},
                'reference': reference.model_dump(mode='json'), 'inventory': self.inventory,
                'retained_construction': True, 'retained_utility': utility.model_dump(mode='json'),
                'native_evidence': True, 'revision': 0, 'diagnostic': False}


def prepare(history: Path, parent_case: str, verified_result: CaseResult, limits: Limits) -> ContinuationPlan:
    """Commit the provider-free verification result from the parent's versioned checkout."""
    retained = _parent(history, parent_case)
    if verified_result != retained.result:
        raise ValueError('Historical provider-free verification differs from the retained result')
    return _plan(retained, limits)


def _plan(retained: _RetainedConstruction, limits: Limits) -> ContinuationPlan:
    if limits.repairs != 1:
        raise ValueError('Construction continuation authorizes exactly one possible documentary revision')
    request = retained.request
    assert request.coordination is not None
    coordination = request.coordination.model_copy(update={
        'allow_source_extension': False, 'allow_documentary_reauthoring': False,
    })
    profile = request.qualification
    if limits.native_construction:
        coordination = coordination.model_copy(update={'decisions_per_revision': 10})
        profile = profile.model_copy(update={'designer': construction_route()})
    request = CaseRequest.model_validate({
        **request.model_dump(mode='json'), 'limits': limits.model_dump(mode='json'),
        'coordination': {**coordination.model_dump(mode='json'), 'reflection': {'draft_repairs': 0}},
        'qualification': profile.model_dump(mode='json'),
    })
    return ContinuationPlan(parent_case=retained.result.case_id, parent_commitment=retained.commitment,
                            case=preflight_case(request), execution_digest=checksum(Path(__file__).read_bytes()))


def _parent(history: Path, identity: str) -> _RetainedConstruction:
    directory = case_dir(history, identity)
    binding = read_record(directory / 'submission.json')
    if value_digest(binding['plan']) != binding['plan_digest']:
        raise ValueError('Historical Case plan commitment differs')
    request = CaseRequest.model_validate(binding['plan']['request'])
    result = CaseResult.model_validate(read_record(directory / 'result.json'))
    admission, objective = result.admission, result.objective_outcome
    if (request.visibility != 'development' or not request.coordination or request.coordination.reflection
            or result.case_id != identity or result.disposition != 'admitted' or not admission or admission.revision
            or admission.visibility != 'development' or not objective or objective.status != 'incomplete'
            or not isinstance(objective.utility, BenchmarkUtility) or objective.qualification_rounds != 1):
        raise ValueError('Continuation needs one admitted but incomplete development reference from the original construction')
    journal = Journal(directory, request.limits, None, replay=True)
    journal.reconcile_live()
    if journal.digests() != result.receipt_digests:
        raise ValueError('Historical receipt inventory or integrity differs')
    attempts = directory / 'attempts'
    terminal = attempts / 'design.terminal.json'
    design = read_record(terminal)['artifact'] if terminal.exists() else read_record(
        attempts / 'design.result.json')['response']['output']
    matter = MatterPlan.model_validate(design)
    frozen = read_record(directory / 'sources-0.json')
    reference = admission.reference
    if (frozen != {'sources': [source.model_dump(mode='json') for source in reference.sources],
                   'cutoff': reference.cutoff.isoformat()} or reference.cutoff != matter.cutoff
            or tuple(source.id for source in reference.sources) != tuple(brief.id for brief in matter.sources)):
        raise ValueError('Historical plan, frozen Sources and admitted reference differ')
    if read_record(history / 'v5-admissions' / f'{identity}.json') != admission.model_dump(mode='json'):
        raise ValueError('Historical portfolio admission differs')
    disputes = result.disputes[0].model_dump(mode='json') if result.disputes else None
    if disputes is not None and read_record(directory / 'disputes-0.json') != disputes:
        raise ValueError('Historical dispute dispositions differ')
    inventory = read_record(directory / 'inventory.json')['matters']
    origin = read_record(directory / 'runtime.json')
    digest = value_digest([binding, origin, result.model_dump(mode='json'), design, frozen, disputes, inventory])
    return _RetainedConstruction(digest, request, result, matter, frozen, inventory, disputes)


def _directory(root: Path, identity: str) -> Path:
    return private_root(root) / _KIND / TypeAdapter(Key).validate_python(identity)


def run(root: Path, history: Path, plan: ContinuationPlan, request_key: str, provider: CaseProvider,
        *, authority: LiveAuthority | None = None) -> dict:
    _separate_custody(root, history)
    retained = _parent(history, plan.parent_case)
    if _plan(retained, plan.case.request.limits) != plan:
        raise ValueError('The continuation plan or donor commitments differ')
    identity = value_digest([_KIND, TypeAdapter(Key).validate_python(request_key)])[:32]
    if isinstance(provider, OpenRouter) and not authority:
        raise ValueError('Live construction continuation requires exact-plan authorization')
    if authority and (authority.plan_digest != plan.digest or authority.task_cap != plan.case.request.limits.attempts
                      or not authority.approval_reference.strip()):
        raise ValueError('Authorization must bind the continuation and its exact attempt limit')
    directory = _directory(root, identity)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with locked(directory / '.case.lock'):
        put_record(directory / 'submission.json', {'plan': plan.model_dump(mode='json'), 'plan_digest': plan.digest,
                                                   'authority': authority.model_dump(mode='json') if authority else None})
        if authority:
            bind_live_authority(root, identity, authority, kind=_KIND)
        if (directory / 'result.json').exists():
            return _verify(plan, retained, directory)
        if type(provider) is OpenRouter:
            provider = CaseOpenRouter(provider._api_key)
        journal = Journal(directory, plan.case.request.limits, provider, kind=_KIND)
        journal.reconcile_live()
        put_record(directory / 'sources-0.json', retained.frozen)
        if retained.disputes is not None:
            put_record(directory / 'disputes-0.json', retained.disputes)
        with SqliteSaver.from_conn_string(str(directory / 'checkpoint.sqlite')) as saver:
            result = _assess(plan, retained, journal, saver)
        put_record(directory / 'result.json', result)
        return result


def verify(root: Path, history: Path, identity: str) -> dict:
    _separate_custody(root, history)
    directory = _directory(root, identity)
    record = read_record(directory / 'submission.json')
    plan = ContinuationPlan.model_validate(record['plan'])
    retained = _parent(history, plan.parent_case)
    if plan.digest != record['plan_digest'] or _plan(retained, plan.case.request.limits) != plan:
        raise ValueError('Continuation or retained input integrity differs')
    return _verify(plan, retained, directory)


def _verify(plan: ContinuationPlan, retained: _RetainedConstruction, directory: Path) -> dict:
    disputes = directory / 'disputes-0.json'
    if (read_record(directory / 'sources-0.json') != retained.frozen or
            (read_record(disputes) if disputes.exists() else None) != retained.disputes):
        raise ValueError('Imported frozen documentary inputs differ')
    result = read_record(directory / 'result.json')
    journal = Journal(directory, plan.case.request.limits, None, replay=True, kind=_KIND)
    journal.reconcile_live()
    if journal.digests() != result['receipt_digests'] or _assess(plan, retained, journal) != result:
        raise ValueError('Construction continuation differs from provider-free replay')
    return result


def _assess(plan: ContinuationPlan, retained: _RetainedConstruction, journal: Journal, saver=None) -> dict:
    request = plan.case.request
    graph = case_graph(request, journal, saver, retained=True)
    config = {'configurable': {'thread_id': journal.directory.name}, 'recursion_limit': 32}
    saved = graph.get_state(config) if saver else None
    state: State = {}
    failure = None
    try:
        if not journal.has_attempt('r0-construction-audit'):
            _require_capacity(request, journal)
        state = (saved.values if saved and saved.values and not saved.next else
                 graph.invoke(None if saved and saved.values else retained.initial_state(), config=config))
    except (Cancelled, BudgetExceeded, AttemptFailure, RemediationFailure, ValueError) as error:
        failure = str(error)
    attempts, reserved, reported = journal.usage()
    inputs, outputs = journal.reserved_tokens()
    revised = state.get('revision', 0) > 0
    reference = Reference.model_validate(state['reference']) if revised and state.get('reference') else None
    criteria = criteria_results(request.criteria, reference)
    decision = state.get('objective_decision', {})
    qualified = bool(reference and not state.get('diagnostic'))
    return {'id': journal.directory.name, 'parent_case': plan.parent_case, 'plan_digest': plan.digest,
            'disposition': ('failed' if failure else 'qualified_revision' if qualified else
                            'diagnostic_revision' if revised else 'stopped_without_revision'),
            'reason': failure or decision.get('reason', 'Revised reference did not independently qualify'),
            'completed': qualified and all(row.met for row in criteria) and bool(decision.get('ready')),
            'reference': reference.model_dump(mode='json') if reference else None,
            'criteria': [row.model_dump(mode='json') for row in criteria], 'utility': decision.get('utility'),
            'panels': [row.model_dump(mode='json') for row in _panels(journal, request.qualification) if row.revision],
            'attempts': attempts, 'reserved_usd': str(reserved), 'reported_usd': str(reported) if reported is not None else None,
            'reserved_input_tokens': inputs, 'reserved_output_tokens': outputs, 'receipt_digests': journal.digests()}


def continuation_routes(request: CaseRequest, journal: Journal) -> list[ModelRoute]:
    coordination = request.coordination
    assert coordination and coordination.reflection
    return [
        *([journal.maximum_input_route(request.qualification.designer)] * coordination.decisions_per_revision),
        journal.maximum_input_route(request.qualification.adjudicator),
        *planned_capacity(request.qualification, journal, request, revision=True),
    ]


def _require_capacity(request: CaseRequest, journal: Journal) -> None:
    routes = continuation_routes(request, journal)
    journal.require_capacity(len(routes), sum((route.reservation for route in routes), Decimal(0)),
                             input_tokens=sum(route.input_limit for route in routes),
                             output_tokens=sum(route.output_limit for route in routes))
    journal.commit_qualification_path(len(routes))


def main() -> None:
    import argparse
    import json
    import os

    import yaml

    from .__main__ import RequestLoader

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, required=True)
    operations = parser.add_subparsers(dest='action', required=True)
    preflight = operations.add_parser('prepare')
    preflight.add_argument('parent_case')
    preflight.add_argument('verified_result', type=Path)
    preflight.add_argument('limits', type=Path)
    execute = operations.add_parser('run')
    execute.add_argument('plan', type=Path)
    execute.add_argument('--request-key', required=True)
    execute.add_argument('--approve-digest', required=True)
    execute.add_argument('--approval-reference', required=True)
    replay = operations.add_parser('verify')
    for action in (execute, replay):
        action.add_argument('--root', type=Path, required=True)
    replay.add_argument('identity')
    args = parser.parse_args()
    if args.action == 'prepare':
        limits = Limits.model_validate(yaml.load(args.limits.read_text(), Loader=RequestLoader))
        plan = prepare(args.history, args.parent_case, CaseResult.model_validate_json(args.verified_result.read_bytes()),
                       limits)
        result = {'digest': plan.digest, **plan.model_dump(mode='json')}
    elif args.action == 'verify':
        result = verify(args.root, args.history, args.identity)
    else:
        data = read_record(args.plan)
        plan_digest = data.pop('digest')
        plan = ContinuationPlan.model_validate(data)
        if plan_digest != plan.digest or args.approve_digest != plan.digest:
            parser.error('Approval must match the frozen continuation digest')
        authority = LiveAuthority(plan_digest=plan.digest, task_cap=plan.case.request.limits.attempts,
                                  approval_reference=args.approval_reference)
        result = run(args.root, args.history, plan, args.request_key, OpenRouter(
            os.environ.get('OPENROUTER_API_KEY', '')), authority=authority)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
