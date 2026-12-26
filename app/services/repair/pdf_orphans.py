import io
import re
from collections import Counter
from dataclasses import dataclass, field

from .text_encoding import plausible

TOKENS = re.compile(rb'\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f\s]*>|/[^\s/<>\[\](){}%]+|[-+.\d]+|[A-Za-z\'"*]+|\[|\]|<<|>>', re.S)
CHARACTERS = re.compile(rb'beginbfchar(.*?)endbfchar', re.S)
RANGES = re.compile(rb'beginbfrange(.*?)endbfrange', re.S)
PAIR = re.compile(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>')
RANGE = re.compile(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])')
ESCAPES = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'b': b'\b', b'f': b'\f'}
MAX_CODES = 65536
SURE_ADVANTAGE = 0.15


@dataclass
class CodeMap:
    number: int
    wide: bool
    letters: dict = field(default_factory=dict)


def letters_of(raw):
    data = bytes.fromhex(raw.decode() + '0' * (len(raw) % 2))
    return data.decode('utf-16-be', 'ignore') if len(data) > 1 else data.decode('latin-1')


def code_map(number, data):
    found, wide = CodeMap(number, True), 0
    for block in CHARACTERS.findall(data):
        for code, letters in PAIR.findall(block):
            wide = max(wide, len(code))
            found.letters[int(code, 16)] = letters_of(letters)
    for block in RANGES.findall(data):
        for first, last, letters in RANGE.findall(block):
            wide = max(wide, len(first))
            begin, end = int(first, 16), min(int(last, 16), int(first, 16) + MAX_CODES)
            listed = PAIR.findall(letters.replace(b'<', b'<0><')) if letters.startswith(b'[') else None
            for index, code in enumerate(range(begin, end + 1)):
                if listed is not None:
                    if index < len(listed):
                        found.letters[code] = letters_of(listed[index][1])
                elif len(letters) > 3:
                    start = letters_of(letters.strip(b'<>'))
                    if start and ord(start[-1]) + index < 0x110000:
                        found.letters[code] = start[:-1] + chr(ord(start[-1]) + index)
            if len(found.letters) > MAX_CODES:
                break
    found.wide = wide > 2
    return found


def string_bytes(token):
    if token.startswith(b'<'):
        digits = re.sub(rb'\s', b'', token[1:-1])
        return bytes.fromhex((digits + b'0' * (len(digits) % 2)).decode())
    return re.sub(rb'\\([0-7]{1,3}|\r\n|.)', lambda found: bytes([int(found[1], 8) & 255]) if found[1][:1].isdigit() else ESCAPES.get(found[1], b'' if found[1][:1] in b'\r\n' else found[1]), token[1:-1], flags=re.S)


def used_strings(data):
    font, strings, used = None, [], {}
    last = None
    for match in TOKENS.finditer(data):
        token = match[0]
        if token[:1] in b'(<' and token not in (b'<<', b'>>'):
            strings.append(string_bytes(token))
        elif token.startswith(b'/'):
            last = token[1:]
        elif token == b'Tf':
            font, strings = last, []
        elif token in (b'Tj', b'TJ', b"'", b'"'):
            used.setdefault(font, []).extend(strings)
            strings = []
    return used


def is_text(data):
    return b'BT' in data and b'ET' in data and (b'Tj' in data or b'TJ' in data)


def decoded(strings, found):
    if found.wide:
        codes = [value[index] << 8 | value[index + 1] for value in strings for index in range(0, len(value) - 1, 2)]
        if any(len(value) % 2 for value in strings):
            return None, codes
    else:
        codes = [code for value in strings for code in value]
    if not codes or not set(codes) <= set(found.letters):
        return None, codes
    return ''.join(found.letters[code] for code in codes), codes


