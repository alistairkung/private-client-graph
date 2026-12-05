"""Pure progress projections over ordered, application-validated turns."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal


ProgressMode = Literal['explore', 'decide', 'close', 'recover']


@dataclass(frozen=True)
class ProgressEvent:
    """Evidence from one completed turn. The caller defines stable identities."""

    advance_ids: tuple[str, ...] = ()
    observation_ids: tuple[str, ...] = ()
    rejected: bool = False


@dataclass(frozen=True)
class Progress:
    """Formal advances reset stagnation and drift. New observations reset drift."""

    stalled: int = 0
    drift: int = 0
    corrections: int = 0
    observations: int = 0  # Turns containing at least one new observation.
    _advance_ids: frozenset[str] = field(default_factory=frozenset, repr=False)
    _observation_ids: frozenset[str] = field(default_factory=frozenset, repr=False)

    def apply(self, event: ProgressEvent) -> 'Progress':
        advance_ids = self._advance_ids.union(event.advance_ids)
        observation_ids = self._observation_ids.union(event.observation_ids)
        advanced = advance_ids != self._advance_ids
        observed = observation_ids != self._observation_ids
        return Progress(
            stalled=0 if advanced else self.stalled + 1,
            drift=0 if advanced or observed else self.drift + 1,
            corrections=self.corrections + 1 if event.rejected else 0,
            observations=self.observations + int(observed),
            _advance_ids=advance_ids,
            _observation_ids=observation_ids,
        )


@dataclass(frozen=True)
class ProgressLimits:
    """Turn limits supplied by the caller for one progress interval."""

    ceiling: int
    discretionary: int
    stagnation: int
    completion: int

    def __post_init__(self) -> None:
        if not (0 <= self.discretionary and 1 <= self.completion
                and self.discretionary + self.completion <= self.ceiling
                and 1 <= self.stagnation <= self.ceiling):
            raise ValueError('Progress thresholds and protected completion must fit the turn ceiling')

    def mode(self, progress: Progress, *, used: int, needs_decision: bool = False,
             completion_only: bool = False, correcting: bool = False) -> ProgressMode:
        if correcting:
            return 'recover'
        if completion_only or used >= self.ceiling - self.completion:
            return 'close'
        if needs_decision or used >= self.discretionary or progress.stalled >= self.stagnation:
            return 'decide'
        return 'explore'


def actions_for(mode: ProgressMode, offered: Iterable[str],
                restrictions: Mapping[ProgressMode, Collection[str]]) -> tuple[str, ...]:
    """Preserve application tool order while applying the current mode's allowlist."""
    allowed = restrictions.get(mode)
    return tuple(action for action in offered if allowed is None or action in allowed)
