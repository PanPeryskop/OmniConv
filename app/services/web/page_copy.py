import contextlib
import html
import re
import warnings
from typing import NamedTuple

from ...utils.exceptions import ConversionError
from ..markdown_doc import image_data
from ..repair.text_encoding import decode
from ..translation.html_file import declared

MARKS = (b'\xef\xbb\xbf', b'\xff\xfe', b'\xfe\xff')
MAX_PAGE = 60 * 1024 * 1024
ACTIVE = ('script', 'iframe', 'frame', 'frameset', 'object', 'applet', 'base', 'link', 'audio', 'video', 'portal', 'template', 'noscript')
EMPTY = ('embed', 'source', 'track')
WITHOUT_LOOK = ('style', 'svg', 'math', 'button', 'input', 'select', 'textarea')
ADDRESSES = ('src', 'srcset', 'data', 'poster', 'background', 'action', 'formaction', 'ping', 'xlink:href', 'href', 'longdesc', 'cite', 'manifest')
SAFE_LINK = re.compile(r'(?:https?://|mailto:|#)', re.I)
INSIDE = re.compile(r'\s*(?:data:(?:image|font)/|#)', re.I)
STYLE_LINK = re.compile(r'url\(\s*(?:"(?!data:|#)[^"]*"|\'(?!data:|#)[^\']*\'|(?!["\']|data:|#)[^)]*)\s*\)', re.I)
STYLE_IMPORT = re.compile(r'@import\b[^;]*;?', re.I)
STYLE_ESCAPE = re.compile(r'\\([0-9a-f]{1,6})\s?', re.I)
HIDDEN = re.compile(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)', re.I)
POLICY = "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'"
HEAD = (
    f'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{POLICY}">'
    '<style>@page { size: A4; margin: 14mm; } img, svg { max-width: 100%; } pre { white-space: pre-wrap; } * { print-color-adjust: exact; -webkit-print-color-adjust: exact; }</style>'
)
ANCHORS = ('', '¶', '#', '§')
KEPT = ('href', 'colspan', 'rowspan', 'start', 'src', 'alt')


class Page(NamedTuple):
    title: str
    whole: str
    body: str
    outside: int


def read_page(path):
    with open(path, 'rb') as handle:
        data = handle.read(MAX_PAGE + 1)
    if len(data) > MAX_PAGE:
        raise ConversionError('The page is too large', code='err_document_too_large')
    name = None if data.startswith(MARKS) else declared(data)
    with contextlib.suppress(LookupError, UnicodeDecodeError):
        if name and name.lower().replace('-', '') != 'utf8':
            return data.decode(name)
    return decode(data)[0]


def quiet_style(text):
    text = STYLE_ESCAPE.sub(lambda found: chr(int(found[1], 16)) if 31 < int(found[1], 16) < 127 else found[0], text)
    return STYLE_LINK.sub('none', STYLE_IMPORT.sub('', text)).replace('</', '<\\/')


def parsed(text):
    from bs4 import BeautifulSoup, Comment, Doctype, ProcessingInstruction, XMLParsedAsHTMLWarning
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(text, 'lxml')
    for note in soup.find_all(string=lambda string: isinstance(string, (Comment, Doctype, ProcessingInstruction))):
        note.extract()
    return soup


def outside_files(soup):
    pictures = sum(1 for image in soup('img') if image.get('src') and not INSIDE.match(image['src']) or image.get('srcset') and not image.get('src'))
    return pictures + sum(1 for link in soup('link') if 'stylesheet' in (link.get('rel') or []) and link.get('href'))


def quieted(soup):
    from bs4 import Stylesheet
    for tag in soup(ACTIVE):
        tag.decompose()
    for tag in soup(EMPTY):
        tag.unwrap()
    for tag in soup('meta'):
        tag.decompose()
    for style in soup('style'):
        style.string = Stylesheet(quiet_style(style.string or ''))
    for tag in soup.find_all(True):
        for name, value in list(tag.attrs.items()):
            key, text = name.lower(), ' '.join(value) if isinstance(value, list) else str(value)
            if key.startswith('on') or key in ('srcdoc', 'nonce', 'integrity', 'loading'):
                del tag.attrs[name]
            elif key == 'style':
                tag.attrs[name] = quiet_style(text)
            elif key in ADDRESSES and not (SAFE_LINK if tag.name in ('a', 'area') else INSIDE).match(text):
                del tag.attrs[name]
        if tag.name == 'details':
            tag.attrs['open'] = ''
        if tag.name == 'img' and not tag.get('src'):
            tag.replace_with(tag.get('alt') or '')
    return soup


def plain_body(soup):
    for tag in soup(WITHOUT_LOOK):
        if not tag.decomposed:
            tag.decompose()
    for tag in soup.find_all(True):
        if tag.decomposed:
            continue
        if tag.name == 'summary':
            tag.name = 'p'
        if 'hidden' in tag.attrs or HIDDEN.search(str(tag.get('style', ''))):
            tag.decompose()
            continue
        if tag.name == 'img' and not image_data(tag.get('src')):
            tag.decompose()
            continue
        if tag.name == 'a' and str(tag.get('href', '')).startswith('#'):
            if tag.get_text().strip() in ANCHORS:
                tag.decompose()
                continue
            del tag.attrs['href']
        tag.attrs = {key: value for key, value in tag.attrs.items() if key in KEPT}
    body = soup.body or soup
    return body.decode_contents().strip()


def load(path):
    return load_text(read_page(path))


def load_text(text):
    soup = parsed(text)
    scripted, outside = bool(soup('script')), outside_files(soup)
    title = ' '.join(soup.title.get_text().split()) if soup.title else ''
    soup = quieted(soup)
    if soup.title:
        soup.title.decompose()
    whole = with_policy(soup, title)
    body = plain_body(soup)
    if not re.sub(r'<[^>]+>', '', body).strip() and '<img' not in whole and '<svg' not in whole:
        raise ConversionError('The page has no text', code='err_page_scripts' if scripted else 'err_document_empty')
    return Page(title, whole, body, outside)


def with_policy(soup, title):
    root, head, body = soup.html, soup.head, soup.body
    if not body:
        return f'<!DOCTYPE html><html><head>{HEAD}</head><body>{soup.decode()}</body></html>'
    attributes = ' '.join(f'{name}="{html.escape(" ".join(value) if isinstance(value, list) else str(value))}"' for name, value in (root.attrs if root else {}).items())
    return f'<!DOCTYPE html><html {attributes}><head>{HEAD}<title>{html.escape(title)}</title>{head.decode_contents() if head else ""}</head>{body.decode()}</html>'
