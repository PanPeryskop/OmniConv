import html

from ..anki_text import MATH_RE
from ..formulas import FormulaError, parse, reading
from ..formulas.parse import Fence, Fraction, Root, Row, Script, Sign
from ..formulas.signs import SPACED


def tidy(pieces):
    made = []
    for text, level in pieces:
        if not text:
            continue
        if made and made[-1][1] == level:
            made[-1][0] += text
        else:
            made.append([text, level])
    return made


def plain(pieces):
    return ''.join(text for text, _level in pieces)


def cut(pieces, start, end):
    made, place = [], 0
    for text, level in pieces:
        low, high = max(start, place), min(end, place + len(text))
        if low < high:
            made.append([text[low - place:high - place].replace('\n', ' '), level])
        place += len(text)
    return tidy(made)


def leveled(pieces):
    return any(level for _text, level in pieces)


def moved(pieces, level):
    if not leveled(pieces):
        return [[text, level] for text, _level in pieces]
    return [['^(' if level == 'sup' else '_(', ''], *pieces, [')', '']]


def group(pieces):
    text = plain(pieces)
    return pieces if len(text) < 2 or text.isalnum() and not leveled(pieces) else [['(', ''], *pieces, [')', '']]


def of_formula(node):
    if isinstance(node, Sign):
        return [[f' {node.text} ' if node.kind == 'operator' and node.text in SPACED else node.text, '']]
    if isinstance(node, Row):
        return [piece for item in node.items for piece in of_formula(item)]
    if isinstance(node, Fraction):
        return [*group(of_formula(node.top)), ['/', ''], *group(of_formula(node.bottom))]
    if isinstance(node, Script):
        return [*of_formula(node.base), *(moved(of_formula(node.sub), 'sub') if node.sub else []), *(moved(of_formula(node.sup), 'sup') if node.sup else [])]
    if isinstance(node, Root):
        return [['√', ''], *group(of_formula(node.body))] if not node.degree else [[reading(node), '']]
    if isinstance(node, Fence):
        return [[node.start, ''], *of_formula(node.body), [node.end, '']]
    return [[reading(node), '']]


def of_text(text):
    made, place = [], 0
    for found in MATH_RE.finditer(text):
        try:
            formula = of_formula(parse(found[0][2:-2]))
        except (FormulaError, RecursionError):
            continue
        made += [[text[place:found.start()], ''], *formula]
        place = found.end()
    return tidy([*made, [text[place:], '']]) if made else None


def named(element):
    return element.tag.rpartition('}')[2]


def of_word_math(element):
    name = named(element)
    children = {named(child): child for child in element}

    def inside(key):
        return [piece for child in children.get(key, ()) for piece in of_word_math(child)] if key in children else []

    if name == 't':
        return [[element.text or '', '']]
    if name == 'f':
        return [*group(inside('num')), ['/', ''], *group(inside('den'))]
    if name == 'rad':
        degree = plain(inside('deg'))
        return [[f'{degree}√' if degree else '√', ''], *group(inside('e'))]
    if name in ('sSup', 'sSub', 'sSubSup', 'nary'):
        sign = next((value for child in element.iter() if named(child) == 'chr' for key, value in child.attrib.items() if key.endswith('val')), '∫') if name == 'nary' else ''
        lower, upper = inside('sub'), inside('sup')
        scripts = [*(moved(lower, 'sub') if lower else []), *(moved(upper, 'sup') if upper else [])]
        return [[sign, ''], *scripts, *inside('e')] if sign else [*inside('e'), *scripts]
    if name == 'd':
        limits = {named(child): next(iter(child.attrib.values()), '') for child in element.iter() if named(child) in ('begChr', 'endChr')}
        body = [piece for child in element if named(child) == 'e' for piece in of_word_math(child)]
        return [[limits.get('begChr', '('), ''], *body, [limits.get('endChr', ')'), '']]
    if name in ('limLow', 'limUpp'):
        return [*inside('e'), *moved(inside('lim'), 'sub' if name == 'limLow' else 'sup')]
    if name.endswith('Pr'):
        return []
    return [piece for child in element for piece in of_word_math(child)]


def as_html(pieces):
    return ''.join(f'<{level}>{html.escape(text, quote=False)}</{level}>' if level else html.escape(text, quote=False) for text, level in pieces)
