"""Progress counters derived from application-validated turn evidence."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal


ProgressMode = Literal['explore', 'decide', 'close']


@dataclass
class Progress:
    """Formal advances reset stagnation. New observations can reset drift."""

    stalled: int = 0
    drift: int = 0
    corrections: int = 0
    observations: int = 0
    _advances: set[str] = field(default_factory=set)

    def record(self, advances: Iterable[str] = (), *, observed: bool = False, rejected: bool = False) -> bool:
        keys = set(advances)
        advanced = bool(keys - self._advances)
        self._advances.update(keys)
        self.stalled = 0 if advanced else self.stalled + 1
        self.drift = 0 if advanced or observed else self.drift + 1
        self.corrections = self.corrections + 1 if rejected else 0
        self.observations += int(observed)
        return advanced

    def mode(self, *, used: int, ceiling: int, discretionary: int, stagnation: int, completion: int,
             resolving_commitment: bool = False) -> ProgressMode:
        if used >= ceiling - completion:
            return 'close'
        if resolving_commitment or used >= discretionary or self.stalled >= stagnation:
            return 'decide'
        return 'explore'
