import dataclasses
import typing
from dataclasses import dataclass, field

from ...utils.exceptions import CodedError

VERSION = 1
KINDS = (
    'title', 'heading', 'paragraph', 'list_item', 'table', 'picture', 'caption', 'formula', 'header', 'footer',
    'page_number', 'footnote', 'stamp', 'signature', 'code',
)
ORIGINS = ('pdf_text', 'ocr', 'model', 'user')
STATES = ('sure', 'doubt', 'accepted', 'edited')
REASONS = ('readings_differ', 'low_score', 'digits', 'checksum', 'sum', 'no_such_date', 'unreadable', 'no_check')
EDGE_KINDS = ('header', 'footer', 'page_number')


@dataclass
class Reading:
    text: str
    source: str = 'ocr'
    score: float | None = None


@dataclass
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    script: str = ''
    link: str = ''
    color: str = ''
    box: tuple[float, ...] | None = None
    score: float | None = None
    doubt: str = ''
    readings: list[Reading] = field(default_factory=list)
    picture: str = ''
    latex: str = ''
    outline: str = ''


@dataclass
class Cell:
    row: int
    column: int
    row_span: int = 1
    column_span: int = 1
    header: bool = False
    blocks: list['Block'] = field(default_factory=list)
    box: tuple[float, ...] | None = None

    @property
    def text(self):
        return '\n'.join(block.text for block in self.blocks)


@dataclass
class Block:
    id: str
    kind: str = 'paragraph'
    box: tuple[float, ...] | None = None
    quad: tuple[float, ...] | None = None
    order: int = 0
    spans: list[Span] = field(default_factory=list)
    level: int = 0
    list_kind: str = ''
    marker: str = ''
    cells: list[Cell] = field(default_factory=list)
    picture: str = ''
    latex: str = ''
    align: str = ''
    size: float | None = None
    parent: str = ''
    score: float | None = None
    origin: str = 'ocr'
    state: str = 'sure'

    @property
    def text(self):
        if self.cells:
            return '\n'.join('\t'.join(cell.text.replace('\n', ' ') for cell in row) for row in self.rows())
        return ''.join(span.text for span in self.spans)

    def rows(self):
        rows = {}
        for cell in sorted(self.cells, key=lambda cell: (cell.row, cell.column)):
            rows.setdefault(cell.row, []).append(cell)
        return list(rows.values())

    @property
    def shape(self):
        return (
            max((cell.row + cell.row_span for cell in self.cells), default=0),
            max((cell.column + cell.column_span for cell in self.cells), default=0),
        )


@dataclass
class Part:
    box: tuple[float, ...]
    core: tuple[float, ...]
    readings: list[Reading] = field(default_factory=list)


@dataclass
class Page:
    number: int
    width: float
    height: float
    turn: int = 0
    picture: str = ''
    to_source: tuple[float, ...] | None = None
    columns: int = 1
    blocks: list[Block] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)

    def source_points(self, box):
        x0, y0, x1, y1 = box
        a, b, c, d, e, f, g, h, i = self.to_source or (1, 0, 0, 0, 1, 0, 0, 0, 1)
        points = []
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            depth = g * x + h * y + i
            points += [(a * x + b * y + c) / depth, (d * x + e * y + f) / depth]
        return tuple(points)


@dataclass
class Doubt:
    id: str
    block: str
    reason: str
    cell: tuple[int, ...] | None = None
    span: int | None = None
    choices: list[Reading] = field(default_factory=list)
    crop: str = ''
    state: str = 'doubt'
    answer: str = ''


@dataclass
class Document:
    pages: list[Page] = field(default_factory=list)
    language: str = ''
    doubts: list[Doubt] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)
    source_name: str = ''
    version: int = VERSION

    def blocks(self, nested=False):
        for page in self.pages:
            for block in page.blocks:
                yield page, block
                if nested:
                    for cell in block.cells:
                        for inner in cell.blocks:
                            yield page, inner

    def find(self, identifier):
        return next(((page, block) for page, block in self.blocks(nested=True) if block.id == identifier), None)


class DocumentError(CodedError):
    pass


def packed(value):
    if dataclasses.is_dataclass(value):
        content = {}
        for item in dataclasses.fields(value):
            found = getattr(value, item.name)
            if item.name == 'version' or item.default is dataclasses.MISSING and item.default_factory is dataclasses.MISSING:
                content[item.name] = packed(found)
            elif found != (item.default_factory() if item.default is dataclasses.MISSING else item.default):
                content[item.name] = packed(found)
        return content
    if isinstance(value, (list, tuple)):
        return [packed(item) for item in value]
    if isinstance(value, float):
        return round(value, 4)
    return value


def unpacked(kind, content):
    origin = typing.get_origin(kind)
    if origin is list:
        inner = typing.get_args(kind)[0]
        return [unpacked(inner, item) for item in content]
    if isinstance(content, list):
        return tuple(content)
    if dataclasses.is_dataclass(kind):
        hints = typing.get_type_hints(kind)
        return kind(**{name: unpacked(hints[name], value) for name, value in content.items() if name in hints})
    return content


def as_dict(document):
    return packed(document)


def from_dict(content):
    if not isinstance(content, dict) or not isinstance(content.get('version'), int):
        raise DocumentError('err_document_damaged', 'This is not a saved document')
    if content['version'] > VERSION:
        raise DocumentError('err_document_newer', 'The document was saved by a newer version')
    try:
        return unpacked(Document, content)
    except (TypeError, AttributeError, ValueError) as error:
        raise DocumentError('err_document_damaged', 'The saved document is damaged') from error
