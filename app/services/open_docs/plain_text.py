import html
import re

from ...utils.exceptions import ConversionError
from ..repair.text_encoding import decode, looks_wide

MAX_TEXT = 50 * 1024 * 1024
SAMPLE = 64 * 1024
ALIGNED = re.compile(r'\S(?: {3,}|\t+)\S|[─-╿]|^(?:[-=+|]{5,}|\+-)')
FEW, SHARE = 3, 0.15
CONTROL = re.compile(r'[\x00-\x08\x0b\x0e-\x1f\x7f]')
MARKED = re.compile(r'([\\`*_\[\]<>|~])')
LINE_START = re.compile(r'^(\s*)(#{1,6}(?=\s)|[-+](?=\s|-)|=(?==)|\d+(?=[.)]\s))')


def read_text(path):
    with open(path, 'rb') as handle:
        data = handle.read(MAX_TEXT + 1)
    if len(data) > MAX_TEXT:
        raise ConversionError('The text is too large', code='err_document_too_large')
    wide = looks_wide(data)
    if wide:
        text, sure = data.decode(wide, 'replace'), True
    else:
        text, _encoding, sure = decode(data)
    if text[:SAMPLE].count('\0') + text[:SAMPLE].count('\ufffd') > len(text[:SAMPLE]) // 50:
        raise ConversionError('This is not a text file', code='err_text_binary')
    text = CONTROL.sub('', text.replace('\r\n', '\n').replace('\r', '\n').replace('\f', '\n'))
    if not text.strip():
        raise ConversionError('The document has no text', code='err_document_empty')
    return text.strip('\n') + '\n', sure


def is_aligned(text):
    lines = [line for line in text.split('\n') if line.strip()]
    found = sum(bool(ALIGNED.search(line)) for line in lines)
    return found >= FEW and found >= len(lines) * SHARE


def paragraphs(text):
    return [part.split('\n') for part in re.split(r'\n[ \t]*\n+', text.strip('\n')) if part.strip()]


def shown_line(line):
    line = line.expandtabs(4)
    indent = len(line) - len(line.lstrip(' '))
    return '\u00a0' * indent + html.escape(line[indent:], quote=False)


def as_html(text):
    if is_aligned(text):
        return ''.join(f'<pre style="background-color: white">{html.escape(part.expandtabs(8), quote=False)}</pre>' for part in blocks(text))
    return '\n'.join(f'<p>{"<br>".join(map(shown_line, lines))}</p>' for lines in paragraphs(text))


def blocks(text, size=400):
    lines = text.rstrip('\n').split('\n')
    return ['\n'.join(lines[start:start + size]) for start in range(0, len(lines), size)]


def escaped_start(found):
    return f'{found[1]}{found[2]}\\' if found[2].isdigit() else f'{found[1]}\\{found[2]}'


def as_markdown(text):
    if is_aligned(text):
        fence = '`' * max(3, *(len(run) + 1 for run in re.findall('`+', text) or ['']))
        return f'{fence}\n{text.rstrip()}\n{fence}\n'
    return '\n\n'.join('  \n'.join(LINE_START.sub(escaped_start, MARKED.sub(r'\\\1', line.strip())) for line in lines) for lines in paragraphs(text)) + '\n'


def write_docx(text, target):
    from docx import Document
    from docx.shared import Pt
    document, aligned = Document(), is_aligned(text)
    style = document.styles['Normal']
    style.font.name, style.font.size = ('Consolas', Pt(9)) if aligned else ('Calibri', Pt(11))
    style.paragraph_format.space_after = Pt(0 if aligned else 8)
    for lines in [[line] for line in text.rstrip('\n').split('\n')] if aligned else paragraphs(text):
        document.add_paragraph('\n'.join(lines))
    document.save(target)
    return target
