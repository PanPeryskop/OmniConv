import hashlib
from dataclasses import dataclass, field

from .tagged import Coded, plain


@dataclass
class Segment:
    key: str
    source: str
    kind: str = 'text'
    number: int = 0
    place: str = ''
    limit: int = None
    kept: frozenset = frozenset()
    literals: dict = field(default_factory=dict)
    target: str = None
    marked: bool = False
    spot: dict = None
    reasons: list = field(default_factory=list)

    @property
    def text(self):
        return plain(self.source, self.literals)


@dataclass
class Content:
    segments: list
    notes: list = field(default_factory=list)


def make_segment(part, position, coded: Coded, **values):
    digest = hashlib.sha256(coded.source.encode()).hexdigest()[:10]
    return Segment(f'{part}:{position}:{digest}', coded.source, kept=frozenset(coded.kept), literals=coded.literals, **values)


def translations(segments):
    return {segment.key: segment for segment in segments if segment.target is not None and (segment.target != segment.source or segment.marked)}
