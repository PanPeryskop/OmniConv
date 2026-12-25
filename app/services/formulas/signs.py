from .parse import Accent, Fence, Fraction, Grid, Root, Row, Script, Sign

RAISED = str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹')
LOWERED = str.maketrans('0123456789', '₀₁₂₃₄₅₆₇₈₉')
SPACED = set('=≤≥<>≈≠+−±·×÷∈→⇒⇔')


def parts(node):
    if isinstance(node, Row):
        return node.items
    if isinstance(node, Fraction):
        return [node.top, node.bottom]
    if isinstance(node, Root):
        return [*filter(None, (node.degree,)), node.body]
    if isinstance(node, Script):
        return [node.base, *filter(None, (node.sub, node.sup))]
    if isinstance(node, (Fence, Accent)):
        return [node.body]
    if isinstance(node, Grid):
        return [cell for row in node.rows for cell in row]
    return []


def sizes(node):
    return isinstance(node, (Fraction, Root, Grid)) or isinstance(node, Script) and node.under or any(sizes(part) for part in parts(node))


def outline(node):
    if isinstance(node, Sign):
        return node.text
    if isinstance(node, Fraction):
        return f'⟨{outline(node.top)}¦{outline(node.bottom)}⟩'
    if isinstance(node, Script):
        if node.under and isinstance(node.base, Sign) and node.base.kind == 'big':
            return f'{outline(node.base)}⟨{outline(node.sub) if node.sub else ""}¦{outline(node.sup) if node.sup else ""}⟩'
        return f'{outline(node.base)}{outline(node.sub) if node.sub else ""}{f"^⟨{outline(node.sup)}⟩" if node.sup else ""}'
    inside = ''.join(outline(part) for part in parts(node))
    return f'{node.start}{inside}{node.end}' if isinstance(node, (Fence, Grid)) else inside


def grouped(row):
    text = reading(row)
    return text if len(row.items) <= 1 and not any(isinstance(item, (Fraction, Script)) for item in row.items) else f'({text})'


def raised(row):
    text = reading(row)
    return text.translate(RAISED) if text.isascii() and text.isdigit() else f'^{grouped(row)}'


def lowered(row):
    text = reading(row)
    return text.translate(LOWERED) if text.isascii() and text.isdigit() else text if len(text) == 1 else f'_{grouped(row)}'


def alone(items, place):
    around = [items[other] for other in (place - 1, place + 1) if 0 <= other < len(items)]
    return all(isinstance(item, Sign) and item.kind in ('operator', 'space') for item in around)


def reading(node):
    if isinstance(node, Sign):
        return f' {node.text} ' if node.kind == 'operator' and node.text in SPACED else node.text
    if isinstance(node, Row):
        text, before = '', None
        for place, item in enumerate(node.items):
            made = reading(item) if not isinstance(item, Fraction) or alone(node.items, place) else f'({reading(item)})'
            sign = item.base if isinstance(item, Script) else item
            word = isinstance(sign, Sign) and sign.kind in ('function', 'big')
            if text and (word or before) and text[-1] not in ' (' and made[:1] not in (' ', '(', ''):
                text += ' '
            text, before = text + made, word
        return ' '.join(text.split())
    if isinstance(node, Fraction):
        return f'{grouped(node.top)}/{grouped(node.bottom)}'
    if isinstance(node, Root):
        return f'{raised(node.degree) if node.degree else ""}√({reading(node.body)})'
    if isinstance(node, Script):
        base = reading(node.base)
        if node.under:
            limits = '…'.join(reading(row) for row in (node.sub, node.sup) if row)
            return f'{base}({limits}) '
        return f'{base}{lowered(node.sub) if node.sub else ""}{raised(node.sup) if node.sup else ""}'
    if isinstance(node, Fence):
        return f'{node.start}{reading(node.body)}{node.end}'
    if isinstance(node, Accent):
        return reading(node.body)
    return f'{node.start}{"; ".join(", ".join(reading(cell) for cell in row) for row in node.rows)}{node.end}'
