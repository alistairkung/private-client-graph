"""Typed arguments and validation feedback for native construction tools."""
from typing import Annotated, Literal

from benchmark_v3.exploratory_consensus import Citation
from pydantic import Field, ValidationError

from .contracts import Contract, Key, SourceBrief, Text
from .providers import ProviderResponse, _parse_content
from .remediation import portable_schema


_TOOL_PROMPTS = {
    'coordinate': (
        'Review the actual frozen Sources alongside the construction audit and independent findings. '
        'Use inspect_source, search_sources or inspect_assessment only when the corresponding record will '
        'inform the next decision. If you can cite an actionable construction defect, call verify_construction '
        'with verbatim body text and the affected Source IDs. Request repair_sources only for independently '
        'authorized targets. Preserve ordinary ambiguity and valid dissent. Documentary changes must not aim '
        'to secure a particular relationship, proof count or consensus. Accept only when the documentary '
        'construction and all independent gates are satisfied. Stop when no defensible authorized step remains.'),
    'reflect': (
        'Examine each draft Source against the dated participant brief. Check realism, purpose, chronology, '
        'authorship, completeness and usefulness. Inspect or search the documents as needed. Use repair_draft '
        'for a targeted documentary construction correction, and reassess after it runs. Keep ordinary '
        'ambiguity. Accept only if the draft is ready for independent qualification, or stop with the reason.'),
}


def tool_prompt(stage: Literal['coordinate', 'reflect'], *, max_inspections: int | None = None) -> str:
    if max_inspections is None:
        return (_TOOL_PROMPTS[stage] + '\nCall exactly one of the supplied native tools with all required arguments. '
                'After rejection, use the diagnostics and latest submission to correct the next tool call.')
    return (_TOOL_PROMPTS[stage] + f'\nUse either up to {max_inspections} independent inspect_source calls on this '
            'same draft or exactly one other supplied tool. Supply all required arguments. A rejected response '
            'executes no calls. Use the indexed feedback to submit a fresh proposal on the next turn.')


DocumentarySeverity = Literal['blocking_defect', 'material_uncertainty', 'advisory']


class ConstructionFinding(Contract):
    source_id: Key
    reason: Text
    basis: tuple[Citation, ...] = Field(default=(), max_length=6)


class CitedFinding(ConstructionFinding):
    basis: tuple[Citation, ...] = Field(min_length=1, max_length=6)


class MaterialityFinding(CitedFinding):
    severity: DocumentarySeverity


class Rationale(Contract):
    rationale: Text


class InspectSource(Rationale):
    source_id: Key
    offset: int = Field(ge=0)


class InspectAssessment(Rationale):
    artifact: Literal['proofs', 'disputes']
    index: int = Field(ge=0)


class SearchSources(Rationale):
    terms: tuple[Annotated[str, Field(min_length=1, max_length=160, pattern=r'\S')], ...] = Field(min_length=1, max_length=4)


class VerifyConstruction(Rationale):
    findings: tuple[CitedFinding, ...] = Field(min_length=1, max_length=5)


class FindingDisposition(Contract):
    finding_id: Text
    status: Literal['resolved', 'refuted', 'deferred']
    reason: Text
    basis: tuple[Citation, ...] = Field(max_length=6)


class DisposeFindings(Rationale):
    dispositions: tuple[FindingDisposition, ...] = Field(min_length=1, max_length=8)
    accept: bool


class RepairSources(Rationale):
    targets: tuple[Key, ...] = Field(min_length=1, max_length=5)


class RepairDraft(Rationale):
    findings: tuple[ConstructionFinding, ...] = Field(min_length=1, max_length=5)
    briefs: tuple[SourceBrief, ...] = Field(max_length=5)


class EssentialDocument(Contract):
    requirement: Key
    citation: Citation


class AcceptEssentialDocuments(Rationale):
    essential_evidence: tuple[EssentialDocument, ...] = Field(min_length=1, max_length=6)


class DeclareMaterialFindings(Rationale):
    findings: tuple[MaterialityFinding, ...] = Field(min_length=1, max_length=5)


class RepairMaterialDraft(RepairDraft):
    findings: tuple[MaterialityFinding, ...] = Field(min_length=1, max_length=5)


class DisposeMaterialFindings(DisposeFindings):
    essential_evidence: tuple[EssentialDocument, ...] = Field(max_length=6)


TOOLS: dict[str, tuple[type[Rationale], str, str]] = {
    'inspect_source': (InspectSource, 'inspect', 'Read one exact Source passage using its ID and character offset.'),
    'inspect_assessment': (InspectAssessment, 'inspect_assessment', 'Read one whole proof or dispute by zero-based index.'),
    'search_sources': (SearchSources, 'investigate', 'Find the supplied literal expressions in the documentary Sources.'),
    'verify_construction': (VerifyConstruction, 'verify', 'Submit concrete defects and exact Source citations for independent verification.'),
    'repair_sources': (RepairSources, 'repair', 'Request participant-local rewrites of already authorized Source IDs.'),
    'repair_draft': (RepairDraft, 'repair', 'Correct targeted pre-freeze Sources. Use an empty briefs list to retain all briefs.'),
    'record_finding': (VerifyConstruction, 'record_finding', 'Record suspected documentary defects with exact Source basis.'),
    'disposition_findings': (DisposeFindings, 'disposition_findings',
                             'Resolve, refute, or defer outstanding findings. Accept only after every finding is addressed.'),
    'reauthor': (RepairSources, 'reauthor', 'Request the authorized broader reauthoring scoped to an independently confirmed defect.'),
    'extend': (Rationale, 'extend', 'Request a same-history Source extension on the independently approved basis.'),
    'accept': (Rationale, 'accept', 'Accept the construction when the applicable independent gates have passed.'),
    'stop': (Rationale, 'stop', 'Stop with the concrete reason that further authorized work would not help.'),
}