def best_map(strings, maps):
    marks = []
    for found in maps:
        text, _codes = decoded(strings, found)
        if text is not None:
            marks.append((plausible(text), found, text))
    plain = b''.join(strings).decode('cp1252', 'replace')
    if plain.isprintable() and plausible(plain) > 0.5:
        marks.append((plausible(plain), None, plain))
    if not marks:
        return False, None, False
    marks.sort(key=lambda mark: -mark[0])
    others = [mark for mark in marks[1:] if mark[2] != marks[0][2]]
    return True, marks[0][1], not others or marks[0][0] - others[0][0] >= SURE_ADVANTAGE


class FontFiles:
    def __init__(self, objects):
        from fontTools.ttLib import TTFont
        self.files, self.objects = [], objects
        for item in objects.items.values():
            if item.is_stream and not item.cut and item.says(rb'/Length1\s') and not item.says(rb'/Length2\s+[1-9]'):
                data, state = objects.data(item)
                try:
                    font = TTFont(io.BytesIO(data or b''), lazy=True, fontNumber=0)
                    glyphs = font['glyf']
                    drawn = {index for index, name in enumerate(font.getGlyphOrder()) if glyphs[name].numberOfContours}
                    self.files.append((item.number, font, drawn))
                except Exception:
                    continue

    def match(self, found, used):
        wanted = {code for code in used if found.letters.get(code, '').strip()}
        marks = sorted(((len(wanted ^ (drawn - {0})), -len(wanted & drawn), number, font) for number, font, drawn in self.files if wanted <= drawn), key=lambda mark: mark[:3])
        if not marks or len(marks) > 1 and marks[0][0] == marks[1][0]:
            return None
        return marks[0][2], marks[0][3]


def spare_font():
    from ..font_match import font_dirs
    for folder in font_dirs():
        for name in ('arial.ttf', 'DejaVuSans.ttf', 'LiberationSans-Regular.ttf'):
            path = next(folder.rglob(name), None) if folder.is_dir() else None
            if path:
                return path.read_bytes()
    return None


