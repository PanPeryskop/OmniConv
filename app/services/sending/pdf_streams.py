import re

from ..pdf_tags import inline_image_end, reliable, tokens

PATHS = {b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*', b'S', b's'}
GONE = {b'Tj', b'TJ', b'Do', b'sh', b'BI'}
LINES = {b"'", b'"'}
PAINT = PATHS | GONE | LINES
REFERENCE = re.compile(r'(\d+) 0 R')
NAMED = re.compile(r'/([^\s/<>\[\]()]+)\s+(\d+) 0 R')


def named_in(doc, holder, key):
    kind, value = doc.xref_get_key(holder, key)
    if kind == 'xref':
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    return {name: int(xref) for name, xref in NAMED.findall(value)} if kind in ('dict', 'xref') else {}


def layered(doc, xref, off):
    kind, value = doc.xref_get_key(xref, 'OC')
    return kind == 'xref' and is_off(doc, int(value.split()[0]), off)


def is_off(doc, xref, off):
    if xref in off:
        return True
    if doc.xref_get_key(xref, 'Type')[1] != '/OCMD' or doc.xref_get_key(xref, 'VE')[0] != 'null' or doc.xref_get_key(xref, 'P')[1] not in ('null', '/AnyOn', '/AllOn'):
        return False
    groups = [int(number) for number in REFERENCE.findall(doc.xref_get_key(xref, 'OCGs')[1])]
    every = doc.xref_get_key(xref, 'P')[1] != '/AllOn'
    return bool(groups) and (all if every else any)(group in off for group in groups)


def without_paint(data, names):
    pieces, at, stack, start, first, last, count = [], 0, [], None, None, None, 0
    if not reliable(data):
        return data, 0
    for kind, value, offset in tokens(data):
        if kind == 'operand':
            start, first = (offset, value) if start is None else (start, first)
            last = value
            continue
        begin, start = (offset if start is None else start), None
        if value in (b'BDC', b'BMC'):
            stack.append(first == b'/OC' and last.lstrip(b'/').decode('latin-1') in names)
        elif value == b'EMC' and stack:
            stack.pop()
        elif value in PAINT and any(stack):
            end = offset + len(value)
            if value == b'BI':
                end = inline_image_end(data, end)[0]
            pieces += [data[at:begin], b' n ' if value in PATHS else b' T* ' if value in LINES else b' ']
            at, count = end, count + 1
    return b''.join([*pieces, data[at:]]), count


def resources_of(doc, xref):
    for _step in range(32):
        kind, value = doc.xref_get_key(xref, 'Resources')
        if kind == 'xref':
            return int(value.split()[0]), ''
        if kind != 'null':
            return xref, 'Resources/'
        parent = doc.xref_get_key(xref, 'Parent')
        if parent[0] != 'xref':
            break
        xref = int(parent[1].split()[0])
    return None


def owners(doc):
    found = []
    for page in doc:
        contents = page.get_contents()
        place = resources_of(doc, page.xref) if contents else None
        if place:
            found.append((page, contents, *place))
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, 'Subtype')[1] == '/Form' and doc.xref_is_stream(xref):
            place = resources_of(doc, xref)
            if place:
                found.append((None, [xref], *place))
    return found


def off_layers(doc):
    try:
        return {xref: group['name'] for xref, group in doc.get_ocgs().items() if not group['on']}
    except (RuntimeError, ValueError):
        return {}


def clear_layers(doc, off, dry=False):
    total = 0
    for page, contents, holder, prefix in owners(doc):
        names = {name for name, xref in named_in(doc, holder, f'{prefix}Properties').items() if is_off(doc, xref, off)}
        if not names:
            continue
        data = b'\n'.join(doc.xref_stream(xref) or b'' for xref in contents)
        cleaned, count = without_paint(data, names)
        total += count
        if count and not dry:
            target = contents[0]
            if page is not None:
                target = doc.get_new_xref()
                doc.update_object(target, '<<>>')
            doc.update_stream(target, cleaned)
            if page is not None:
                page.set_contents(target)
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, 'Type')[1] in ('/OCMD', '/OCG') or not layered(doc, xref, off):
            continue
        kind = doc.xref_get_key(xref, 'Subtype')[1]
        if kind in ('/Form', '/Image') and doc.xref_is_stream(xref) and len(doc.xref_stream_raw(xref) or b'') > 1:
            total += 1
            if not dry:
                doc.update_object(xref, '<</Type/XObject/Subtype/Form/BBox[0 0 0 0]>>')
                doc.update_stream(xref, b' ', compress=False)
    for page in doc:
        gone = [annot.xref for annot in page.annots() if layered(doc, annot.xref, off)]
        total += len(gone)
        for xref in [] if dry else gone:
            page.delete_annot(page.load_annot(xref))
    if not dry:
        for xref in off:
            doc.xref_set_key(xref, 'Name', '(-)')
    return total


ESCAPES = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'b': b'\b', b'f': b'\f'}
ESCAPE = re.compile(rb'\\([0-7]{1,3}|\r\n|.)', re.S)


def letter(match):
    value = match[1]
    if value[:1] in b'01234567':
        return bytes([int(value, 8) & 0xFF])
    return b'' if value in (b'\n', b'\r', b'\r\n') else ESCAPES.get(value, value)


def codes(token):
    if token.startswith(b'('):
        return ESCAPE.sub(letter, token[1:-1])
    body = re.sub(rb'[^0-9A-Fa-f]', b'', token)
    return bytes.fromhex((body + b'0' * (len(body) % 2)).decode())


def glyph_by_glyph(data, sizes):
    pieces, at, start, operands, size = [], 0, None, [], None
    if not reliable(data):
        return data
    for kind, value, offset in tokens(data):
        if kind == 'operand':
            start = offset if start is None else start
            operands.append(value)
            continue
        if value == b'Tf' and len(operands) >= 2:
            size = sizes.get(operands[-2].lstrip(b'/').decode('latin-1'))
        elif value in (b'Tj', b'TJ') and size and start is not None:
            shown = []
            for operand in operands:
                if operand[:1] in b'(<':
                    text = codes(operand)
                    shown += [b'<%s>Tj' % text[place:place + size].hex().encode() for place in range(0, len(text), size)]
                elif operand not in (b'[', b']'):
                    shown.append(b'[%s]TJ' % operand)
            pieces += [data[at:start], b' '.join(shown)]
            at = offset + len(value)
        start, operands = None, []
    return b''.join([*pieces, data[at:]])


def code_size(doc, font):
    if doc.xref_get_key(font, 'Subtype')[1] != '/Type0':
        return 1
    return 2 if doc.xref_get_key(font, 'Encoding')[1] in ('/Identity-H', '/Identity-V') else None


def spread_letters(page, done):
    doc = page.parent
    streams = [(page.get_contents(), page.xref)] + [([item[0]], item[0]) for item in page.get_xobjects()]
    for contents, owner in streams:
        place = resources_of(doc, owner) or resources_of(doc, page.xref)
        if not contents or not place or owner in done:
            continue
        done.add(owner)
        sizes = {name: code_size(doc, xref) for name, xref in named_in(doc, place[0], f'{place[1]}Font').items()}
        data = b'\n'.join(doc.xref_stream(xref) or b'' for xref in contents)
        spread = glyph_by_glyph(data, sizes)
        if spread == data:
            continue
        target = owner
        if owner == page.xref:
            target = doc.get_new_xref()
            doc.update_object(target, '<<>>')
        doc.update_stream(target, spread)
        if owner == page.xref:
            page.set_contents(target)
