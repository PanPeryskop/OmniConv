import base64
import binascii
import html
import re

from .rtf_tokens import tokens

CHARSETS = {
    128: 'cp932', 129: 'cp949', 134: 'gbk', 136: 'cp950', 161: 'cp1253', 162: 'cp1254', 163: 'cp1258', 177: 'cp1255', 178: 'cp1256', 186: 'cp1257',
    204: 'cp1251', 222: 'cp874', 238: 'cp1250',
}
SYMBOL = 2
SKIPPED = {
    b'colortbl', b'header', b'headerl', b'headerr', b'headerf', b'footer', b'footerl', b'footerr', b'footerf', b'nonshppict', b'listtable', b'listoverridetable',
    b'revtbl', b'rsidtbl', b'generator', b'info', b'xmlnstbl', b'themedata', b'latentstyles', b'pntxta', b'pntxtb', b'atnid', b'atnauthor', b'annotation', b'xe', b'tc',
    b'ftnsep', b'ftnsepc', b'aftnsep', b'aftnsepc', b'sp', b'bkmkstart', b'bkmkend',
}
KNOWN_STARS = {b'shppict', b'fldinst', b'listtext', b'pntext', b'shpinst', b'shptxt', b'htmltag'}
SPECIAL = {
    b'emdash': '—', b'endash': '–', b'bullet': '•', b'lquote': '‘', b'rquote': '’', b'ldblquote': '“', b'rdblquote': '”', b'emspace': '\u2003', b'enspace': '\u2002', b'tab': '\t', b'line': '\n',
}
MARKS = ((b'b', 'strong'), (b'i', 'em'), (b'ul', 'u'), (b'strike', 's'), (b'super', 'sup'), (b'sub', 'sub'))
FLAGS = {b'b', b'i', b'ul', b'strike', b'super', b'sub', b'v'}
BULLETS = '•·●○■▪-–\uf0b7§o'
BOLD = re.compile(r'</?strong>')
LINK = re.compile(r'^\s*HYPERLINK\s+(?:\\\w\s+)*"?((?:https?://|mailto:)[^"\s]+)', re.I)


