import hashlib
import logging
import re

import pymupdf

from . import pdf_scan, pdf_text, shaping
from .font_match import FontLibrary, family_key, pdf_font_profile
from .pdf_page import GENERIC_FONTS, family_of, glyph_has_ink, page_fonts, rect_of, rgb, style_of, used_chars
from .pdf_privacy import HiddenText

logger = logging.getLogger(__name__)
SMALLEST = 0.5


class EditContext:
    def __init__(self, doc, library=None, wait=True, final=False):
        self.doc = doc
        self.wait = wait
        self.final = final
        self.library = library or FontLibrary.shared()
        self.original_xrefs = doc.xref_length()
        self.origins = {}
        self.chars = {}
        self.fonts = {}
        self.profiles = {}
        self.matches = {}
        self.overflow = {}
        self.shrunk = {}
        self.written = {}
        self.drawn = {}
        self.current = None
        self.programs = {}
        self.scan_fonts = {}
        self.hidden = HiddenText()

    def scan_font(self, page, pixels=None):
        if page.number not in self.scan_fonts:
            try:
                self.scan_fonts[page.number] = pdf_scan.match_scan_font(page, page.get_text('words'), self.library, pixels)
            except Exception:
                self.scan_fonts[page.number] = None
        return self.scan_fonts[page.number]

    def program(self, xref):
        if xref not in self.programs:
            self.programs[xref] = (None, None)
            try:
                _name, ext, _type, buffer = self.doc.extract_font(xref)
                if buffer and ext != 'n/a':
                    self.programs[xref] = (pymupdf.Font(fontbuffer=buffer), hashlib.blake2b(buffer, digest_size=16).digest())
            except Exception:
                logger.debug('Embedded font could not be read', exc_info=True)
        return self.programs[xref]

    def profile(self, xref):
        if xref not in self.profiles:
            try:
                self.profiles[xref] = pdf_font_profile(self.doc, xref)
            except Exception:
                self.profiles[xref] = None
        return self.profiles[xref]

    def fonts_ready(self):
        return self.wait or self.library.ready.is_set()

    def cover(self, char, kind):
        return self.library.cover(char, kind) if self.fonts_ready() else None

    def match(self, xref, bold, italic, need=''):
        profile = self.profile(xref)
        if not profile or not self.fonts_ready():
            return None, None
        polish = any(ord(c) > 0xFF for c in need)
        key = (xref, bold, italic, polish)
        if key not in self.matches:
            styled = dict(profile, bold=bold, italic=italic, weight=700 if bold else 400)
            self.matches[key] = self.library.match(styled, need)
        return self.matches[key]

    def web_names(self, xref):
        profile = self.profile(xref)
        if not profile:
            return []
        names = [profile.get('family'), profile.get('name_family')]
        if self.library.ready.is_set():
            entry, _quality = self.match(xref, profile['bold'], profile['italic'])
            if entry:
                names.append(entry['family'])
        return [n for n in dict.fromkeys(names) if n]

    def drawings(self, page):
        if page.number not in self.drawn:
            self.drawn[page.number] = page.get_cdrawings()
        return self.drawn[page.number]

    def picker(self, page):
        return FontPicker(self, page)

    def stable_font(self, xref):
        if not xref:
            return 0
        if xref < self.original_xrefs:
            return xref
        return self.origins.get(xref, 0)


