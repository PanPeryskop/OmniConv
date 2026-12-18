import re
from functools import lru_cache

ENTRY_RE = re.compile(rb'^((?:<[0-9a-f]{4}> ){1,2})<([0-9a-f]{4})>(?=\s*$)', re.M | re.I)
PLAIN_CODES = range(0x20, 0x180)


@lru_cache(maxsize=64)
def plain_glyphs(font):
    glyphs = {}
    for code in PLAIN_CODES:
        glyph = font.has_glyph(code)
        if glyph:
            glyphs.setdefault(glyph, code)
    return glyphs


def plain_map(text, font):
    glyphs = plain_glyphs(font)

    def entry(match):
        bounds = [int(part.strip(b'<>'), 16) for part in match[1].split()]
        codes = [glyphs.get(glyph, -1) for glyph in range(bounds[0], bounds[-1] + 1)]
        if codes[0] < 0 or codes != list(range(codes[0], codes[0] + len(codes))):
            return match[0]
        return match[1] + b'<%04x>' % codes[0]

    return ENTRY_RE.sub(entry, text)


def write(writer, page, *fonts, **options):
    doc = page.parent
    before = {entry[0] for entry in page.get_fonts()}
    writer.write_text(page, **options)
    added = {entry[0]: entry[3] for entry in page.get_fonts() if entry[0] not in before}
    for xref, name in added.items():
        font = fonts[0] if len(fonts) == 1 else next((font for font in fonts if font.name == name), None)
        kind, value = doc.xref_get_key(xref, 'ToUnicode')
        if font is None or kind != 'xref':
            continue
        stream = int(value.split()[0])
        text = doc.xref_stream(stream)
        fixed = plain_map(text, font)
        if fixed != text:
            doc.update_stream(stream, fixed)
    return set(added)
