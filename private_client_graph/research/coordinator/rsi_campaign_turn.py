"""Use the native metered reasoning journal for campaign role turns."""

from collections.abc import Callable
import json
from pathlib import Path
from typing import TYPE_CHECKING

from private_client_graph.research.benchmark_v5.contracts import Contract
from private_client_graph.research.benchmark_v5.providers import CaseProvider, Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.remediation import portable_schema
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record

from .authority import Budget, rsi_protection
from .deepseek_reasoning import sealed_reason_completion, verify_reason_request
from .tool_feedback import ToolValidationError

if TYPE_CHECKING:
    from .study import Study


Decode = Callable[[Packet, ProviderResponse], dict]

# Legacy cycles own slots 0–99. Implementation Review starts at 40 and interpretation at 60.
# Extended ordinary research and RFIs use separate ranges above all 12 legacy cycles.
_TURNS_PER_CYCLE = 100
_INLINE_RESEARCH_SLOTS = 30
_EXTENDED_RESEARCH_START = 100
_RFI_START = 200


def typed_tool(name: str, contract: type[Contract], description: str) -> dict:
    schema = contract.model_json_schema()
    portable_schema(schema, preserve_constraints=True)
    return {'type': 'function', 'function': {'name': name, 'description': description, 'parameters': schema}}


def typed_response(packet: Packet, response: ProviderResponse, contract: type[Contract]) -> Contract:
    from .agent import _decode

    name = packet.tools[0]['function']['name']
    _, action = _decode(response, (name,), corrective_feedback=True, rsi=True, extra_tools={name: contract})
    return action


def turn_path(directory: Path, cycle: int, slot: int) -> Path:
    return directory / 'turns' / f'{cycle * _TURNS_PER_CYCLE + slot:06d}'


def research_turn_path(directory: Path, cycle: int, slot: int) -> Path:
    """Keep legacy role identities and place extended research outside review slots."""
    if slot < _INLINE_RESEARCH_SLOTS:
        return turn_path(directory, cycle, slot)
    return turn_path(directory, _EXTENDED_RESEARCH_START + cycle * 2, slot - _INLINE_RESEARCH_SLOTS)


def rfi_turn_path(directory: Path, cycle: int, slot: int) -> Path:
    return turn_path(directory, _RFI_START + cycle * 3, slot)


def role_outcome(packet: Packet, response: ProviderResponse | None, decode: Decode) -> dict:
    if response is None:
        return {'status': 'provider_attempt_unavailable', 'reason': 'The request remains charged.'}
    try:
        # Role observations can contain typed tuples. Replay compares the saved JSON form.
        return json.loads(json.dumps({'status': 'accepted', **decode(packet, response)}))
    except ToolValidationError as error:
        return error.rejection()


def role_turn(study: 'Study', directory: Path, reason: CaseProvider, packet: Packet,
              protected: Budget, decode: Decode, *, coding: Budget = Budget()) -> dict:
    from .agent import _reason

    receipt = directory / 'outcome.json'
    if receipt.exists():
        return replay_turn(study.root, directory, packet, decode)
    held, response = _reason(study, directory, packet, reason, protected,
                             protected_providers=rsi_protection(study.plan, protected, coding))
    if held != packet:
        raise JournalIntegrityError('Campaign role request differs from its authorized input')
    study.check_dispatch()
    outcome = role_outcome(packet, response, decode)
    put_record(receipt, outcome)
    return outcome


def replay_turn(root: Path, directory: Path, packet: Packet, decode: Decode) -> dict:
    retained = Packet.model_validate(read_record(directory / 'request.json'))
    verify_reason_request(directory, retained)
    if retained != packet:
        raise JournalIntegrityError('Campaign role request differs from its evidence or phase')
    reply = directory / 'response.json'
    response = ProviderResponse.model_validate(read_record(reply)) if reply.exists() else None
    if response is not None:
        sealed_reason_completion(root, directory, response)
    outcome = role_outcome(packet, response, decode)
    if read_record(directory / 'outcome.json') != outcome:
        raise JournalIntegrityError('Campaign role result differs from its sealed response')
    return outcome
