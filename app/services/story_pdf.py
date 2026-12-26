import html
import io
import os
import re
import tempfile

from .markdown_doc import CSS

MARGIN = 54
SIZES = (11, 9.5, 8, 7)
BREAK_AFTER = 16
TABLE_RE = re.compile(r'<table>.*?</table>', re.S)
ROW_RE = re.compile(r'<tr>(.*?)</tr>', re.S)
CELL_RE = re.compile(r'<(th|td)([^>]*)>(.*?)</\1>', re.S)
TAG_RE = re.compile(r'(<[^>]+>)')
STORY_CSS = CSS + 'body { overflow-wrap: break-word; } pre { white-space: pre-wrap; } th, td { overflow-wrap: normal; }' + ''.join(
    f'.size{index} th, .size{index} td {{ font-size: {size}pt; padding: 2px 4px; }}' for index, size in enumerate(SIZES) if index
)


def page_box():
    import pymupdf
    page = pymupdf.paper_rect('a4')
    return page, page + (MARGIN, MARGIN, -MARGIN, -MARGIN)


def draw(body, target, is_cancelled=lambda: False):
    import pymupdf
    story = pymupdf.Story(html=body, user_css=STORY_CSS)
    writer = pymupdf.DocumentWriter(target)
    page, box = page_box()
    more = True
    while more and not is_cancelled():
        device = writer.begin_page(page)
        more, _ = story.place(box)
        story.draw(device)
        writer.end_page()
    writer.close()


def letters(text):
    return sum(map(str.isalnum, text))


def fits(body, is_cancelled):
    import pymupdf
    buffer = io.BytesIO()
    draw(body, buffer, is_cancelled)
    if is_cancelled():
        return False
    _, box = page_box()
    area, seen = box + (-1, -1, -3, 1), 0
    with pymupdf.open('pdf', buffer.getvalue()) as doc:
        for page in doc:
            seen += sum(letters(word[4]) for word in page.get_text('words', flags=0) if pymupdf.Rect(word[:4]) in area)
    return seen >= letters(html.unescape(TAG_RE.sub('', body)))


def breakable(cell):
    def split(match):
        word = match[0]
        return '\u200b'.join(word[start:start + BREAK_AFTER] for start in range(0, len(word), BREAK_AFTER))
    parts = TAG_RE.split(cell)
    return ''.join(
        part if index % 2 else html.escape(re.sub(rf'\S{{{BREAK_AFTER * 2},}}', split, html.unescape(part)), quote=False)
        for index, part in enumerate(parts)
    )


def table_html(rows, size, change):
    lines = ''.join('<tr>' + ''.join(f'<{tag}{attributes}>{change(text)}</{tag}>' for tag, attributes, text in row) + '</tr>' for row in rows)
    return f'<table class="size{size}">{lines}</table>'


def records(rows):
    header, *lines = rows
    names = [text for _, _, text in header]
    blocks = [
        ''.join(f'<p><b>{names[index]}:</b> {text}</p>' if index < len(names) and names[index] else f'<p>{text}</p>' for index, (_, _, text) in enumerate(line))
        for line in lines
    ]
    return '<hr>'.join(blocks) if blocks else ''.join(f'<p><b>{name}</b></p>' for name in names)


def widest(rows):
    def longest_word(text):
        return max(map(len, html.unescape(TAG_RE.sub(' ', text)).split()), default=0)
    best = {0: (0, 0)}
    for number, row in enumerate(rows):
        for column, (_, _, text) in enumerate(row):
            best[column] = max(best.get(column, (-1, 0)), (longest_word(text), -number))
    return [rows[number] for number in sorted({0, *(-number for _, number in best.values())})] if rows else rows


def fitted(rows, is_cancelled):
    few = widest(rows)
    for change in (str, breakable):
        for size in range(len(SIZES)):
            if is_cancelled():
                return ''
            if len(few) < len(rows) and not fits(table_html(few, size, change), is_cancelled):
                continue
            table = table_html(rows, size, change)
            if fits(table, is_cancelled):
                return table
    columns = max(map(len, rows), default=0)
    if columns <= 3:
        return records(rows)
    middle = (columns + 1) // 2
    return ''.join(f'{part}<p></p>' for part in (
        fitted([row[:middle] for row in rows], is_cancelled),
        fitted([row[:1] + row[middle:] for row in rows], is_cancelled),
    ))


def write_pdf(body, output_path, is_cancelled=lambda: False):
    def replace(match):
        rows = [CELL_RE.findall(row) for row in ROW_RE.findall(match[0])]
        return match[0] if is_cancelled() else fitted([row for row in rows if row], is_cancelled)
    body = TABLE_RE.sub(replace, body)
    if is_cancelled():
        return None
    fd, draft = tempfile.mkstemp(prefix='omniconv_md_', suffix='.pdf', dir=os.path.dirname(os.path.abspath(output_path)))
    os.close(fd)
    try:
        draw(body, draft, is_cancelled)
        if is_cancelled():
            return None
        os.replace(draft, output_path)
        return output_path
    finally:
        if os.path.exists(draft):
            os.remove(draft)
