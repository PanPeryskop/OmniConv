from . import pdf_ai, pdf_editor
from .pdf_page import rect_of
from .pdf_search import PLAIN_SIGNS, query_pattern

KEEP_SIZE = 1


def centre(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def holds(box, point, margin=1):
    return box[0] - margin <= point[0] <= box[2] + margin and box[1] - margin <= point[1] <= box[3] + margin


def block_of(layout, match):
    point = centre(match['rects'][0])
    return next((i for i, block in enumerate(layout['blocks']) if any(holds(rect, point) for line in block['lines'] for rect in line['rects'])), None)


def cased(found, query, replacement):
    shouting = len(found) > 1 and found.isupper() and not query.isupper()
    return replacement.upper() if shouting else replacement


def changed_chars(chars, places, query, replacement):
    for start, end in reversed(places):
        found = ''.join(char for char, _style in chars[start:end])
        new = [(char, chars[start][1]) for char in cased(found, query, replacement)]
        if not new:
            before = start == 0 or chars[start - 1][0].isspace()
            if before and end < len(chars) and chars[end][0] == ' ':
                end += 1
            elif start and end == len(chars) and chars[start - 1][0] == ' ':
                start -= 1
        chars[start:end] = new
    return chars


def chosen_places(places, matches, picked):
    if all(picked(match) for match in matches):
        return places
    if len(places) != len(matches):
        return []
    ordered = sorted(matches, key=lambda match: (round(centre(match['rects'][0])[1]), match['rects'][0][0]))
    return [place for place, match in zip(places, ordered, strict=True) if picked(match)]


def replace_on_page(layout, page, matches, search, replacement, picked=lambda match: True, allowed=None):
    groups = {}
    for match in matches:
        groups.setdefault(block_of(layout, match), []).append(match)
    pattern = query_pattern(search['query'], search.get('whole_word'), search.get('match_case'))
    changes, missed = [], sum(1 for match in groups.pop(None, []) if picked(match))
    for index, found in sorted(groups.items()):
        wanted = sum(1 for match in found if picked(match))
        block = layout['blocks'][index]
        if not wanted or (allowed is not None and index not in allowed):
            continue
        chars = pdf_ai.block_chars(block)
        before = ''.join(char for char, _style in chars)
        places = chosen_places([match.span() for match in pattern.finditer(before.translate(PLAIN_SIGNS))], found, picked)
        if not places:
            missed += wanted
            continue
        missed += max(0, wanted - len(places))
        chars = changed_chars(chars, places, search['query'], replacement)
        after = ''.join(char for char, _style in chars)
        if after == before:
            continue
        op = {**pdf_ai.block_op(page, block, after, pdf_ai.merged_runs(chars) if after.strip() else []), 'fit': KEEP_SIZE}
        changes.append({'op': op, 'block': block, 'before': before, 'after': after, 'count': len(places)})
    return changes, missed


def letter_size(op):
    return max(op['runs'], key=lambda run: len(run['t'].strip())).get('s') or 12 if op.get('runs') else 0


def layout_notes(path, page, ops, added):
    if not any(op.get('type') == 'text' and op.get('runs') for op in added):
        return [{} for _op in added]
    first = sum(1 for op in ops if op.get('type') not in pdf_editor.WHOLE_DOCUMENT)
    report = pdf_editor.check_fit(path, page, [*ops, *({**op, 'g': 'new'} for op in added)])
    notes = []
    for index, op in enumerate(added, first):
        note = {}
        scale = report.get('shrunk', {}).get(str(index))
        if scale and scale < 0.995:
            size = letter_size(op)
            note['size'] = [round(size, 1), round(size * scale, 1)]
        hits = report.get('collisions', {}).get(str(index))
        if hits:
            note['hits'] = [{'kind': hit['kind'], 'text': hit['text'], 'rect': hit['rect']} for hit in hits]
        notes.append(note)
    return notes


def page_note(page, notes):
    sizes = [note['size'] for note in notes if note.get('size')]
    hits = [hit for note in notes for hit in note.get('hits', [])]
    if not sizes and not hits:
        return None
    note = {'page': page}
    if sizes:
        note['size'] = min(sizes, key=lambda size: size[1] / size[0])
    if hits:
        note['hits'] = list(dict.fromkeys(hit['kind'] for hit in hits))
        note['rect'] = [round(value, 2) for value in rect_of(hits[0]['rect'])]
    return note


def replace_document(path, ops, search, replacement, skip=(), progress=None):
    matches, truncated = pdf_editor.search_document(path, ops, search['query'], (), search.get('whole_word'), match_case=search.get('match_case'), broken=True)
    pages = {}
    for number, match in enumerate(matches):
        pages.setdefault(match['page'], []).append((number, match))
    skip, result = set(skip), {'ops': [], 'count': 0, 'missed': 0, 'notes': [], 'truncated': truncated}
    wanted = {page: found for page, found in pages.items() if any(number not in skip for number, _match in found)}
    for done, (page, found) in enumerate(wanted.items()):
        if progress:
            progress(done, len(wanted))
        own = pdf_editor.ops_for_page(ops, page)
        layout = pdf_editor.render_preview(path, page, own, 100)
        if not layout or layout.get('ocr_pending'):
            result['missed'] += sum(1 for number, _match in found if number not in skip)
            continue
        chosen = {id(match) for number, match in found if number not in skip}
        changes, missed = replace_on_page(layout, page, [match for _number, match in found], search, replacement, lambda match, chosen=chosen: id(match) in chosen)
        added = [change['op'] for change in changes]
        note = page_note(page, layout_notes(path, page, own, added))
        result['ops'] += added
        result['count'] += sum(change['count'] for change in changes)
        result['missed'] += missed
        result['notes'] += [note] if note else []
    if progress:
        progress(len(wanted), len(wanted))
    return result
