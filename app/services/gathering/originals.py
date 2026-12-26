import base64
import logging
import re

from .pieces import cut, leveled, named, of_word_math, plain, tidy
from .sentences import squeezed, spans

logger = logging.getLogger(__name__)

RAISED_SHARE = 0.12
SMALLER = 0.9
MAX_DRAWINGS = 3000
BAR_WIDTHS = (4, 260)
BAR_HEIGHT = 1.6
REACH = 1.7
NEAR = 26
MARGIN = 2
PICTURE_DPI = 220
TALL_SIGNS = re.compile(r'[∑∏∫√∮⎛⎝⎞⎠]')
TALL_FONT = re.compile(r'CMEX|MathExt|Extension', re.I)
RELATION = re.compile(r'[=≈≤≥∝→⇒≡]')
WORD_TEXT = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def middle(box):
    return (box[1] + box[3]) / 2


def same_row(first, second):
    shared = min(first[3], second[3]) - max(first[1], second[1])
    return shared >= 0.5 * min(first[3] - first[1], second[3] - second[1])


def union(boxes):
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


def rows_of(block):
    rows = []
    for line in block.get('lines', ()):
        if rows and same_row(rows[-1]['bbox'], line['bbox']) and line['bbox'][0] >= rows[-1]['bbox'][2] - 2:
            rows[-1] = {'bbox': union([rows[-1]['bbox'], line['bbox']]), 'spans': [*rows[-1]['spans'], *line['spans']]}
        else:
            rows.append({'bbox': line['bbox'], 'spans': list(line['spans'])})
    return rows


def level_of(span, base):
    if span['size'] > SMALLER * base['size'] or not span['text'].strip():
        return ''
    raised = base['origin'][1] - span['origin'][1]
    return 'sup' if raised > RAISED_SHARE * base['size'] else 'sub' if raised < -RAISED_SHARE * base['size'] / 2 else ''


def row_pieces(row):
    spans_here = [span for span in row['spans'] if span['text']]
    written = [span for span in spans_here if span['text'].strip()]
    if not written:
        return []
    size = max(span['size'] for span in written)
    base = max((span for span in written if span['size'] > SMALLER * size), key=lambda span: len(span['text']))
    return tidy([[span['text'], level_of(span, base)] for span in spans_here])


def block_pieces(block):
    made = []
    for number, row in enumerate(rows_of(block)):
        made += [['\n', '']] if number else []
        made += row_pieces(row)
    return tidy(made)


def bars_of(page):
    drawings = page.get_cdrawings()
    if len(drawings) > MAX_DRAWINGS:
        return []
    bars = []
    for drawing in drawings:
        for item in drawing['items']:
            if item[0] == 'l':
                (left, top), (right, bottom) = item[1], item[2]
            elif item[0] == 're':
                left, top, right, bottom = item[1]
            else:
                continue
            left, right, top, bottom = min(left, right), max(left, right), min(top, bottom), max(top, bottom)
            if bottom - top <= BAR_HEIGHT and BAR_WIDTHS[0] <= right - left <= BAR_WIDTHS[1]:
                bars.append((left, (top + bottom) / 2, right))
    return bars


def fraction(bar, spans_here):
    left, level, right = bar
    beside = [span for span in spans_here if span['bbox'][0] < right and span['bbox'][2] > left]
    above = [span for span in beside if middle(span['bbox']) < level and span['bbox'][3] > level - 0.8 * span['size']]
    below = [span for span in beside if middle(span['bbox']) > level and span['bbox'][1] < level + 0.8 * span['size']]
    parts = above + below
    if not above or not below or any(span['bbox'][0] < left - 4 or span['bbox'][2] > right + 4 for span in parts):
        return None
    return union([(left, level, right, level), *(span['bbox'] for span in parts)])


def tall_regions(page, spans_here):
    regions = [region for region in (fraction(bar, spans_here) for bar in bars_of(page)) if region]
    for span in spans_here:
        if TALL_SIGNS.search(span['text']) or TALL_FONT.search(span['font']):
            left, top, right, bottom = span['bbox']
            near = [other['bbox'] for other in spans_here if other['bbox'][0] < right + 4 and other['bbox'][2] > left - 4 and top - span['size'] < middle(other['bbox']) < bottom + span['size']]
            regions.append(union([span['bbox'], *near]))
    return regions


def grown(region, spans_here):
    while True:
        level = middle(region)
        beside = [span['bbox'] for span in spans_here if span['text'].strip() and abs(middle(span['bbox']) - level) < 0.8 * span['size'] and span['bbox'][0] < region[2] + NEAR and span['bbox'][2] > region[0] - NEAR]
        larger = union([region, *beside])
        if larger == region:
            return region
        region = larger


def merged(regions):
    kept = []
    for region in regions:
        overlapping = [other for other in kept if region[0] < other[2] and region[2] > other[0] and region[1] < other[3] and region[3] > other[1]]
        kept = [other for other in kept if other not in overlapping] + [union([region, *overlapping])]
    return kept


