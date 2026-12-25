import re

import pymupdf

MAX_MATCHES = 2000
AROUND = 40
LINE_BREAK = r'(?:-\s*\n\s*)?'
PLAIN_SIGNS = str.maketrans({'\u00a0': ' ', '\u202f': ' ', '\u2009': ' ', '\u2007': ' ', '\u00ad': '-', '\u2010': '-', '\u2011': '-', '\u2013': '-'})


def digits(value):
    return [int(c) for c in value if c.isdigit()]


def valid_pesel(value):
    d = digits(value)
    if len(d) != 11:
        return False
    weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    return (10 - sum(a * b for a, b in zip(d, weights, strict=False)) % 10) % 10 == d[10]


def valid_nip(value):
    d = digits(value)
    if len(d) != 10:
        return False
    weights = (6, 5, 7, 2, 3, 4, 5, 6, 7)
    check = sum(a * b for a, b in zip(d, weights, strict=False)) % 11
    return check != 10 and check == d[9]


def valid_regon(value):
    d = digits(value)
    if len(d) == 9:
        weights = (8, 9, 2, 3, 4, 5, 6, 7)
    elif len(d) == 14:
        weights = (2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8)
    else:
        return False
    return sum(a * b for a, b in zip(d, weights, strict=False)) % 11 % 10 == d[-1]


def valid_iban(value):
    compact = re.sub(r'\s', '', value).upper()
    if not 15 <= len(compact) <= 34:
        return False
    rotated = compact[4:] + compact[:4]
    return int(''.join(str(int(c, 36)) for c in rotated)) % 97 == 1


def valid_card(value):
    d = digits(value)
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n *= 2
            n -= 9 if n > 9 else 0
        total += n
    return total % 10 == 0


def valid_id_card(value):
    compact = re.sub(r'\s', '', value).upper()
    if not re.fullmatch(r'[A-Z]{3}\d{6}', compact):
        return False
    values = [ord(c) - 55 for c in compact[:3]] + [int(c) for c in compact[3:]]
    weights = (7, 3, 1, 9, 7, 3, 1, 7, 3)
    return sum(a * b for a, b in zip(values, weights, strict=True)) % 10 == 0


CAPITAL = r'[A-ZĄĆĘŁŃÓŚŹŻÄÖÜÁÉÍÑÚ]'
HOUSE = r'\d{1,4}[a-zA-Z]?(?:\s?(?:/|m\.|lok\.)\s?\d{1,4}[a-zA-Z]?)?'
NAMED = rf'(?=\s+(?:(?:[\w.-]+\s+){{0,2}}?{CAPITAL}|[\w.-]+\s+\d))'
STREET = rf'(?:\b(?i:ul|al|pl|os)\.|\b(?i:ulic[aąęy]|alej[aąeęi]|alei|plac(?:u|em)?|osiedl[aeu]|calle|avenida)\b{NAMED}|\bC/)\s*(?:[\w.-]+\s+){{0,4}}?[\w.-]+,?\s+{HOUSE}'
TOWN = rf'\b\d{{2}}-\d{{3}}\s+{CAPITAL}[\w-]+(?:[ -]{CAPITAL}[\w-]+){{0,2}}'
ADDRESS_RE = re.compile(rf'{STREET}(?:,?\s+{TOWN})?|{TOWN}(?:,\s+{STREET})?|\b{CAPITAL}[\w-]{{0,40}}(?:stra(?:ß|ss)e|str\.)\s+\d{{1,4}}[a-z]?(?:,?\s+\d{{5}}\s+{CAPITAL}[\w-]+)?')

PATTERNS = {
    'pesel': (re.compile(r'(?<!\d)\d{11}(?!\d)'), valid_pesel),
    'nip': (re.compile(r'(?<![\d-])(?:PL ?)?\d{3}[- ]?\d{3}[- ]?\d{2}[- ]?\d{2}(?![\d-])'), valid_nip),
    'regon': (re.compile(r'(?<!\d)(?:\d{14}|\d{9})(?!\d)'), valid_regon),
    'iban': (re.compile(r'\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b'), valid_iban),
    'card': (re.compile(r'(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)'), valid_card),
    'id_card': (re.compile(r'\b[A-Z]{3} ?\d{6}\b'), valid_id_card),
    'address': (ADDRESS_RE, None),
    'email': (re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+'), None),
    'date': (re.compile(r'\b(?:\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2})\b'), None),
    'phone': (re.compile(r'(?<![\w+])(?:\+\d{1,3}[ .-]?)?(?:\(?\d{2,4}\)?[ .-]?){2,4}\d{2,4}(?!\w)'), lambda v: 9 <= len(digits(v)) <= 15),
}


def page_chars(page):
    text, boxes = [], []
    for block in page.get_text('rawdict', flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)['blocks']:
        if block['type'] != 0:
            continue
        for line in block['lines']:
            for span in line['spans']:
                for char in span['chars']:
                    text.append(char['c'])
                    boxes.append(char['bbox'])
            text.append('\n')
            boxes.append(None)
        text.append('\n')
        boxes.append(None)
    return ''.join(text).translate(PLAIN_SIGNS), boxes


def match_rects(boxes, start, end):
    rects = []
    for box in boxes[start:end]:
        if box is None:
            continue
        rect = pymupdf.Rect(box)
        last = rects[-1] if rects else None
        if last and abs(last.y0 - rect.y0) < 1 and abs(last.y1 - rect.y1) < 1 and rect.x0 - last.x1 < rect.height:
            rects[-1] = last | rect
        else:
            rects.append(rect)
    return [[round(v, 2) for v in r] for r in rects if not r.is_empty]


def query_pattern(query, whole_word, match_case=False, broken=False):
    words = query.translate(PLAIN_SIGNS).split()
    escaped = r'\s+'.join((LINE_BREAK if broken else '').join(re.escape(char) for char in word) for word in words)
    return re.compile(rf'(?<!\w){escaped}(?!\w)' if whole_word else escaped, 0 if match_case else re.IGNORECASE)


def search_page(page, query='', kinds=(), whole_word=False, phrases=(), match_case=False, broken=False):
    text, boxes = page_chars(page)
    searches = []
    if query and query.strip():
        searches.append(('text', query_pattern(query, whole_word, match_case, broken), None))
    searches += [(kind, *PATTERNS[kind]) for kind in PATTERNS if kind in kinds]
    searches += [(kind, query_pattern(phrase, True), None) for kind, phrase in phrases]
    found, taken = [], []
    for kind, pattern, check in searches:
        for match in pattern.finditer(text):
            value = match.group(0).strip()
            if not value or (check and not check(value)):
                continue
            span = (match.start(), match.end())
            if any(a < span[1] and span[0] < b for a, b in taken):
                continue
            rects = match_rects(boxes, *span)
            if rects:
                taken.append(span)
                found.append({'kind': kind, 'text': value, 'rects': rects, 'around': [text[max(0, span[0] - AROUND):span[0]], text[span[1]:span[1] + AROUND]]})
    return found
