import os
import re

from ..utils.exceptions import CodedError
from . import markdown_doc, scan_photo
from .doc_chat import MARK_RE
from .llm import LLMService

PROMPT = (
    'This is a photo or scan of handwritten notes. Rewrite them as clean Markdown in the language in which they are written.\n'
    'Rules:\n'
    '- Copy what is written, in reading order. Do not translate, shorten, explain or add anything.\n'
    '- Expand nothing, but fix a letter when the word is certain from the context, also Polish letters such as ą, ę, ł, ż.\n'
    '- Write every formula, symbol, unit with an index and equation in LaTeX between \\( and \\), or \\[ and \\] when it stands on its own line.\n'
    '- Use # for the title, ## for headings, "- " for lists, | tables |, **bold** for underlined or framed words.\n'
    '- Describe a drawing or diagram in one line in the form *[drawing: what it shows]*, with its labels.\n'
    '- Write [?] in place of a word that you cannot read. Never guess a number.\n'
    'Output only the Markdown, without code fences.'
)
FENCE_RE = re.compile(r'^\s*```[a-z]*\n(.*?)\n?```\s*$', re.S)
MATH_FIX = ((re.compile(r'\$\$(.+?)\$\$', re.S), r'\\[\1\\]'), (re.compile(r'(?<![\\$])\$(?=[^\s$])([^$\n]+?)(?<=[^\s$])\$(?!\d)'), r'\\(\1\\)'))
UNSURE = '[?]'


def cleaned(text):
    text = MARK_RE.sub('', text or '').strip()
    fenced = FENCE_RE.match(text)
    text = fenced[1] if fenced else text
    for pattern, value in MATH_FIX:
        text = pattern.sub(value, text)
    return text.strip()


def pictures(item, context):
    if item.extension != 'pdf':
        path = context.target('page.jpg')
        picture, _ = scan_photo.scan(item.path)
        scan_photo.save(picture, path)
        yield 1, 1, path
        return
    import pymupdf
    with pymupdf.open(item.path) as doc:
        if doc.needs_pass:
            raise CodedError('err_pdf_password', 'PDF is password protected')
        for page in doc:
            path = context.target('page.jpg')
            page.get_pixmap(dpi=170, alpha=False).save(path, jpg_quality=90)
            yield page.number + 1, doc.page_count, path


def read_pages(items, context):
    service = LLMService(stopped=context.stopped)
    status = service.model_status(service.ocr_model(), max_age=2)
    if status != 'ok':
        raise CodedError({'llm_offline': 'err_anki_llm_offline'}.get(status, 'err_anki_model_missing'), 'The model is not available', model=service.ocr_model())
    pages = []
    for number, item in enumerate(items):
        for page, count, path in pictures(item, context):
            context.check()
            pages.append(cleaned(service.generate_from_image(path, PROMPT)))
            os.remove(path)
            context.report((number + page / count) / len(items))
    if not any(pages):
        raise CodedError('err_ocr_no_text', 'No text was recognized')
    return pages


def write(pages, target, title):
    text = '\n\n---\n\n'.join(page for page in pages if page) + '\n'
    if target.endswith('.docx'):
        markdown_doc.write_docx(text, target)
        return text
    if target.endswith('.md'):
        with open(target, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return text
    draft = f'{target}.md'
    with open(draft, 'w', encoding='utf-8') as handle:
        handle.write(text)
    from .document import DocumentConverter
    DocumentConverter().convert(draft, target, 'pdf', {'title': title})
    os.remove(draft)
    return text
