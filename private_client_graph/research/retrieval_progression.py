"""The approved BM25 development gates over canonical paired evaluation results."""
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class Bounds:
    lower: Decimal
    upper: Decimal

    def __post_init__(self) -> None:
        if not self.lower.is_finite() or not self.upper.is_finite() or self.lower > self.upper:
            raise ValueError('Progression requires finite ordered bounds')

    @classmethod
    def point(cls, value: str) -> 'Bounds':
        return cls(Decimal(value), Decimal(value))

    def difference(self, control: 'Bounds') -> 'Bounds':
        return Bounds(self.lower - control.upper, self.upper - control.lower)


@dataclass(frozen=True)
class ArmComparison:
    control: Mapping[str, Bounds]
    treatment: Mapping[str, Bounds]
    control_cost: Bounds
    treatment_cost: Bounds
    matched_input_saving: Decimal | None
    u8_exact: bool
    newly_unavailable: tuple[str, ...]
    integrity_breaches: tuple[str, ...] = ()
    compatible_model: bool = True


@dataclass(frozen=True)
class Progression:
    outcome: Literal['passed', 'failed', 'inconclusive']
    failed: tuple[str, ...]
    inconclusive: tuple[str, ...]


_QUALITY_FLOORS = {
    'qualified_graph_f1': Decimal('-.02'), 'evidence_adjusted_f1': Decimal('-.02'),
    'evidence_support': Decimal('-.02'), 'proof_completion': Decimal('-.03'),
    'multi_source_coverage': Decimal('-.03'),
}
_MINIMUM_SAVING = Decimal('.10')


def cache_aware_saving(control: Bounds, treatment: Bounds) -> Bounds | None:
    if control.lower <= 0 or treatment.lower < 0:
        return None
    return Bounds(1 - treatment.upper / control.lower, 1 - treatment.lower / control.upper)


def evaluate_progression(arms: tuple[ArmComparison, ArmComparison]) -> Progression:
    failed = []
    uncertain = []

    def test(name: str, observed: Bounds | None, floor: Decimal) -> None:
        if observed is not None and observed.upper < floor:
            failed.append(name)
        elif observed is None or observed.lower < floor:
            uncertain.append(name)

    cost = [cache_aware_saving(arm.control_cost, arm.treatment_cost) for arm in arms]
    for label, arm, savings in zip(('A', 'B'), arms, cost, strict=True):
        if arm.integrity_breaches or arm.newly_unavailable or not arm.u8_exact:
            failed.append(f'{label} integrity, availability or exact U8 graph')
        if not arm.compatible_model:
            uncertain.append(f'{label} model compatibility')
        for metric, floor in _QUALITY_FLOORS.items():
            before, after = arm.control.get(metric), arm.treatment.get(metric)
            test(f'{label} {metric}', after.difference(before) if before and after else None, floor)
        test(f'{label} cache-aware stage cost', savings, Decimal(0))
    first, second = cost
    test('mean cache-aware stage cost', None if first is None or second is None else Bounds(
        (first.lower + second.lower) / 2, (first.upper + second.upper) / 2), _MINIMUM_SAVING)
    a_tokens, b_tokens = (arm.matched_input_saving for arm in arms)
    mean_tokens = None if a_tokens is None or b_tokens is None else (a_tokens + b_tokens) / 2
    test('mean matched input tokens', None if mean_tokens is None else Bounds(mean_tokens, mean_tokens), _MINIMUM_SAVING)
    return Progression('failed' if failed else 'inconclusive' if uncertain else 'passed', tuple(failed), tuple(uncertain))
