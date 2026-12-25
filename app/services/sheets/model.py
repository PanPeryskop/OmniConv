from dataclasses import dataclass, field
from typing import Any, NamedTuple

GENERAL = 'General'


class Cell(NamedTuple):
    value: Any
    format: str = GENERAL
    bold: bool = False
    text: str = None


@dataclass
class Sheet:
    name: str
    rows: list
    widths: dict = field(default_factory=dict)
    merged: list = field(default_factory=list)
    pictures: list = field(default_factory=list)
    hidden_rows: set = field(default_factory=set)
    hidden_columns: set = field(default_factory=set)

    @property
    def width(self):
        return max(map(len, self.rows), default=0)

    @property
    def empty(self):
        return not self.rows and not self.pictures

    def cell(self, row, column):
        cells = self.rows[row]
        return cells[column] if column < len(cells) else None


@dataclass
class Book:
    sheets: list
    notes: list = field(default_factory=list)
    unseen: int = 0
    charts: int = 0

    def note(self, code, count=1):
        if count:
            self.notes.append((code, count))


def is_empty(cell):
    return cell is None or cell.value is None or cell.value == ''


def trimmed(rows):
    rows = [row[:next((index + 1 for index in range(len(row) - 1, -1, -1) if not is_empty(row[index])), 0)] for row in rows]
    while rows and not rows[-1]:
        rows.pop()
    return rows


def has_header(rows):
    if len(rows) < 2 or not rows[0]:
        return False
    names = [cell.value if cell else None for cell in rows[0]]
    return all(isinstance(name, str) and name.strip() for name in names) and len(set(names)) == len(names) and max(map(len, rows[1:200])) <= len(names)


def on_screen(sheet):
    if not sheet.hidden_rows and not sheet.hidden_columns:
        return sheet
    rows = [number for number in range(len(sheet.rows)) if number not in sheet.hidden_rows]
    columns = [number for number in range(sheet.width) if number not in sheet.hidden_columns]
    moved_rows, moved_columns = ({old: new for new, old in enumerate(kept)} for kept in (rows, columns))
    merged = []
    for top, left, bottom, right in sheet.merged:
        lines, places = ([moved[number] for number in range(first, last + 1) if number in moved] for moved, first, last in ((moved_rows, top, bottom), (moved_columns, left, right)))
        if lines and places and (len(lines) > 1 or len(places) > 1):
            merged.append((lines[0], places[0], lines[-1], places[-1]))
    return Sheet(
        sheet.name, [[sheet.cell(row, column) for column in columns] for row in rows],
        {moved_columns[column]: width for column, width in sheet.widths.items() if column in moved_columns}, merged, sheet.pictures,
    )
