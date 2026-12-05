"""Reserve an implementation opportunity within the existing OpenCode request ceiling."""

from collections.abc import Mapping
from dataclasses import dataclass, field
import json

from private_client_graph.research.artifacts import BudgetExceeded


ACTION_CHECKPOINT = 5
_REPEAT_LIMIT = 2
_INSPECTION = {'read', 'glob', 'grep'}
_MUTATION = {'edit', 'apply_patch', 'write', 'multiedit'}


@dataclass
class CodingProgress:
    """Track observed tool work across OpenCode's native compaction boundaries.

    Tool messages guide focus only. The sealed Git diff and independent tests
    remain the authority for implementation and admission.
    """

    contract: str
    turns: int = 0
    read_repeats: int = 0
    edits_reported: bool = False
    calls_seen: set[str] = field(default_factory=set)
    reads_seen: set[tuple[str, str]] = field(default_factory=set)

    def prepare(self, body: dict) -> dict:
        messages = body.get('messages')
        if not isinstance(messages, list) or not messages or not isinstance(messages[0], dict):
            return body
        self.turns += 1
        self._observe(messages)
        offered = body.get('tools', [])
        if not isinstance(offered, list) or any(not isinstance(row, dict) for row in offered):
            return body
        focus = self.turns >= ACTION_CHECKPOINT or self.read_repeats >= _REPEAT_LIMIT
        system = str(messages[0].get('content', ''))
        if messages[0].get('role') != 'system':
            return body

        notes = []
        visible_contract = any(isinstance(row, dict) and row.get('role') == 'user'
                               and row.get('content') == self.contract for row in messages)
        if not visible_contract:
            notes.append('Original frozen implementation brief:\n' + self.contract)
        if not offered:
            notes.append('Preserve the exact task, relevant file paths, outstanding work and any completed edits in the checkpoint.')
        elif self.edits_reported:
            notes.append('A workspace edit was reported. Verify the actual diff and run a focused offline check.')
        elif focus:
            notes.append(
                'Use the evidence already gathered to implement the smallest scientifically faithful change now. '
                'The next opportunity is reserved for workspace edits. If the evidence does not support an edit '
                'or the contract requires an unavailable capability or protected path, report that blocker and stop.'
            )
            offered = [tool for tool in offered if _tool_name(tool) in _MUTATION]
        result = dict(body)
        if notes:
            result['messages'] = [dict(messages[0], content=system + '\n\n' + '\n\n'.join(notes)), *messages[1:]]
        if offered != body.get('tools', []):
            result['tools'] = offered
            if not offered:
                result.pop('tool_choice', None)
        return result

    def _observe(self, messages: list) -> None:
        tool_results = {row.get('tool_call_id') for row in messages if isinstance(row, dict)
                        and row.get('role') == 'tool' and isinstance(row.get('tool_call_id'), str)}
        for row in messages:
            if not isinstance(row, dict) or not isinstance(row.get('tool_calls'), list):
                continue
            for call in row['tool_calls']:
                if not isinstance(call, dict) or not isinstance(call.get('id'), str):
                    continue
                identity = call['id']
                if identity not in tool_results or identity in self.calls_seen:
                    continue
                self.calls_seen.add(identity)
                self._observe_call(call)

    def _observe_call(self, call: Mapping) -> None:
        name = _tool_name(call)
        if name in _MUTATION:
            self.edits_reported = True
        if name in _INSPECTION:
            args = call['function'].get('arguments', '')
            if not isinstance(args, str):
                return
            try:
                key = name, json.dumps(json.loads(args), sort_keys=True)
            except ValueError:
                return
            self.read_repeats += key in self.reads_seen
            self.reads_seen.add(key)


def _tool_name(row: Mapping) -> str | None:
    function = row.get('function')
    if isinstance(function, dict) and isinstance(function.get('name'), str):
        return function['name']
    return None


class EnforcedCodingProgress:
    """Plan supported OpenCode tools from the actual workspace and bound request count."""

    def __init__(self, contract: str, limit: int):
        self.observations = CodingProgress(contract)
        self.limit = limit
        self.verification_revision: str | None = None
        self.local_compaction_at = -1

    def prepare(self, body: dict, workspace_revision: str | None) -> tuple[dict, dict]:
        progress = self.observations
        workspace_changed = workspace_revision is not None
        remaining = self.limit - progress.turns
        if remaining <= 0:
            raise BudgetExceeded('The approved coding request limit has been reached')
        messages = body.get('messages')
        tools = body.get('tools', [])
        if (not isinstance(messages, list) or not messages or not isinstance(messages[0], dict)
                or messages[0].get('role') != 'system' or not isinstance(messages[0].get('content'), str)
                or not isinstance(tools, list) or any(not isinstance(tool, dict) for tool in tools)):
            raise ValueError('Expected the pinned OpenCode chat envelope')
        progress._observe(messages)
        allowed: set[str]
        if not tools and remaining <= 4:
            if self.local_compaction_at == progress.turns:
                raise BudgetExceeded('OpenCode could not continue after protected local compaction')
            self.local_compaction_at = progress.turns
            return body, self._observation('local_compact', workspace_revision, remaining)
        progress.turns += 1
        if not tools:
            phase, allowed = 'compact', set()
        elif remaining == 1 or (remaining == 2 and not workspace_changed):
            phase, allowed = 'close', set()
        elif workspace_changed:
            if self.verification_revision != workspace_revision or remaining == 2:
                self.verification_revision = workspace_revision
                phase, allowed = 'verify', {'read', 'bash'}
            else:
                phase, allowed = 'correct', _MUTATION | {'read', 'bash'}
        elif remaining <= 4 or progress.turns >= ACTION_CHECKPOINT or progress.read_repeats >= _REPEAT_LIMIT:
            phase, allowed = 'edit', _MUTATION
        else:
            phase, allowed = 'explore', _INSPECTION | _MUTATION
        note = {
            'compact': 'Keep the exact task, known file locations and outstanding work.',
            'close': 'Summarize the changes and focused check, or state the concrete blocker. Use no tools.',
            'explore': 'Gather only what you need for a faithful edit. You may edit immediately.',
            'edit': 'Use the protected edit opportunity now. If the contrast is infeasible, state the blocker.',
            'verify': 'Verify the actual diff. The trusted runner performs offline tests in a separate sandbox.',
            'correct': 'Correct any concrete issue within the commitment, or finish with the evidence available.',
        }[phase]
        retained = self._observation(phase, workspace_revision, remaining - 1)
        brief_present = any(message.get('role') == 'user' and message.get('content') == progress.contract
                            for message in messages if isinstance(message, dict))
        brief = '' if brief_present else '\nOriginal frozen implementation brief:\n' + progress.contract
        status = f'Coding phase {phase}. Authorized coding requests after this request: {remaining - 1}. '
        status += f'An edit attempt was observed: {progress.edits_reported}. Workspace changed: {workspace_changed}. '
        if workspace_revision:
            status += f'Workspace observation: {workspace_revision}. '
        revised = dict(body, tools=[tool for tool in tools if _tool_name(tool) in allowed], parallel_tool_calls=False,
                       messages=[dict(messages[0], content=messages[0]['content'] + '\n\n' + status + note + brief),
                                 *messages[1:]])
        if not revised['tools']:
            revised.pop('tool_choice', None)
        return revised, retained


    def _observation(self, phase: str, workspace_revision: str | None, remaining: int) -> dict:
        return {'phase': phase, 'workspace_changed': workspace_revision is not None,
                'workspace_revision': workspace_revision, 'requests_remaining_after': remaining,
                'edit_attempt_observed': self.observations.edits_reported}
