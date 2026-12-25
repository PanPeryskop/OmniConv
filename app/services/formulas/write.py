from lxml import etree

from .parse import Accent, Fence, Fraction, Root, Row, Script, Sign
from .signs import sizes

M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'
MATHML = 'http://www.w3.org/1998/Math/MathML'
RELATIONS = set('=≤≥<>≈≠∈→⇒⇔')


def part(name, *children, **values):
    made = etree.Element(f'{{{M}}}{name}', nsmap={'m': M})
    for key, value in values.items():
        made.set(f'{{{M}}}{key}', value)
    made.extend(children)
    return made


def run(text, upright=False):
    fonts = etree.Element(f'{{{W}}}rPr', nsmap={'w': W})
    etree.SubElement(fonts, f'{{{W}}}rFonts', {f'{{{W}}}ascii': 'Cambria Math', f'{{{W}}}hAnsi': 'Cambria Math'})
    words = part('t')
    words.text = text
    if text != text.strip():
        words.set(XML_SPACE, 'preserve')
    return part('r', *([part('rPr', part('sty', val='p'))] if upright else []), fonts, words)


def word_row(row):
    items, made, place = row.items, [], 0
    while place < len(items):
        item = items[place]
        sign, place = item.base if isinstance(item, Script) else item, place + 1
        if isinstance(sign, Sign) and sign.kind == 'big' and place < len(items) and not relation(items[place]):
            made.append(summed(sign, item, items[place]))
            place += 1
        else:
            made += word(item)
    return made


def relation(item):
    return isinstance(item, Sign) and (item.text in RELATIONS or item.kind == 'space')


def summed(sign, item, body):
    sub, sup = (item.sub, item.sup) if isinstance(item, Script) else (None, None)
    looks = [part('chr', val=sign.text), part('limLoc', val='undOvr' if sign.text not in '∫∬∭∮' else 'subSup')]
    looks += [part(name, val='1') for name, held in (('subHide', sub), ('supHide', sup)) if held is None]
    return part('nary', part('naryPr', *looks), part('sub', *(word_row(sub) if sub else [])), part('sup', *(word_row(sup) if sup else [])), part('e', *word(body)))


def word_fence(start, end, body):
    return part('d', part('dPr', part('begChr', val=start), part('endChr', val=end)), part('e', *body))


def word(node):
    if isinstance(node, Row):
        return word_row(node)
    if isinstance(node, Sign):
        return [run(node.text, node.kind in ('text', 'function'))] if node.text else []
    if isinstance(node, Fraction):
        looks = [] if node.bar else [part('fPr', part('type', val='noBar'))]
        return [part('f', *looks, part('num', *word_row(node.top)), part('den', *word_row(node.bottom)))]
    if isinstance(node, Root):
        looks = [] if node.degree else [part('radPr', part('degHide', val='1'))]
        return [part('rad', *looks, part('deg', *(word_row(node.degree) if node.degree else [])), part('e', *word_row(node.body)))]
    if isinstance(node, Script):
        return [word_script(node)]
    if isinstance(node, Fence):
        if node.start and node.end and not sizes(node.body):
            return [run(node.start), *word_row(node.body), run(node.end)]
        return [word_fence(node.start, node.end, word_row(node.body))]
    if isinstance(node, Accent):
        if node.sign == '\u0305':
            return [part('bar', part('barPr', part('pos', val='top')), part('e', *word_row(node.body)))]
        return [part('acc', part('accPr', part('chr', val=node.sign)), part('e', *word_row(node.body)))]
    rows = [part('mr', *(part('e', *word_row(cell)) for cell in [*row, *[Row()] * (max(map(len, node.rows)) - len(row))])) for row in node.rows]
    count = part('count', val=str(max(map(len, node.rows))))
    grid = part('m', part('mPr', part('mcs', part('mc', part('mcPr', count, part('mcJc', val='left' if node.start == '{' else 'center'))))), *rows)
    return [word_fence(node.start, node.end, [grid])] if node.start or node.end else [grid]


def word_script(node):
    base = word(node.base)
    if node.under:
        for row, name in ((node.sub, 'limLow'), (node.sup, 'limUpp')):
            if row:
                base = [part(name, part('e', *base), part('lim', *word_row(row)))]
        return base[0]
    if node.sub and node.sup:
        return part('sSubSup', part('e', *base), part('sub', *word_row(node.sub)), part('sup', *word_row(node.sup)))
    if node.sub:
        return part('sSub', part('e', *base), part('sub', *word_row(node.sub)))
    return part('sSup', part('e', *base), part('sup', *word_row(node.sup)))


def omml(row, display=False):
    made = part('oMath', *word_row(row))
    return part('oMathPara', made) if display else made


def element(name, *children, text=None, **values):
    made = etree.Element(name, values)
    made.text = text
    made.extend(children)
    return made


def web_row(row):
    found = [web(item) for item in row.items]
    return found[0] if len(found) == 1 else element('mrow', *found)


def web(node):
    if isinstance(node, Row):
        return web_row(node)
    if isinstance(node, Sign):
        if node.kind == 'space':
            return element('mspace', width=f'{len(node.text) * 0.25}em')
        if node.kind == 'number':
            return element('mn', text=node.text)
        if node.kind in ('text', 'empty'):
            return element('mtext', text=node.text)
        return element('mo' if node.kind in ('operator', 'big') else 'mi', text=node.text, **({'stretchy': 'false'} if node.text in '()[]{}|' and node.kind == 'operator' else {}))
    if isinstance(node, Fraction):
        return element('mfrac', web_row(node.top), web_row(node.bottom), **({} if node.bar else {'linethickness': '0'}))
    if isinstance(node, Root):
        return element('mroot', web_row(node.body), web_row(node.degree)) if node.degree else element('msqrt', web_row(node.body))
    if isinstance(node, Script):
        names = ('munder', 'mover', 'munderover') if node.under else ('msub', 'msup', 'msubsup')
        rows = [web_row(row) for row in (node.sub, node.sup) if row]
        return element(names[2] if len(rows) == 2 else names[0] if node.sub else names[1], web(node.base), *rows)
    if isinstance(node, Fence):
        return web_fence(node.start, node.end, web_row(node.body))
    if isinstance(node, Accent):
        return element('mover', web_row(node.body), element('mo', text={'\u0302': '^', '\u0303': '~', '\u0305': '¯', '\u20d7': '→', '\u0307': '˙', '\u0308': '¨'}[node.sign]), accent='true')
    grid = element('mtable', *(element('mtr', *(element('mtd', web_row(cell)) for cell in row)) for row in node.rows))
    return web_fence(node.start, node.end, grid) if node.start or node.end else grid


def web_fence(start, end, body):
    return element('mrow', *([element('mo', text=start)] if start else []), body, *([element('mo', text=end)] if end else []))


def mathml(row, display=False):
    made = element('math', element('mrow', *(web(item) for item in row.items)), xmlns=MATHML, display='block' if display else 'inline')
    return etree.tostring(made, encoding='unicode')