class Fonts:
    def __init__(self, objects, take_number):
        self.objects, self.take_number = objects, take_number
        self.maps = []
        for item in objects.items.values():
            if item.is_stream and not item.says(rb'/Subtype\s*/(?:Image|Form)|/Length1\s'):
                data, _state = objects.data(item)
                if data and b'begincmap' in data[:5000]:
                    self.maps.append(code_map(item.number, data))
        self.files = FontFiles(objects)
        self.made, self.extra, self.spare, self.used = {}, [], None, {}

    def add(self, body):
        number = self.take_number()
        self.extra.append((number, body))
        return number

    def spare_file(self):
        if self.spare is None:
            from fontTools.ttLib import TTFont
            data = spare_font()
            self.spare = (self.add(b'<</Length %d/Length1 %d>>\nstream\n%s\nendstream' % (len(data), len(data), data)), TTFont(io.BytesIO(data), lazy=True)) if data else ()
        return self.spare

    def choose(self, strings):
        known, found, sure = best_map(strings, self.maps)
        if known and found:
            self.used.setdefault(found.number, set()).update(decoded(strings, found)[1])
        return known, found, sure

    def font_for(self, found):
        key = found.number if found else None
        if key not in self.made:
            self.made[key] = self.plain_font() if found is None else self.wide_font(found) if found.wide else self.narrow_font(found)
        return self.made[key]

    def plain_font(self):
        return self.add(b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>')

    def descriptor(self, file_number, font):
        head, line, scale = font['head'], font['hhea'], 1000 / font['head'].unitsPerEm
        values = tuple(round(value * scale) for value in (head.xMin, head.yMin, head.xMax, head.yMax, line.ascent, line.descent, line.ascent * 0.8))
        return self.add(b'<</Type/FontDescriptor/FontName/Recovered/Flags 4/FontBBox[%d %d %d %d]/ItalicAngle 0/Ascent %d/Descent %d/CapHeight %d/StemV 80/FontFile2 %d 0 R>>' % (*values, file_number))

    def wide_font(self, found):
        own = self.files.match(found, self.used[found.number])
        number, font = own or self.spare_file() or (None, None)
        if font is None:
            return self.plain_font()
        order, scale, sizes = font.getGlyphOrder(), 1000 / font['head'].unitsPerEm, font['hmtx']
        glyphs = {code: code for code in found.letters if code < len(order)}
        places = b'/Identity'
        if not own:
            known = font.getBestCmap()
            glyphs = {code: font.getGlyphID(known[ord(letters[0])]) for code, letters in found.letters.items() if letters and ord(letters[0]) in known}
            table = bytearray(2 * (max(glyphs, default=0) + 1))
            for code, glyph in glyphs.items():
                table[code * 2:code * 2 + 2] = glyph.to_bytes(2, 'big')
            places = b'%d 0 R' % self.add(b'<</Length %d>>\nstream\n%s\nendstream' % (len(table), bytes(table)))
        widths = b' '.join(b'%d[%d]' % (code, round(sizes[order[glyph]][0] * scale)) for code, glyph in sorted(glyphs.items()))
        inner = self.add(b'<</Type/Font/Subtype/CIDFontType2/BaseFont/Recovered/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/CIDToGIDMap %s/DW 500/W[%s]/FontDescriptor %d 0 R>>' % (places, widths, self.descriptor(number, font)))
        return self.add(b'<</Type/Font/Subtype/Type0/BaseFont/Recovered/Encoding/Identity-H/DescendantFonts[%d 0 R]/ToUnicode %d 0 R>>' % (inner, found.number))

    def narrow_font(self, found):
        spare = self.spare_file()
        if not spare:
            return self.plain_font()
        number, font = spare
        known, scale, sizes = font.getBestCmap(), 1000 / font['head'].unitsPerEm, font['hmtx']
        names, widths = [], []
        for code in range(256):
            letter = (found.letters.get(code) or '\0')[0]
            names.append(b'/uni%04X' % ord(letter) if ord(letter) in known and ord(letter) < 0x10000 else b'/.notdef')
            widths.append(b'%d' % (round(sizes[known[ord(letter)]][0] * scale) if ord(letter) in known else 0))
        return self.add(b'<</Type/Font/Subtype/TrueType/BaseFont/Recovered/FirstChar 0/LastChar 255/Widths[%s]/Encoding<</Type/Encoding/Differences[0%s]>>/FontDescriptor %d 0 R/ToUnicode %d 0 R>>' % (
            b' '.join(widths), b''.join(names), self.descriptor(number, font), found.number))


def common_box(objects):
    boxes = Counter(found[1] for item in objects.items.values() if not item.is_stream and (found := re.search(rb'/MediaBox\s*(\[[-\d.\s]+\])', item.body)))
    return boxes.most_common(1)[0][0] if boxes else b'[0 0 595 842]'


def orphan_pages(objects, skipped, take_number):
    texts = []
    for item in objects.items.values():
        if item.is_stream and item.number not in skipped and not item.says(rb'/Subtype|/Length1\s|/Type\s*/(?!Page)|/PatternType|/FunctionType'):
            data, _state = objects.data(item)
            if data and is_text(data):
                texts.append((item, data))
    if not texts:
        return [], [], 0, 0
    fonts, box, pages, unsure, unread = Fonts(objects, take_number), common_box(objects), [], 0, 0
    chosen = [(item, [(name, *fonts.choose(strings)) for name, strings in used_strings(data).items()]) for item, data in texts]
    for item, found_fonts in chosen:
        names = b''.join(b'/%s %d 0 R' % (name or b'F', fonts.font_for(found)) for name, known, found, _sure in found_fonts if known)
        if not names:
            unread += 1
            continue
        unsure += not all(known and sure for _name, known, _found, sure in found_fonts)
        pages.append(b'<</Type/Page/MediaBox%s/Resources<</Font<<%s>>>>/Contents %d 0 R' % (box, names, item.number))
    return pages, fonts.extra, unsure, unread
