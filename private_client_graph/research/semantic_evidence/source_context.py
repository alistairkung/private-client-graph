"""Select bounded context around exact occurrences in a verified Source."""
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

_CONTEXT_LIMIT = 400
_BLANK_LINE = re.compile(r'\r?\n(?:[^\S\r\n]*\r?\n)+')
_NUMBER = r'\d+(?:\.\d+)*[A-Za-z]?'
_PLAIN_CLAUSE = rf'clause[ \t]+(?:{_NUMBER}(?:[ \t]*[:—–][^\r\n]*|[ \t]*(?=\r?$))|[^\d:\r\n][^:\r\n]*:[^\r\n]*)'
_HEADING = re.compile(
    rf'^[ \t]*(?:\#{{1,6}}[ \t]+(?P<markdown>[^\r\n]+)|'
    rf'(?P<plain>{_PLAIN_CLAUSE}|{_NUMBER}[.)][ \t]+[^\r\n]+))',
    re.IGNORECASE | re.MULTILINE,
)
_HEADING_NUMBER = re.compile(rf'^(?:clause\s+)?({_NUMBER})(?=$|[\s.)—–:-])', re.IGNORECASE)
_CLAUSE_NUMBER = re.compile(rf'\bclause\s+({_NUMBER})(?!\w|\.\d)', re.IGNORECASE)
_NAMED_CLAUSE = re.compile(r'\bclause\s+["“]([^"”\n]+)["”]', re.IGNORECASE)


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)


class SourceContextSpan(Contract):
    id: str
    start: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=_CONTEXT_LIMIT)
    clause: str | None = None


class QuotationOccurrence(Contract):
    id: str
    start: int = Field(ge=0)
    spans: tuple[SourceContextSpan, ...]

    def span(self, identity: str) -> SourceContextSpan | None:
        return next((span for span in self.spans if span.id == identity), None)


@dataclass(frozen=True)
class _Heading:
    start: int
    end: int
    text: str
    aliases: frozenset[str]


def quotation_occurrences(source: str, quote_id: str, quote: str) -> tuple[QuotationOccurrence, ...]:
    """Anchor all occurrences, including overlaps, without using the approved member."""
    if not quote.strip():
        raise ValueError('Cannot locate a blank attachment')
    breaks = tuple(_BLANK_LINE.finditer(source))
    break_starts = [match.start() for match in breaks]
    break_ends = [match.end() for match in breaks]
    clause = _referenced_clause(source, quote)
    leading = len(quote) - len(quote.lstrip())
    content_end = len(quote.rstrip())
    found = []
    for number, match in enumerate(re.finditer(f'(?={re.escape(quote)})', source), 1):
        start = match.start()
        end = start + len(quote)
        identity = f'{quote_id}.{number}'
        previous = bisect_right(break_ends, start + leading)
        following = bisect_left(break_starts, start + content_end)
        first = max(start - _CONTEXT_LIMIT, break_ends[previous - 2] if previous >= 2 else 0)
        last = min(end + _CONTEXT_LIMIT, break_starts[following + 1]
                   if following + 1 < len(break_starts) else len(source))
        spans = [
            SourceContextSpan(id=f'{identity}.{label}', start=offset, text=text)
            for label, offset, text in (('before', first, source[first:start]), ('after', end, source[end:last]))
            if text.strip()
        ]
        if clause:
            spans.append(SourceContextSpan(id=f'{identity}.clause', start=clause.start,
                                           text=source[clause.start:clause.end], clause=clause.text))
        found.append(QuotationOccurrence(id=identity, start=start, spans=tuple(spans)))
    return tuple(found)


def _referenced_clause(source: str, quote: str) -> _Heading | None:
    references = {match[1].casefold() for match in _CLAUSE_NUMBER.finditer(quote)}
    references.update(_normalise(match[1]) for match in _NAMED_CLAUSE.finditer(quote))
    headings = _headings(source)
    normalised_quote = _normalise(quote)
    for heading in headings:
        # Plain-language named references also work when they repeat the heading title.
        for alias in heading.aliases:
            if re.fullmatch(_NUMBER, alias) is None and re.search(
                    rf'\bclause\s+{re.escape(alias)}(?=$|[\s.,;:)])', normalised_quote):
                references.add(alias)
    if len(references) != 1:
        return None
    reference, = references
    matches = [heading for heading in headings if reference in heading.aliases]
    return matches[0] if len(matches) == 1 else None


def _headings(source: str) -> tuple[_Heading, ...]:
    matches = tuple(_HEADING.finditer(source))
    return tuple(
        _Heading(match.start(), min(match.start() + _CONTEXT_LIMIT,
                                    matches[index + 1].start() if index + 1 < len(matches) else len(source)),
                 text, _heading_aliases(text))
        for index, match in enumerate(matches)
        for text in (match['markdown'] or match['plain'],)
    )


def _heading_aliases(text: str) -> frozenset[str]:
    number = _HEADING_NUMBER.match(text)
    if number is None:
        return frozenset({_normalise(re.sub(r'^clause\s+', '', text, flags=re.I))})
    title = _normalise(text[number.end():].lstrip(' .)—–:-'))
    return frozenset({number[1].casefold(), title} - {''})


def _normalise(text: str) -> str:
    return ' '.join(text.casefold().split())