def pictured(page, spans_here):
    import pymupdf
    made = []
    regions = merged([grown(region, spans_here) for region in tall_regions(page, spans_here)])
    for region in sorted(regions, key=lambda box: (box[1], box[0])):
        inside = [span for span in spans_here if span['text'].strip() and region[0] - 1 <= (span['bbox'][0] + span['bbox'][2]) / 2 <= region[2] + 1 and region[1] - 1 <= middle(span['bbox']) <= region[3] + 1]
        text = ' '.join(' '.join(span['text'] for span in inside).split())
        if not RELATION.search(text):
            continue
        clip = pymupdf.Rect(region) + (-MARGIN, -MARGIN, MARGIN, MARGIN)
        data = page.get_pixmap(clip=clip, dpi=PICTURE_DPI, alpha=False).tobytes('png')
        size = max(span['size'] for span in inside)
        made.append({'text': text, 'squeezed': {squeezed(row) for row in (''.join(span['text'] for span in inside), *(span['text'] for span in inside))}, 'picture': {
            'data': f'data:image/png;base64,{base64.b64encode(data).decode()}', 'width': round(clip.width / size, 2), 'height': round(clip.height / size, 2)}})
    return made


def scripted(pieces):
    text = plain(pieces)
    made = {}
    for start, end in spans(text):
        part = cut(pieces, start, end)
        if leveled(part):
            made.setdefault(squeezed(text[start:end]), part)
    return made


def read_pdf(path, pages):
    import pymupdf
    found = {}
    with pymupdf.open(path) as doc:
        for number in pages:
            page = doc[number - 1]
            blocks = page.get_text('dict', flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES)['blocks']
            spans_here = [span for block in blocks for line in block.get('lines', ()) for span in line['spans']]
            special = {}
            for block in blocks:
                special.update(scripted(block_pieces(block)))
            found[number] = {'scripts': special, 'pictures': pictured(page, spans_here), 'equations': []}
    return found


def word_run(run):
    level = next((value for child in run.iter(f'{WORD_TEXT}vertAlign') for value in child.attrib.values()), '')
    text = ''.join(child.text or '' if named(child) == 't' else '\n' if named(child) in ('br', 'cr') else '\t' if named(child) == 'tab' else '' for child in run)
    return [text, {'superscript': 'sup', 'subscript': 'sub'}.get(level, '')]


def word_paragraph(paragraph):
    made, said, equation = [], [], False
    for child in paragraph.iterchildren():
        name = named(child)
        if name in ('oMath', 'oMathPara'):
            made += of_word_math(child)
            equation = True
        elif name == 'r':
            made.append(word_run(child))
            said.append(made[-1])
        elif name in ('hyperlink', 'ins', 'smartTag'):
            for run in child.iter(f'{WORD_TEXT}r'):
                made.append(word_run(run))
                said.append(made[-1])
    return tidy(made), plain(said), equation


def read_word(path):
    from docx import Document
    special, equations, before, whole = {}, [], '', ''
    for paragraph in Document(path).element.body.iter(f'{WORD_TEXT}p'):
        pieces, said, equation = word_paragraph(paragraph)
        if equation:
            equations.append({'pieces': tidy([[text.replace('\n', ' '), level] for text, level in pieces]), 'said': ' '.join(said.split()), 'before': before, 'after': whole})
        else:
            special.update(scripted(pieces))
        before = ' '.join(said.split()) or before
        whole = ' '.join(plain(pieces).split()) or whole
    return {None: {'scripts': special, 'pictures': [], 'equations': equations}}


def slide_level(run):
    offset = next((int(value) for child in run if named(child) == 'rPr' for key, value in child.attrib.items() if key == 'baseline'), 0)
    return 'sup' if offset > 0 else 'sub' if offset < 0 else ''


def read_slides(path):
    from pptx import Presentation
    found = {}
    for number, slide in enumerate(Presentation(path).slides, 1):
        special = {}
        for paragraph in slide._element.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}p'):
            special.update(scripted(tidy([[''.join(child.text or '' for child in run if named(child) == 't'), slide_level(run)] for run in paragraph if named(run) in ('r', 'fld')])))
        found[number] = {'scripts': special, 'pictures': [], 'equations': []}
    return found


def read_originals(path, material):
    try:
        if material['kind'] == 'pdf' and path.lower().endswith('.pdf'):
            missing = set(material.get('missing') or ())
            return read_pdf(path, sorted({segment['page'] for segment in material['segments'] if segment['page']} - missing))
        if path.lower().endswith('.docx'):
            return read_word(path)
        if path.lower().endswith('.pptx'):
            return read_slides(path)
    except Exception:
        logger.warning('Formulas of a file are read only from its text', exc_info=True)
    return {}
