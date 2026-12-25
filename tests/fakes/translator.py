import json
import re

MARKER = 'You translate parts of a document'
TERMS_MARKER = 'You prepare a glossary for the translation of a document'
MONTHS = dict(zip(
    'stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia'.split(),
    'January February March April May June July August September October November December'.split()))
KNOWN = {**MONTHS, 'zł': 'zł'}
PLAIN = str.maketrans('ąćęłńóśźżĄĆĘŁŃÓŚŹŻ', 'acelnoszzACELNOSZZ')
PART = re.compile(r'^\[(\d+)\] (?:\(at most \d+\) )?(.*)$', re.M)


def words(text):
    text = re.sub(r'(?<!\d)(\d{1,3})[ \u00a0](\d{3}),(\d\d)(?!\d)', r'\1,\2.\3', text)
    return ''.join(
        piece if piece.startswith('<') else re.sub(r'[^\W\d_]{2,}', lambda found: KNOWN.get(found[0]) or f'x{found[0].translate(PLAIN)}', piece) for piece in re.split(r'(<[^>]*>)', text))


def translated(text, again=False):
    if 'POPRAWI' in text and not again:
        return re.sub(r'<[^>]*>', '', words(text))
    if 'GUBI' in text:
        return re.sub(r'<[^>]*>', '', words(text))
    if 'PSUJE' in text:
        return re.sub(r'</\d+>', '', words(text)) + '<99>'
    if 'LICZBA' in text:
        return re.sub(r'(?<![<\/])\d', '7', words(text))
    if 'PETLA' in text:
        return 'xword and ' * 700
    return words(text)


def reply(system, user):
    if TERMS_MARKER in system:
        return json.dumps({'terms': []})
    again = '<notes>' in user
    material = user.split('<material>\n', 1)[1].split('\n</material>', 1)[0]
    lines = [{'number': int(number), 'text': translated(text, again)} for number, text in PART.findall(material) if 'POMIJA' not in text]
    return json.dumps({'lines': lines}, ensure_ascii=False)


def is_translation(system):
    return MARKER in system or TERMS_MARKER in system