class FontPicker:
    def __init__(self, ctx, page):
        self.ctx = ctx
        self.cache = {}
        self.digests = {}
        self.fonts = [f for f in ctx.fonts.get(page.number) or page_fonts(page) if f[1] < ctx.original_xrefs]
        self.names = {xref: name for name, xref, _subset in self.fonts}
        self.subset = {xref for _name, xref, subset in self.fonts if subset}
        chars = ctx.chars.get(page.number)
        self.chars = used_chars(page) if chars is None else chars

    def load(self, xref):
        font, digest = self.ctx.program(xref)
        if font:
            self.digests[xref] = digest
        return font

    def candidates(self, xref, bold, italic):
        family = family_of(self.names.get(xref, ''))
        same = [x for name, x, _subset in self.fonts if family and family_of(name) == family and style_of(name) == (bold, italic)]
        if style_of(self.names.get(xref, '')) == (bold, italic):
            same.insert(0, xref)
        return list(dict.fromkeys(same))

    def has(self, font, xref, char):
        if not font.has_glyph(ord(char)):
            return False
        return xref not in self.subset or char in self.chars.get(xref, ()) or glyph_has_ink(font, self.digests[xref], char)

    def originals(self, run):
        if not run.get('f'):
            return []
        chars = {c for c in str(run.get('t') or '') if not c.isspace()}
        found = []
        for xref in self.candidates(int(run['f']), bool(run.get('b')), bool(run.get('i'))):
            font = self.load(xref)
            if font:
                found.append((sum(1 for c in chars if self.has(font, xref, c)), len(found), font, xref))
        return [(font, xref) for _hits, _order, font, xref in sorted(found, key=lambda f: (-f[0], f[1]))]

    def substitute(self, run):
        entry, quality = self.ctx.match(int(run['f']), bool(run.get('b')), bool(run.get('i')), str(run.get('t') or ''))
        font = self.ctx.library.font(entry) if entry else None
        return (font, quality) if font else (None, None)

    def sources(self, run):
        if not run.get('f'):
            entry = self.ctx.library.styled(family_key(run.get('lib') or ''), bool(run.get('b')), bool(run.get('i'))) if run.get('lib') and self.ctx.fonts_ready() else None
            font = self.ctx.library.font(entry) if entry else None
            return [(font, 0, covers(font))] if font else []
        source = int(run['f'])
        font, quality = self.substitute(run)
        if quality == 'exact':
            return [(font, source, covers(font))]
        found = [(f, xref, lambda c, f=f, xref=xref: self.has(f, xref, c)) for f, xref in self.originals(run)]
        if font:
            found.append((font, source, covers(font)))
        return found

    def generic(self, kind, bold, italic):
        code = GENERIC_FONTS[kind if kind in GENERIC_FONTS else 'sans'][int(bold) + 2 * int(italic)]
        if code not in self.cache:
            self.cache[code] = pymupdf.Font(code)
        return self.cache[code]


def covers(font):
    return lambda char: bool(font.has_glyph(ord(char)))


def space_width(font, size, mono):
    if font.has_glyph(32):
        return font.text_length(' ', fontsize=size)
    if mono:
        return font.glyph_advance(ord('0')) * size
    return size * 0.25


def split_pieces(text, sources, fallback, cover):
    pieces = []
    for char in text:
        font, source = next(((f, xref) for f, xref, has in sources if has(char)), (fallback, 0))
        if font is fallback and not char.isspace() and not fallback.has_glyph(ord(char)):
            font = cover(char) or fallback
        if pieces and pieces[-1][1] is font:
            pieces[-1][0] += char
        else:
            pieces.append([char, font, source])
    return pieces


def shaped(piece):
    text, font, source = piece
    return [text, font, source, shaping.SHAPER.shape(font, text)]


def piece_width(piece, size, spacing):
    text, font, _source, glyphs = piece
    if glyphs is not None:
        return shaping.advance(glyphs, size, spacing)
    return font.text_length(text, fontsize=size) + spacing * len(text)


def layout_runs(op, picker):
    family = op.get('family') or 'original'
    tokens = []
    for run in op.get('runs') or []:
        if not run.get('t'):
            continue
        bold, italic = bool(run.get('b')), bool(run.get('i'))
        kind = family if family in GENERIC_FONTS else run.get('k')
        fallback = picker.generic(kind, bold, italic)
        sources = picker.sources(run) if family == 'original' else []
        size = max(1.0, min(400.0, float(run.get('s') or 12)))
        spacing = max(-size * 0.5, min(size * 2, float(run.get('cs') or 0)))
        rise = max(-size, min(size, float(run.get('rise') or 0)))
        for part in re.split(r'(\n| +)', str(run['t'])):
            if not part:
                continue
            if part == '\n':
                tokens.append(None)
                continue
            base = {'run': run, 'size': size, 'cs': spacing, 'rise': rise}
            if part.isspace():
                font, source = (sources[0][0], sources[0][1]) if sources else (fallback, 0)
                width = (space_width(font, size, kind == 'mono') + spacing) * len(part)
                pieces = [[part, font, source, None]] if font.has_glyph(32) else []
                tokens.append(dict(base, pieces=pieces, space=True, width=width))
                continue
            pieces = [shaped(piece) for piece in split_pieces(part, sources, fallback, lambda c: picker.ctx.cover(c, kind))]
            width = sum(piece_width(piece, size, spacing) for piece in pieces)
            tokens.append(dict(base, pieces=pieces, space=False, width=width))
    return tokens


