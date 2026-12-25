import copy
import os

from . import anki_view, file_table, reviews
from .anki_source import OCR_KINDS

AROUND = 240


def excerpt(source, cell):
    place = cell['place']
    if source['kind'] in OCR_KINDS or place.get('unit') is None:
        return None
    found = anki_view.excerpt(source['segments'], place['unit'], cell['quote'])
    return [found['before'][-AROUND:], found['after'][:AROUND]] if found['quote'] else None


def cell_id(row, column):
    return f'r{row}c{column}'


def items_of(columns, rows, sources):
    many = {row['file'] for number, row in enumerate(rows) if number and rows[number - 1]['file'] == row['file']}
    items, line, last = [], 0, None
    for number, row in enumerate(rows):
        line = line + 1 if row['file'] == last else 1
        last = row['file']
        for column, cell in enumerate(row['cells']):
            if not cell['value']:
                continue
            place, source = cell['place'], sources.get((cell['place'] or {}).get('file_id'))
            items.append({
                'id': cell_id(number, column), 'kind': cell['kind'], 'label': columns[column], 'group': f'{row["file"]} · {line}' if row['file'] in many else row['file'],
                'before': '', 'value': cell['value'], 'unit': cell['unit'], 'quote': cell['quote'], 'unsure': cell['unsure'], 'reason': 'no_proof' if cell['unsure'] else '',
                'place': {'file': place['file_id'], 'page': place.get('page'), 'context': excerpt(source, cell)} if source else None,
            })
    return items


def keep(owner, title, columns, rows, sources, language, job_id):
    sources = {source['id']: source for source in sources}
    items = items_of(columns, rows, sources)
    used = {item['place']['file'] for item in items if item['place']}
    files = {name: (source['path'], source['name']) for name, source in sources.items() if name in used}
    return reviews.reviews.create(owner, 'table', title, items, files, {'columns': columns, 'rows': rows}, language=language, job_id=job_id)


def corrected(cell, answer):
    answer = answer.strip()
    if cell['kind'] == 'number':
        number = file_table.number_of(answer.removesuffix(cell['unit']) if cell['unit'] else answer)
        return {'kind': 'text', 'unit': '', 'value': answer} if number is None else {'value': file_table.written(number)}
    if cell['kind'] == 'date' and not file_table.date_of(answer):
        return {'kind': 'text', 'value': answer}
    return {'value': answer}


def rows_after(review):
    rows = copy.deepcopy(review.data['rows'])
    for number, row in enumerate(rows):
        for column, cell in enumerate(row['cells']):
            item = review.by_id.get(cell_id(number, column))
            if not item or item['state'] == 'open':
                continue
            cell['unsure'] = False
            if item['state'] == 'edited':
                cell.update(corrected(cell, item['answer']))
            elif item['state'] == 'rejected':
                cell['value'] = ''
    return rows


def apply(review, folder):
    name = f'{file_table.SHEETS.get(review.language, file_table.SHEETS["en"])[0]}.xlsx'
    path = os.path.join(folder, name)
    file_table.write_table(path, review.data['columns'], rows_after(review), review.language)
    return path, name


reviews.register('table', apply)
