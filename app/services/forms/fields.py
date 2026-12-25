from dataclasses import asdict, dataclass, field, fields

KINDS = ('text', 'check', 'radio', 'choice', 'signature')
OWN = 'self'
ON = 'on'


@dataclass
class Field:
    id: str
    kind: str
    page: int = 0
    rect: tuple = ()
    label: str = ''
    help: str = ''
    group: str = ''
    sections: list = field(default_factory=list)
    name: str = ''
    value: str = ''
    options: list = field(default_factory=list)
    cells: int = 0
    row: int = 0
    max_length: int = 0
    multiline: bool = False
    required: bool = False
    area: tuple = ()
    line: str = ''
    place: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    keys: tuple = ()
    either: bool = False
    person: str = OWN
    guard: str = ''
    found_by: str = ''

    @property
    def section(self):
        return self.sections[-1] if self.sections else ''

    @property
    def about(self):
        return ' '.join(part for part in (self.label, self.help) if part)

    def as_dict(self):
        return asdict(self)


def from_dict(data):
    known = {item.name for item in fields(Field)}
    return Field(**{key: value for key, value in data.items() if key in known})