def wrap_tokens(tokens, width):
    lines, line, used = [], [], 0.0
    for token in tokens + [None]:
        if token is None:
            lines.append((line, True))
            line, used = [], 0.0
            continue
        if token['space'] and not line:
            continue
        if not token['space'] and line and used + token['width'] > width + 0.5:
            while line and line[-1]['space']:
                line.pop()
            lines.append((line, False))
            line, used = [], 0.0
        line.append(token)
        used += token['width']
    if len(lines) > 1 and not lines[-1][0]:
        lines.pop()
    return lines


def text_rect(page, op, needed=0):
    rect = rect_of(op['rect'])
    if not op.get('grow'):
        return rect
    width = page.rect.width
    low, high = op.get('room') or (0, width)
    align = op.get('align') or 'left'
    if align == 'right':
        rect.x0 = min(rect.x0, max(low, width - rect.x1))
        if low > width - rect.x1 and needed > rect.width:
            rect.x1 = max(rect.x1, min(high, rect.x0 + needed + 0.5))
    elif align == 'center':
        center = rect.x0 + rect.width / 2
        half = max(rect.width / 2, min(center - low, high - center))
        rect.x0, rect.x1 = center - half, center + half
    else:
        rect.x1 = max(rect.x1, min(high, width - min(rect.x0, 36)))
        if op.get('cell') and needed > rect.width:
            rect.x0 = min(rect.x0, max(low, rect.x1 - needed - 0.5))
    return rect


def widest_line(tokens):
    widths = [0.0]
    for token in tokens:
        if token is None:
            widths.append(0.0)
        else:
            widths[-1] += token['width']
    return max(widths)


def scaled(tokens, scale):
    if scale == 1:
        return tokens
    return [t and dict(t, size=t['size'] * scale, width=t['width'] * scale, cs=t['cs'] * scale, rise=t['rise'] * scale) for t in tokens]


def typeset(page, op, tokens, scale=1.0):
    tokens = scaled(tokens, scale)
    rect = text_rect(page, op, widest_line(tokens))
    lh = max(0.8, min(3.0, float(op.get('lh') or 1.2)))
    width = max(rect.width, 4)
    first = next(t for t in tokens if t and not t['space'])
    if op.get('baseline') is not None:
        baseline = rect.y0 + (float(op['baseline']) - rect.y0) * scale
    else:
        baseline = rect.y0 + first['pieces'][0][1].ascender * first['size']
    placed = []
    size = first['size']
    for index, (line, last) in enumerate(wrap_tokens(tokens, width)):
        while line and line[-1]['space']:
            line = line[:-1]
        size = max((t['size'] for t in line), default=first['size'])
        if index:
            baseline += lh * size
        placed.append((line, last, baseline))
    return {'rect': rect, 'width': width, 'lines': placed, 'bottom': baseline + size * 0.25, 'size': first['size'], 'scale': scale}


def readable_scale(op):
    limit = op.get('fit')
    return limit if isinstance(limit, (int, float)) and limit is not True and SMALLEST < limit <= 1 else SMALLEST


def fitted(page, op, tokens, spill=None):
    layout = typeset(page, op, tokens)
    if not op.get('fit') or layout['bottom'] <= layout['rect'].y1:
        return layout
    limit = readable_scale(op)
    if spill and limit > SMALLEST:
        readable = typeset(page, op, tokens, limit)
        if readable['bottom'] > readable['rect'].y1 and not spill(rough_words(readable, op.get('align') or 'left')):
            return readable
    low, high, best = SMALLEST, 1.0, typeset(page, op, tokens, SMALLEST)
    for _ in range(8):
        middle = (low + high) / 2
        candidate = typeset(page, op, tokens, middle)
        if candidate['bottom'] <= candidate['rect'].y1:
            low, best = middle, candidate
        else:
            high = middle
    return best


def token_direction(token):
    if token['space']:
        return 'space'
    return 'rtl' if any(shaping.is_rtl(piece[0]) for piece in token['pieces']) else 'ltr'


def visual_order(line):
    segments = []
    for token in line:
        kind = token_direction(token)
        if segments and segments[-1][0] == 'ltr' and kind in ('ltr', 'space'):
            segments[-1][1].append(token)
        else:
            segments.append([kind, [token]])
    ordered = []
    for kind, tokens in segments:
        trailing = []
        while kind == 'ltr' and tokens and tokens[-1]['space']:
            trailing.insert(0, tokens.pop())
        ordered.append(tokens)
        if trailing:
            ordered.append(trailing)
    return [token for tokens in reversed(ordered) for token in tokens]


def placed_chars(text, font, size, start, end):
    widths = [font.glyph_advance(ord(char)) * size for char in text]
    scale = (end - start) / (sum(widths) or 1)
    chars = []
    for char, width in zip(text, widths):
        chars.append((char, start, start + width * scale))
        start += width * scale
    return chars