PROPORTIONATE_TOOLS: dict[str, type[Rationale]] = {
    'record_finding': DeclareMaterialFindings,
    'repair_draft': RepairMaterialDraft,
    'disposition_findings': DisposeMaterialFindings,
    'accept': AcceptEssentialDocuments,
}


def _tool(name: str, proportionate: bool) -> tuple[type[Rationale], str, str]:
    contract, action, description = TOOLS[name]
    if proportionate:
        contract = PROPORTIONATE_TOOLS.get(name, contract)
    return contract, action, description


def tool_definitions(names: list[str], *, proportionate: bool = False) -> tuple[dict, ...]:
    definitions = []
    for name in names:
        contract, _, description = _tool(name, proportionate)
        schema = contract.model_json_schema()
        portable_schema(schema, explicit_fields=True)
        definitions.append({'type': 'function', 'function': {
            'name': name, 'description': description, 'parameters': schema, 'strict': True}})
    return tuple(definitions)


def validation_errors(error: ValidationError, prefix: tuple[str | int, ...] = ()) -> list[dict]:
    return [{'path': [*prefix, *row['loc']], 'code': row['type'], 'message': row['msg']}
            for row in error.errors(include_url=False, include_input=False, include_context=False)]


def submission(response: ProviderResponse) -> dict:
    result: dict = {'output': response.output}
    if response.tool_calls is not None:
        result['tool_calls'] = response.tool_calls
    if response.output_error and response.raw_content is not None:
        result['raw_content'] = response.raw_content
    return result


def rejected_submission(response: ProviderResponse, errors: list[dict]) -> dict:
    return {'status': 'rejected', 'reason': errors[0]['message'], 'errors': errors,
            'latest_rejected_submission': submission(response)}


def issue(path: list[str | int], code: str, message: str) -> dict:
    return {'path': path, 'code': code, 'message': message}


def decode_tool(response: ProviderResponse, names: list[str]) -> tuple[dict | None, dict]:
    calls = response.tool_calls
    if response.finish_reason not in {None, 'tool_calls', 'stop'}:
        errors = [issue([], 'incomplete_response', f'Provider completion ended with {response.finish_reason}')]
    elif not isinstance(calls, list) or len(calls) != 1:
        errors = [issue(['tool_calls'], 'tool_call_count', 'Return exactly one of the supplied native tool calls')]
    else:
        decoded, errors = decode_tool_call(calls[0], names, 0)
        if decoded is not None:
            return decoded, {}
        # Preserve the singleton contract's original argument paths.
        errors = [{**error, 'path': error['path'][2:]} if error['path'][:3] == ['tool_calls', 0, 'arguments']
                  else error for error in errors]
    return None, rejected_submission(response, errors)


def decode_tool_call(call: object, names: list[str], index: int, *, strict: bool = False,
                     proportionate: bool = False) -> tuple[dict | None, list[dict]]:
    path: list[str | int] = ['tool_calls', index]
    function = call.get('function') if isinstance(call, dict) and call.get('type') == 'function' else None
    if not isinstance(function, dict):
        return None, [issue(path, 'invalid_function', 'Return a native function tool call')]
    name = function.get('name')
    if not isinstance(name, str) or name not in names:
        return None, [issue([*path, 'function', 'name'], 'unavailable_tool',
                            'Select a tool offered for this phase and authority')]
    raw = function.get('arguments')
    if not isinstance(raw, (str, bytes, bytearray)):
        return None, [issue([*path, 'arguments'], 'invalid_json', 'Tool arguments must be one JSON object with unique keys')]
    arguments, error = _parse_content(raw, unique_keys=True)
    if error:
        return None, [issue([*path, 'arguments'], error, 'Tool arguments must be one JSON object with unique keys')]
    contract, action, _ = _tool(name, proportionate)
    try:
        value = contract.model_validate_json(raw, strict=True) if strict else contract.model_validate(arguments)
        decision = value.model_dump(mode='json')
    except ValidationError as invalid:
        return None, validation_errors(invalid, ('tool_calls', index, 'arguments'))
    if name == 'inspect_source':
        decision['read'] = {'tool': 'read_source', 'source_id': decision.pop('source_id'),
                            'offset': decision.pop('offset')}
    elif name == 'inspect_assessment':
        decision['assessment_read'] = {'artifact': decision.pop('artifact'), 'index': decision.pop('index')}
    return {'action': action, **decision}, []


def unwrap_object(output: dict) -> dict | None:
    """Recognize a single explicit content wrapper without completing missing fields."""
    if output.get('type') == 'json_object':
        for key in ('object', 'response'):
            if set(output) == {'type', key} and isinstance(output[key], dict):
                return output[key]
    return None
