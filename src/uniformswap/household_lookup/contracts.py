from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class Span:
    start: int
    stop: int
    surface: str
    replacement: str
    priority: int


@dataclass(frozen=True)
class SearchTerms:
    edition: int
    stamp: str
    original: str
    changed: str
    positive: tuple[str, ...]
    excluded: tuple[str, ...]
    rewrites: tuple[Span, ...]
    carried: bool
    facts: dict


def normalize_with_offsets(raw):
    active = ''
    completed = []
    for character in raw:
        if active and not unicodedata.category(character).startswith('M'):
            completed.append(active)
            active = ''
        active += character
    if active:
        completed.append(active)
    cursor = 0
    normalized = []
    provenance = []
    for group in completed:
        following = cursor+len(group)
        span = (cursor,following)
        for char in unicodedata.normalize('NFKC',group).casefold():
            normalized.append(char)
            provenance.append(span)
        cursor = following
    return ''.join(normalized),tuple(provenance)


def normalized(raw):
    return normalize_with_offsets(raw)[0]
