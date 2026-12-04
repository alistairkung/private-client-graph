"""Translate RSI tool selectors into canonical, immutable research inputs."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .contracts import InspectDocument, RoundPlan, RsiInspectDocument, RsiRoundArguments
from .tool_feedback import ToolValidationError


VerifyReference = Callable[[str], str | None]


@dataclass(frozen=True)
class FixedRoundTerms:
    case_count: int
    judge_calls: int | None = None
    run_seconds: int | None = None

    def validate(self, action: RsiRoundArguments) -> None:
        cohort, = action.cohorts if len(action.cohorts) == 1 else (None,)
        if cohort is None or cohort.count != self.case_count or cohort.minimum != self.case_count:
            raise ToolValidationError('commit_round', field='cohorts', code='fixed_roster',
                message=f'Use one cohort with count and minimum both {self.case_count} for the pinned roster.')
        for field in ('judge_calls', 'run_seconds'):
            expected = getattr(self, field)
            if expected is not None and getattr(action, field) != expected:
                raise ToolValidationError('commit_round', field=field, code='fixed_evaluation_envelope',
                                          message=f'Use the owner-pinned {field} value {expected}.')

    def describe(self, schema: dict) -> None:
        fields = schema['properties']
        fields['cohorts']['description'] = (
            f'Use exactly one cohort. Set both count and minimum to {self.case_count} for the entire fixed roster.')
        cohort = schema['$defs']['Cohort']['properties']
        for field in ('count', 'minimum'):
            cohort[field]['enum'] = [self.case_count]
        for field in ('judge_calls', 'run_seconds'):
            expected = getattr(self, field)
            if expected is not None:
                fields[field]['enum'] = [expected]
                if field not in schema['required']:
                    schema['required'].append(field)


def describe_architectures(name: str, schema: dict, references: Mapping[str, str]) -> None:
    choices = list(references) or ['incumbent', 'baseline']
    if name == 'commit_round':
        intervention = schema['$defs']['RsiInterventionArguments']['properties']
        intervention['parent']['enum'] = choices
        intervention['additional_ancestry']['items']['enum'] = choices
    elif name == 'inspect_document':
        schema['properties']['candidate']['enum'] = choices


def resolve_round(action: RsiRoundArguments, references: Mapping[str, str],
                  fixed_terms: FixedRoundTerms | None = None,
                  verify: VerifyReference | None = None) -> RoundPlan:
    if fixed_terms is not None:
        fixed_terms.validate(action)
    intervention = action.intervention
    parent = _resolve(intervention.parent, references, verify, tool='commit_round', field='intervention.parent')
    ancestry = [_resolve(reference, references, verify, tool='commit_round', field=f'intervention.additional_ancestry.{index}')
                for index, reference in enumerate(intervention.additional_ancestry)]
    if parent in ancestry or len(set(ancestry)) != len(ancestry):
        raise ToolValidationError('commit_round', field='intervention.additional_ancestry', code='duplicate_architecture',
                                  message='Choose distinct admitted commits besides the implementation parent.')
    return RoundPlan.model_validate({**action.model_dump(exclude={'intervention'}),
        'intervention': {**intervention.model_dump(exclude={'parent', 'additional_ancestry'}),
                         'parent': parent, 'additional_ancestry': ancestry}})


def resolve_document(action: RsiInspectDocument, references: Mapping[str, str],
                     verify: VerifyReference | None = None) -> InspectDocument:
    candidate = _resolve(action.candidate, references, verify, tool='inspect_document', field='candidate')
    return InspectDocument(path=action.path, line=action.line, candidate=candidate)


def _resolve(reference: str, references: Mapping[str, str], verify: VerifyReference | None,
             *, tool: str, field: str) -> str:
    candidate = references.get(reference)
    if candidate is None:
        raise ToolValidationError(tool, field=field, code='unavailable_architecture',
                                  message='Use incumbent, baseline, or a candidate identifier in architecture_references.')
    if verify is not None and verify(reference) != candidate:
        raise ToolValidationError(tool, field=field, code='stale_architecture',
                                  message='This identifier no longer names the advertised admission. Use the current catalogue.')
    return candidate
