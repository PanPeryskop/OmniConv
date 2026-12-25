import re
from bisect import bisect_left

from .sheet_cells import column_number

STRING_RE = re.compile(r'"(?:[^"]|"")*"')
AREA_RE = re.compile(
    r"(?P<sheet>(?:'(?:[^']|'')+'|[\w.\u00c0-\uffff]+(?::[\w.\u00c0-\uffff]+)?)!)?"
    r"(?:(?P<one>\$?[A-Z]{1,3}\$?\d{1,7})(?::(?P<two>\$?[A-Z]{1,3}\$?\d{1,7}))?|(?P<left>\$?[A-Z]{1,3}):(?P<right>\$?[A-Z]{1,3})|(?P<top>\$?\d{1,7}):(?P<bottom>\$?\d{1,7}))(?![\w(.!])",
    re.I,
)
WIDE_RE = re.compile(r'\b(?:INDIRECT|OFFSET)\s*\(', re.I)
NAME_RE = re.compile(r"(?<![\w.'!\]\[])[A-Za-z_\\\u00c0-\uffff][\w.\\]*(?![\w.(!'])")
OUTSIDE_RE = re.compile(r"\[\d+\]")
LAST_ROW, LAST_COLUMN = 1048576, 16384


def sheet_words(name):
    return re.compile(rf"(?:(?<![\w.'])(?:[\w.]+:)?{re.escape(name)}(?::[\w.]+)?|'(?:[^']+:)?{re.escape(name.replace(chr(39), chr(39) * 2))}(?::[^']+)?')!", re.I)


def split(cell):
    found = re.fullmatch(r'([A-Z]+)(\d+)', cell.replace('$', '').upper())
    return column_number(found[1]), int(found[2])


def inside(numbers, low, high):
    at = bisect_left(numbers, low)
    return at < len(numbers) and numbers[at] <= high


class Removed:
    def __init__(self, sheets=(), order=(), areas=None, names=(), outside=False):
        self.sheets, self.order = [(name, sheet_words(name)) for name in sheets], list(order)
        self.areas, self.names, self.outside = areas or {}, {name.lower() for name in names}, outside

    def spans(self, name):
        if ':' not in name or not self.sheets:
            return False
        first, _, last = name.partition(':')
        low = [sheet.lower() for sheet in self.order]
        if first.lower() not in low or last.lower() not in low:
            return False
        between = low[low.index(first.lower()):low.index(last.lower()) + 1]
        return any(sheet.lower() in between for sheet, _words in self.sheets)

    def touches(self, formula, sheet, size=(0, 0)):
        text = STRING_RE.sub('""', formula)
        if self.outside and OUTSIDE_RE.search(text) or any(words.search(text) for _name, words in self.sheets) or '#REF!' in text and self.sheets:
            return True
        if (self.sheets or self.areas) and WIDE_RE.search(text):
            return True
        if self.names and any(match[0].lower() in self.names for match in NAME_RE.finditer(text)):
            return True
        if self.areas and '[' in text and not OUTSIDE_RE.search(text):
            return True
        for match in AREA_RE.finditer(text) if self.areas or ':' in text else ():
            named = (match['sheet'] or '')[:-1].strip("'").replace("''", "'")
            if self.spans(named):
                return True
            area = self.areas.get((named or sheet).lower())
            if area and self.meets(area, match, size):
                return True
        return False

    @staticmethod
    def meets(area, match, size):
        rows, columns = area
        if match['one']:
            left, top = split(match['one'])
            right, bottom = split(match['two']) if match['two'] else (left, top)
        elif match['left']:
            left, right, top, bottom = column_number(match['left'].replace('$', '').upper()), column_number(match['right'].replace('$', '').upper()), 1, LAST_ROW
        else:
            top, bottom, left, right = int(match['top'].replace('$', '')), int(match['bottom'].replace('$', '')), 1, LAST_COLUMN
        left, right, top, bottom = min(left, right), max(left, right) + size[1], min(top, bottom), max(top, bottom) + size[0]
        return inside(columns, left, right) or inside(rows, top, bottom)
