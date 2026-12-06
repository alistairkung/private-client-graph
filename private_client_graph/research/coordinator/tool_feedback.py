"""Bounded, data-only feedback for rejected native tool arguments."""

from pydantic import ValidationError


class ToolValidationError(ValueError):
    def __init__(self, tool: str | None, *, field: str, code: str, message: str, instruction: str | None = None):
        self.tool = tool
        self.instruction = instruction
        self.issues = [{'field': field, 'code': code, 'message': message}]
        super().__init__(message)

    @classmethod
    def from_validation(cls, tool: str, invalid: ValidationError) -> 'ToolValidationError':
        details = invalid.errors(include_input=False, include_url=False, include_context=False)
        issues = [{'field': _visible('.'.join(map(str, issue['loc'])) or 'arguments', 100),
                   'code': issue['type'], 'message': _visible(issue['msg'], 180)} for issue in details[:5]]
        error = cls(tool, field='arguments', code='invalid_arguments', message='The tool arguments did not validate.')
        error.issues = issues
        error.args = ('; '.join(f'{issue["field"]}: {issue["message"]}' for issue in issues),)
        return error

    def rejection(self) -> dict:
        instruction = self.instruction or (
            f'Submit a corrected {self.tool} call using the advertised fields and study identifiers.'
            if self.tool else 'Submit exactly one call using a currently advertised tool.'
        )
        return {'status': 'rejected', 'reason': str(self), 'validation_feedback': {
            'tool': self.tool, 'issues': self.issues, 'instruction': instruction,
        }}


def _visible(value: str, limit: int) -> str:
    return ''.join(char if char.isprintable() else ' ' for char in value[:limit])