class RtfReader:
    def __init__(self, data):
        self.data = data
        self.parts, self.runs, self.rows, self.cells, self.cell = [], [], [], [], []
        self.fonts, self.styles = {}, {}
        self.page, self.pending, self.bytes = 'cp1252', b'', 'cp1252'
        self.level, self.table, self.bullet, self.skip_letters, self.items = None, False, '', 0, False
        self.state = {'uc': 1, 'dest': '', 'font': None}
        self.link = ''

    def flush_bytes(self):
        if self.pending:
            data, self.pending = self.pending, b''
            self.add(data.decode(self.bytes, 'replace'))

    def encoding(self):
        charset = self.fonts.get(self.state['font'])
        return CHARSETS.get(charset, self.page)

    def add(self, text):
        dest = self.state['dest']
        if dest == 'skip' or self.state.get(b'v'):
            return
        if dest in ('inst', 'name', 'hex', 'list'):
            self.state['held'].append(text)
            return
        if self.fonts.get(self.state['font']) == SYMBOL:
            text = re.sub(r'[·\uf0b7§]', '•', text)
        marks = tuple(tag for flag, tag in MARKS if self.state.get(flag))
        key = (marks, self.link)
        if self.runs and self.runs[-1][0] == key:
            self.runs[-1][1].append(text)
        else:
            self.runs.append((key, [text]))

    def raw_bytes(self, data):
        if self.skip_letters:
            taken = min(self.skip_letters, len(data))
            self.skip_letters -= taken
            data = data[taken:]
        if not data:
            return
        encoding = self.encoding()
        if self.pending and encoding != self.bytes:
            self.flush_bytes()
        self.bytes = encoding
        self.pending += data

    def content(self):
        made = []
        for (marks, link), texts in self.runs:
            text = ''.join(texts).encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')
            if text.startswith('<img ') and marks == ('img',):
                made.append(text)
                continue
            text = html.escape(''.join(letter for letter in text if letter >= ' ' or letter in '\t\n'), quote=False).replace('\n', '<br>').replace('\t', ' ')
            if text.strip():
                lead, tail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
                text = lead + ''.join(f'<{tag}>' for tag in marks) + text.strip() + ''.join(f'</{tag}>' for tag in reversed(marks)) + tail
            made.append(f'<a href="{html.escape(link)}">{text}</a>' if link and text.strip() else text)
        self.runs = []
        return ''.join(made).strip()

    def end_items(self):
        if self.items:
            self.parts.append('</ul>')
            self.items = False

    def end_table(self):
        if self.rows:
            self.end_items()
            self.parts.append('<table>' + ''.join('<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in self.rows) + '</table>')
            self.rows = []

    def end_paragraph(self):
        self.flush_bytes()
        text, mark, self.bullet = self.content(), self.bullet.strip(), ''
        if self.table:
            self.cell += [f'{mark} {text}'.strip()] if text else []
            return
        if not text:
            return
        self.end_table()
        if mark and mark in BULLETS:
            if not self.items:
                self.parts.append('<ul>')
                self.items = True
            self.parts.append(f'<li>{text}</li>')
            return
        self.end_items()
        text = f'{mark} {text}'.strip()
        self.parts.append(f'<h{self.level + 1}>{BOLD.sub("", text)}</h{self.level + 1}>' if self.level is not None else f'<p>{text}</p>')

    def end_cell(self):
        table, self.table = self.table, True
        self.end_paragraph()
        self.table = table
        self.cells.append('<br>'.join(self.cell))
        self.cell = []

    def end_row(self):
        if self.cells:
            self.rows.append(self.cells)
        self.cells = []

    def picture(self, ended):
        kind, held = ended.get('picture'), ended['held']
        try:
            data = binascii.unhexlify(re.sub(r'[^0-9a-fA-F]', '', ''.join(held)))
        except (binascii.Error, ValueError):
            return
        if kind and data and not ended.get(b'v'):
            self.runs.append(((('img',), ''), [f'<img src="data:image/{kind};base64,{base64.b64encode(data).decode()}" alt="">']))

    def close(self, ended, above):
        dest = ended['dest']
        if dest != above['dest'] and dest in ('inst', 'hex', 'list', 'name'):
            held = ''.join(ended['held'])
            if dest == 'hex':
                self.picture(ended)
            elif dest == 'inst':
                found = LINK.match(held)
                self.link = found[1] if found else ''
            elif dest == 'list':
                self.bullet = held.strip()
        if ended.get('field') and not above.get('field'):
            self.link = ''
        if ended.get('style') is not None and ended.get('level') is not None:
            self.styles[ended['style']] = ended['level']

    def word(self, name, value, star):
        state, on = self.state, value != 0
        if star and name not in KNOWN_STARS or name in SKIPPED:
            state['dest'] = 'skip'
        elif name == b'fonttbl':
            state.update(dest='skip', table='fonts')
        elif name == b'stylesheet':
            state.update(dest='skip', table='styles')
        elif state.get('table') == 'fonts':
            if name == b'f':
                state['font_number'] = value
            elif name == b'fcharset':
                self.fonts[state.get('font_number')] = value
        elif state.get('table') == 'styles':
            if name == b's':
                state['style'] = value
            elif name == b'outlinelevel' and value is not None and value < 6:
                state['level'] = value
        elif state['dest'] == 'skip':
            return
        elif name == b'ansicpg' and value:
            self.page = f'cp{value}' if known(f'cp{value}') else self.page
        elif name == b'field':
            state['field'] = True
        elif name == b'fldinst':
            state.update(dest='inst', held=[])
        elif name in (b'listtext', b'pntext'):
            state.update(dest='list', held=[])
        elif name == b'pict':
            state.update(dest='hex', held=[], picture=None)
        elif name in (b'pngblip', b'jpegblip'):
            state['picture'] = 'png' if name == b'pngblip' else 'jpeg'
        elif name in FLAGS:
            state[name] = on
        elif name in (b'ulnone', b'nosupersub'):
            for flag in ([b'ul'] if name == b'ulnone' else [b'super', b'sub']):
                state[flag] = False
        elif name == b'plain':
            for flag in FLAGS:
                state[flag] = False
        elif name == b'f':
            state['font'] = value
        elif name == b'uc':
            state['uc'] = value or 0
        elif name == b'pard':
            self.level, self.table = None, False
        elif name == b'intbl':
            self.table = True
        elif name == b's':
            self.level = self.styles.get(value)
        elif name == b'outlinelevel' and value is not None:
            self.level = value if value < 6 else None
        elif name in (b'par', b'sect', b'page', b'nestcell'):
            self.end_paragraph()
        elif name == b'cell':
            self.end_cell()
        elif name == b'row':
            self.end_row()
        elif name in SPECIAL:
            self.add(SPECIAL[name])

    def read(self):
        stack, star = [], False
        for raw, word, value, byte, sign, brace, text in tokens(self.data):
            if brace:
                self.flush_bytes()
                self.skip_letters = 0
                if brace == b'{':
                    stack.append(self.state)
                    self.state = dict(self.state)
                elif stack:
                    ended, self.state = self.state, stack.pop()
                    self.close(ended, self.state)
                star = False
            elif word == b'u' and value is not None:
                self.flush_bytes()
                self.add(chr(value % 65536))
                self.skip_letters = self.state['uc']
            elif word:
                self.flush_bytes()
                self.word(word, value, star)
                star = False
            elif byte:
                self.raw_bytes(bytes([int(byte, 16)]))
            elif sign == b'*':
                star = True
            elif sign in (b'~', b'_', b'\\', b'{', b'}', b'\n', b'\r'):
                if sign in b'\r\n':
                    self.end_paragraph()
                else:
                    self.raw_bytes({b'~': b' ', b'_': b'-'}.get(sign, sign))
            elif text:
                self.raw_bytes(text)
        self.end_paragraph()
        self.end_row()
        self.end_table()
        self.end_items()
        return '\n'.join(self.parts)


def known(encoding):
    try:
        return bool(''.encode(encoding) == b'')
    except LookupError:
        return False


def rtf_html(data):
    return RtfReader(data).read()
