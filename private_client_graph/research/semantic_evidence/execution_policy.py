"""Fault isolation for a task's ordered, individually sealed judge attempts."""
from dataclasses import dataclass
from typing import Protocol

from private_client_graph.research.provider import ModelResponse

_TRANSPORT_ERRORS = frozenset({
    'APIConnectionError', 'APITimeoutError', 'OpenAIConnectionError', 'OpenAITimeoutError',
    'ConnectError', 'ConnectTimeout', 'ReadError', 'ReadTimeout', 'WriteError', 'WriteTimeout',
    'PoolTimeout', 'RemoteProtocolError', 'ConnectionError', 'TimeoutError',
})
SYSTEMIC_TRANSPORT_STOP = 'Systemic provider failure after three consecutive transport failures.'


class ProviderReceipt(Protocol):
    @property
    def response(self) -> ModelResponse | None: ...

    @property
    def provider_error(self) -> str | None: ...

    @property
    def provider_status_code(self) -> int | None: ...


@dataclass(frozen=True)
class ProviderOutcome:
    transport_failure: bool = False
    hard_stop: str | None = None


def provider_outcome(receipt: ProviderReceipt, *, model: str, max_input: int, max_output: int) -> ProviderOutcome:
    """Separate provider integrity and availability from the semantic response's validity."""
    response = receipt.response
    status = receipt.provider_status_code
    if response is None:
        if not receipt.provider_error:
            return ProviderOutcome(hard_stop='A sealed receipt lacks a provider outcome.')
        if status in (401, 402, 403):
            return ProviderOutcome(hard_stop=f'Provider authorization or billing denied (HTTP {status}).')
        if status == 404:
            return ProviderOutcome(hard_stop='The frozen provider endpoint or model is unavailable (HTTP 404).')
        if status in (408, 429) or (status is not None and 500 <= status <= 599):
            return ProviderOutcome(transport_failure=True)
        if status is not None and 400 <= status <= 499:
            return ProviderOutcome()
        if status is None and receipt.provider_error in _TRANSPORT_ERRORS:
            return ProviderOutcome(transport_failure=True)
        return ProviderOutcome(hard_stop='Unclassified local client or infrastructure failure.')
    if receipt.provider_error or status is not None:
        return ProviderOutcome(hard_stop='A sealed response conflicts with its provider error.')
    if response.returned_model != model:
        return ProviderOutcome(hard_stop='Provider did not return the frozen judge model.')
    usage = response.usage
    if usage.input_tokens is None or usage.output_tokens is None:
        return ProviderOutcome(hard_stop='A completed provider response lacks reported token usage.')
    if (not 0 <= usage.input_tokens <= max_input or not 0 <= usage.output_tokens <= max_output
            or not 0 <= (usage.cached_tokens or 0) <= usage.input_tokens):
        return ProviderOutcome(hard_stop='Reported token usage exceeded or invalidated the approved envelope.')
    return ProviderOutcome()


class AssessmentStopped(ValueError):
    """A retained provider fault disallows further assessment dispatch."""


@dataclass(frozen=True)
class FaultState:
    consecutive_transport_failures: int = 0
    stop: str | None = None

    def advance(self, outcome: ProviderOutcome) -> 'FaultState':
        if self.stop:
            return self
        if outcome.hard_stop:
            return FaultState(self.consecutive_transport_failures, outcome.hard_stop)
        streak = self.consecutive_transport_failures + 1 if outcome.transport_failure else 0
        return FaultState(streak, SYSTEMIC_TRANSPORT_STOP if streak >= 3 else None)

    def require_dispatch(self) -> None:
        if self.stop:
            raise AssessmentStopped(self.stop)