class OrderedWriter:
    def __init__(self, page):
        self.page = page
        self.parts = []

    def at(self, color, font, source):
        part = self.parts[-1] if self.parts else None
        known = part['fonts'].get(font.name, (font, source)) if part else None
        if not part or part['color'] != color or known != (font, source):
            part = {'color': color, 'fonts': {}, 'writer': pymupdf.TextWriter(self.page.rect)}
            self.parts.append(part)
        part['fonts'][font.name] = (font, source)
        return part['writer']

    def write(self, ctx):
        for part in self.parts:
            added = pdf_text.write(part['writer'], self.page, *(font for font, _source in part['fonts'].values()), color=rgb(part['color']))
            sources = {source for _font, source in part['fonts'].values()}
            for xref, name in added.items():
                source = next(iter(sources)) if len(sources) == 1 else part['fonts'].get(name, (None, 0))[1]
                if source:
                    ctx.origins[xref] = ctx.stable_font(source)


def draw_layout(page, layout, align, ctx, rtl=False):
    rect, width = layout['rect'], layout['width']
    writer, words = OrderedWriter(page), []
    if rtl and align == 'left':
        align = 'right'
    for number, (line, last, baseline) in enumerate(layout['lines']):
        word = None
        if rtl:
            line = visual_order(line)
        used = sum(t['width'] for t in line)
        x = rect.x0
        gap_extra = 0.0
        if align == 'center':
            x += (width - used) / 2
        elif align == 'right':
            x += width - used
        elif align == 'justify' and not last:
            gaps = sum(1 for t in line if t['space'])
            gap_extra = (width - used) / gaps if gaps else 0.0
        for token in line:
            color = token['run'].get('c') or '#000000'
            y = baseline - token['rise']
            if token['space']:
                word = None
                for text, font, source, _glyphs in token['pieces']:
                    writer.at(color, font, source).append((x, y), text, font=font, fontsize=token['size'])
                x += token['width'] + gap_extra
                continue
            if word is None:
                word = {'chars': [], 'baseline': baseline, 'size': token['size'], 'line': number}
                words.append(word)
            pieces = token['pieces'][::-1] if rtl and any(shaping.is_rtl(p[0]) for p in token['pieces']) else token['pieces']
            for text, font, source, glyphs in pieces:
                target = writer.at(color, font, source)
                start = x
                if glyphs is not None:
                    x += shaping.append(target, (x, y), font, token['size'], glyphs, token['cs'])
                else:
                    for chunk in (text if token['cs'] else [text]):
                        target.append((x, y), chunk, font=font, fontsize=token['size'])
                        x += font.text_length(chunk, fontsize=token['size']) + token['cs'] * len(chunk)
                word['chars'].extend(placed_chars(text, font, token['size'], start, x))
    writer.write(ctx)
    return words


def rough_words(layout, align):
    words = []
    for line, _last, baseline in layout['lines']:
        spare = layout['width'] - sum(token['width'] for token in line)
        x = layout['rect'].x0 + {'center': spare / 2, 'right': spare}.get(align, 0)
        for token in line:
            if not token['space']:
                words.append({'chars': [('', x, x + token['width'])], 'baseline': baseline, 'size': token['size']})
            x += token['width']
    return words


def roomiest(page, op, tokens, judge):
    layout = fitted(page, op, tokens)
    if not judge:
        return layout, False
    free = fitted(page, {**op, 'room': None}, tokens)
    if len(free['lines']) == len(layout['lines']) and abs(free['rect'].x0 - layout['rect'].x0) < 0.1:
        return layout, False
    align = op.get('align') or 'left'
    if judge(rough_words(free, align)) < judge(rough_words(layout, align)):
        return free, True
    return layout, False


def write_text(page, op, picker, ctx, judge=None, spill=None):
    tokens = layout_runs(op, picker)
    if not any(t and not t['space'] for t in tokens):
        return 0.0, []
    layout, beyond = (fitted(page, op, tokens, spill), False) if op.get('fit') else roomiest(page, op, tokens, judge)
    if layout['scale'] < 1:
        ctx.shrunk[ctx.current] = round(layout['scale'], 3)
    text = ''.join(str(run.get('t') or '') for run in op.get('runs') or [])
    words = draw_layout(page, layout, op.get('align') or 'left', ctx, shaping.mostly_rtl(text))
    overflow = layout['size'] if beyond else layout['bottom'] - layout['rect'].y1
    return overflow if overflow > layout['size'] * 0.35 else 0.0, words
