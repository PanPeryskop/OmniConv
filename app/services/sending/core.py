import re
import time

from ...utils.exceptions import CodedError

MAX_FILE = 1024 ** 3
MAX_SECONDS = 600
MAX_ITEMS = 60
MAX_QUOTE = 240
MAX_PHRASES = 400
SHORTEST_PHRASE = 4
PICTURES = ('jpg', 'jpeg', 'png', 'webp', 'tiff', 'tif', 'heic', 'heif', 'gif')
OFFICE = ('docx', 'xlsx', 'pptx')
CHECKED = ('pdf', *OFFICE, *PICTURES)
GROUPS = {
    'who': ('metadata', 'gps', 'camera', 'thumbnail', 'paths', 'custom', 'versions'),
    'hidden': (
        'covered', 'behind_picture', 'invisible', 'off_page', 'layers', 'hidden_text', 'hidden_sheets', 'hidden_cells', 'speaker_notes', 'hidden_slides', 'off_slide',
        'cropped', 'pivot', 'embedded', 'attachments', 'extra',
    ),
    'talk': ('comments', 'changes'),
    'active': ('fields', 'actions', 'links'),
}
CHOSEN = ('metadata', 'gps', 'camera', 'thumbnail', 'paths', 'custom', 'versions', 'covered')
WAYS = {'fields': ('flat', 'clear'), 'changes': ('accept',)}


def short(text, limit=MAX_QUOTE):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else f'{text[:limit - 1]}…'


class Clock:
    def __init__(self, seconds=MAX_SECONDS):
        self.until = time.monotonic() + seconds

    def check(self):
        if time.monotonic() > self.until:
            raise CodedError('err_check_slow', 'The check took too long')


class Found:
    def __init__(self):
        self.kinds, self.phrases = {}, {}
        self.warnings, self.unchecked = [], []

    def add(self, kind, quote='', count=1, secret=True, **place):
        entry = self.kinds.setdefault(kind, {'kind': kind, 'count': 0, 'items': []})
        entry['count'] += count
        if len(entry['items']) < MAX_ITEMS:
            entry['items'].append({'quote': short(quote), **{key: value for key, value in place.items() if value not in (None, '')}})
        if secret and quote:
            self.remember(kind, quote)

    def remember(self, kind, text):
        known = self.phrases.setdefault(kind, [])
        text = ' '.join(str(text).split())
        if len(re.sub(r'\W', '', text)) >= SHORTEST_PHRASE and len(known) < MAX_PHRASES and text not in known:
            known.append(text)

    def tell(self, kind, **values):
        if kind in self.kinds:
            self.kinds[kind].update(values)

    def warn(self, code):
        if code not in self.warnings:
            self.warnings.append(code)

    def skip(self, code, count=1, **details):
        known = next((note for note in self.unchecked if note['code'] == code), None)
        if known:
            known['count'] += count
        else:
            self.unchecked.append({'code': code, 'count': count, **details})

    def listed(self):
        order = [(group, kind) for group, kinds in GROUPS.items() for kind in kinds]
        return [
            {**self.kinds[kind], 'group': group, 'chosen': kind in CHOSEN, 'ways': list(WAYS.get(kind, ('remove',))), 'more': self.kinds[kind]['count'] - len(self.kinds[kind]['items'])}
            for group, kind in order if kind in self.kinds
        ]


def checked_choices(raw):
    known = {kind for kinds in GROUPS.values() for kind in kinds}
    if not isinstance(raw, dict):
        return {}
    chosen = {}
    for kind, way in raw.items():
        ways = WAYS.get(kind, ('remove',))
        if kind in known and way:
            chosen[kind] = way if way in ways else ways[0]
    return chosen
