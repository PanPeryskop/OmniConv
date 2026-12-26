import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

MARKER = re.compile(r'^\s*(?:\d{1,2}[.)]|[•·▪◦*-])\s+')
QUOTES = str.maketrans({'„': '"', '”': '"', '“': '"', '’': "'", '–': '-', '—': '-', '\u00a0': ' ', '\u202f': ' '})
SAME = 0.8


@dataclass
class Found:
    kind: str
    text: str = ''
    level: int = 0
    cells: list = field(default_factory=list)


def tidy(text):
    text = unicodedata.normalize('NFKC', text).translate(QUOTES)
    return ' '.join(' '.join(MARKER.sub('', line) for line in text.split('\n')).split())


def block_text(block):
    if block.kind == 'table':
        return ' '.join(tidy(cell[4]) for cell in sorted(block.cells) if cell[4].strip())
    return tidy(block.text)


def whole_text(blocks):
    return ' '.join(text for text in map(block_text, blocks) if text)


def words(text):
    return [word.strip('.,:;()"\'').lower() for word in text.split() if word.strip('.,:;()"\'')]


def missing(wanted, found):
    return sum((Counter(wanted) - Counter(found)).values())


def order_pairs(truth, text):
    spots = []
    for block in truth:
        wanted = block_text(block)
        if len(wanted) < 6:
            continue
        part = wanted[:60]
        place = fuzz.partial_ratio_alignment(part, text) if len(text) >= len(part) else None
        if place and place.score >= 75:
            spots.append(place.dest_start)
    pairs = [(one, two) for index, one in enumerate(spots) for two in spots[index + 1:]]
    return sum(one <= two for one, two in pairs), len(pairs)


def matched(wanted, found):
    left, count = list(found), 0
    for text in wanted:
        best = max(left, key=lambda other: Levenshtein.normalized_similarity(text, other), default=None)
        if best is not None and Levenshtein.normalized_similarity(text, best) >= SAME:
            left.remove(best)
            count += 1
    return count


def table_shape(cells):
    return sorted(cell[:4] for cell in cells)


def compare(truth, found):
    wanted_text, found_text = whole_text(truth), whole_text(found)
    wanted_words, found_words = words(wanted_text), words(found_text)
    numbers = [word for word in wanted_words if any(sign.isdigit() for sign in word)]
    accents = [word for word in wanted_words if any(ord(sign) > 127 and sign.isalpha() for sign in word)]
    tables = [block for block in truth if block.kind == 'table']
    found_tables = [block for block in found if block.kind == 'table']
    shapes = exact = cells = 0
    for table in tables:
        cells += len(table.cells)
        best = max(found_tables, key=lambda other: fuzz.token_set_ratio(block_text(table), block_text(other)), default=None)
        if best is None:
            continue
        shapes += table_shape(table.cells) == table_shape(best.cells)
        values = {cell[:2]: tidy(cell[4]) for cell in best.cells}
        exact += sum(values.get(cell[:2]) == tidy(cell[4]) for cell in table.cells)
    in_order, pairs = order_pairs(truth, found_text)
    result = {
        'characters': len(wanted_text), 'mistakes': Levenshtein.distance(wanted_text, found_text),
        'words': len(wanted_words), 'lost_words': missing(wanted_words, found_words), 'extra_words': missing(found_words, wanted_words),
        'accents': len(accents), 'lost_accents': missing(accents, found_words),
        'numbers': len(numbers), 'lost_numbers': missing(numbers, found_words),
        'pairs': pairs, 'pairs_in_order': in_order,
        'tables': len(tables), 'table_shapes': shapes, 'cells': cells, 'exact_cells': exact, 'extra_tables': max(0, len(found_tables) - len(tables)),
        'pictures': sum(block.kind == 'picture' for block in truth), 'found_pictures': sum(block.kind == 'picture' for block in found),
    }
    for kind in ('heading', 'list_item'):
        wanted, other = ([block_text(block) for block in blocks if block.kind == kind] for blocks in (truth, found))
        result |= {f'{kind}s': len(wanted), f'found_{kind}s': len(other), f'matched_{kind}s': matched(wanted, other)}
    return result


def lost_lines(lines, found):
    text = re.sub(r'\W', '', whole_text(found)).lower()
    lost = []
    for line in lines:
        parts = [re.sub(r'\W', '', part).lower() for part in tidy(line).split()]
        if re.sub(r'\W', '', tidy(line)).lower() not in text and not all(part in text for part in parts):
            lost.append(line)
    return lost


def percent(part, whole):
    return round(100 * part / whole, 2) if whole else None


def f_score(total, kind):
    matched_count, wanted, found = total[f'matched_{kind}s'], total[f'{kind}s'], total[f'found_{kind}s']
    return percent(2 * matched_count, wanted + found)


def summary(results):
    total = Counter()
    for result in results:
        total.update({name: value for name, value in result.items() if isinstance(value, (int, float))})
    values = {
        'pages': len(results),
        'character_error': percent(total['mistakes'], total['characters']),
        'lost_words': percent(total['lost_words'], total['words']),
        'extra_words': percent(total['extra_words'], total['words']),
        'order': percent(total['pairs_in_order'], total['pairs']),
        'headings': f_score(total, 'heading'),
        'list_items': f_score(total, 'list_item'),
        'table_shapes': percent(total['table_shapes'], total['tables']),
        'exact_cells': percent(total['exact_cells'], total['cells']),
        'extra_tables': total['extra_tables'],
        'pictures': percent(min(total['found_pictures'], total['pictures']), total['pictures']),
        'accent_words': percent(total['accents'] - total['lost_accents'], total['accents']),
        'wrong_numbers_per_1000': round(1000 * total['lost_numbers'] / total['numbers'], 1) if total['numbers'] else None,
        'lost_lines': total['lost_lines'],
        'seconds': round(total['seconds'] / len(results), 2) if results else None,
    }
    return {name: value for name, value in values.items() if value is not None}


LOWER_IS_BETTER = {'character_error', 'lost_words', 'extra_words', 'extra_tables', 'wrong_numbers_per_1000', 'lost_lines'}
COMPARED = ('character_error', 'lost_words', 'order', 'headings', 'list_items', 'table_shapes', 'exact_cells', 'pictures', 'accent_words', 'lost_lines')


def worse(before, after, allowed=0.5):
    found = []
    for group, values in after.items():
        for name in COMPARED:
            if name in values and name in before.get(group, {}):
                change = values[name] - before[group][name]
                if (change if name in LOWER_IS_BETTER else -change) >= allowed:
                    found.append((group, name, before[group][name], values[name]))
    return found
