from dataclasses import dataclass

from .build import cut
from .models import page_models

SMALLEST = 12


@dataclass
class Place:
    row: int
    column: int
    row_span: int
    column_span: int
    box: tuple


def read_table(picture, box):
    if not page_models.reads_tables():
        return []
    piece, left, top = cut(picture, box)
    if min(piece.shape[:2]) < SMALLEST:
        return []
    with page_models.busy:
        table = page_models.tables().read(piece.copy())
    if table.n_rows < 2 or table.n_cols < 2:
        return []
    return [Place(cell.row, cell.col, cell.row_span, cell.col_span, (cell.box[0] + left, cell.box[1] + top, cell.box[2] + left, cell.box[3] + top)) for cell in table.cells]
