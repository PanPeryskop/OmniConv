import re

from ..quote_facts import letters_of, plain_word

STYLES = ('apa', 'iso', 'mla', 'ieee')
LANGUAGES = ('en', 'pl', 'de', 'es')
FILES = ('docx', 'bib', 'ris')
WORDS = {
    'en': {'title': 'References', 'in': 'In', 'ed': 'Ed.', 'eds': 'Eds.', 'nodate': 'n.d.', 'others': 'et al.', 'and': 'and', 'thesis': 'Thesis', 'vol': 'vol.', 'no': 'no.', 'pages': 'pp.', 'page': 'p.', 'edited': 'edited by'},
    'pl': {'title': 'Bibliografia', 'in': 'W', 'ed': 'red.', 'eds': 'red.', 'nodate': 'b.d.', 'others': 'i in.', 'and': 'i', 'thesis': 'Praca dyplomowa', 'vol': 't.', 'no': 'nr', 'pages': 's.', 'page': 's.', 'edited': 'red.'},
    'de': {'title': 'Literaturverzeichnis', 'in': 'In', 'ed': 'Hrsg.', 'eds': 'Hrsg.', 'nodate': 'o. J.', 'others': 'et al.', 'and': 'und', 'thesis': 'Abschlussarbeit', 'vol': 'Bd.', 'no': 'Nr.', 'pages': 'S.', 'page': 'S.', 'edited': 'herausgegeben von'},
    'es': {'title': 'Referencias', 'in': 'En', 'ed': 'Ed.', 'eds': 'Eds.', 'nodate': 's.f.', 'others': 'et al.', 'and': 'y', 'thesis': 'Tesis', 'vol': 'vol.', 'no': 'n.º', 'pages': 'pp.', 'page': 'p.', 'edited': 'editado por'},
}
WITHIN = ('article', 'chapter', 'conference')
BIB_KINDS = {'article': 'article', 'book': 'book', 'chapter': 'incollection', 'conference': 'inproceedings', 'thesis': 'phdthesis', 'report': 'techreport', 'web': 'misc', 'other': 'misc'}
RIS_KINDS = {'article': 'JOUR', 'book': 'BOOK', 'chapter': 'CHAP', 'conference': 'CPAPER', 'thesis': 'THES', 'report': 'RPRT', 'web': 'ELEC', 'other': 'GEN'}
TEX = {'\\': r'\textbackslash{}', '{': r'\{', '}': r'\}', '&': r'\&', '%': r'\%', '$': r'\$', '#': r'\#', '_': r'\_', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}'}
ALPHABET = {letter: place for place, letter in enumerate('0123456789aąbcćdeęfghijklłmnńoópqrsśtuvwxyzźż')}


def initials(given):
    names = [name for name in given.split() if name]
    return ' '.join('-'.join(part[0].upper() + '.' for part in name.split('-') if part) if '.' not in name else ' '.join(part + '.' for part in name.split('.') if part).replace('. -', '.-') for name in names)


def edition(number, language):
    if language == 'pl':
        return f'wyd. {number}'
    if language == 'de':
        return f'{number}. Aufl.'
    if language == 'es':
        return f'{number}.ª ed.'
    value = int(number) if number.isdigit() else 0
    ending = 'th' if value % 100 in (11, 12, 13) else {1: 'st', 2: 'nd', 3: 'rd'}.get(value % 10, 'th')
    return f'{number}{ending if value else ""} ed.'


def link_of(record):
    if record['doi']:
        return f'https://doi.org/{record["doi"]}'
    if record['arxiv']:
        return f'https://arxiv.org/abs/{record["arxiv"]}'
    return record['url']


def closed(text):
    return text if text[-1:] in '.?!…' else f'{text}.'


def paged(pages, words):
    return f'{words["pages" if re.search(r"[–,-]", pages) else "page"]} {pages}'


class Line:
    def __init__(self):
        self.runs = []

    def add(self, text, slanted=False):
        if text:
            if self.runs and self.runs[-1][1] == slanted:
                self.runs[-1][0] += text
            else:
                self.runs.append([text, slanted])
        return self


def apa_people(people, joined):
    names = [f'{person["family"]}, {initials(person["given"])}' if person['given'] else person['family'] for person in people]
    if len(names) > 20:
        return f'{", ".join(names[:19])}, . . . {names[-1]}'
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])}{"," if joined == "&" else ""} {joined} {names[-1]}' if names else ''


def apa(record, words, language):
    preprint = record['arxiv'] and not record['container'] and not record['publisher']
    line, joined = Line(), '&' if language in ('en', 'de') else words['and']
    inside = record['kind'] in WITHIN and bool(record['container'])
    year = f' ({record["year"] or words["nodate"]}). '
    details = [edition(record['edition'], language)] if record['edition'] and not inside else [f'arXiv:{record["arxiv"]}'] if preprint else []
    people = apa_people(record['authors'], joined)
    if not people and record['editors'] and not inside:
        people = f'{apa_people(record["editors"], joined)} ({words["eds" if len(record["editors"]) > 1 else "ed"]})'

    def title(ending):
        line.add(record['title'] if details or ending else closed(record['title']), not inside)
        line.add(f' ({", ".join(details)})' if details else '').add(f' [{ending}]' if ending else '')
        if details or ending:
            line.add('.')

    ending = ', '.join(filter(None, (words['thesis'], record['publisher']))) if record['kind'] == 'thesis' else ''
    if people:
        line.add(f'{closed(people)}{year}')
        title(ending)
    else:
        title(ending)
        line.add(year.rstrip())
    if record['kind'] == 'article' and inside:
        line.add(' ').add(record['container'], True)
        if record['volume']:
            line.add(', ').add(record['volume'], True)
        line.add(f'({record["issue"]})' if record['issue'] and record['volume'] else f', ({record["issue"]})' if record['issue'] else '').add(f', {record["pages"]}' if record['pages'] else '').add('.')
    elif inside:
        editors = [f'{initials(person["given"])} {person["family"]}'.strip() for person in record['editors']]
        named = f'{", ".join(editors[:-1])}{"," if len(editors) > 2 and joined == "&" else ""} {joined} {editors[-1]}' if len(editors) > 1 else ''.join(editors)
        line.add(f' {words["in"]}{":" if language == "pl" else ""} ').add(f'{named} ({words["eds" if len(editors) > 1 else "ed"]}), ' if editors else '').add(record['container'], True)
        more = [edition(record['edition'], language)] if record['edition'] else []
        more += [paged(record['pages'], words)] if record['pages'] else []
        line.add(f' ({", ".join(more)})' if more else '').add('.')
    if record['publisher'] and record['kind'] not in ('article', 'thesis'):
        line.add(f' {closed(record["publisher"])}')
    if preprint:
        line.add(' arXiv.')
    return line.add(f' {link_of(record)}' if link_of(record) else '').runs


def iso(record, words, language):
    line, inside = Line(), record['kind'] in WITHIN and bool(record['container'])

    def people(persons, turned):
        names = [f'{person["family"]} {initials(person["given"])}'.strip() if turned else f'{initials(person["given"])} {person["family"]}'.strip() for person in persons]
        return f'{names[0]} {words["others"]}' if len(names) > 3 else ', '.join(names)

    if record['authors']:
        line.add(f'{people(record["authors"], True)}, ')
    elif record['editors'] and not inside:
        line.add(f'{people(record["editors"], True)} ({words["eds" if len(record["editors"]) > 1 else "ed"]}), ')
    line.add(record['title'], not inside)
    if record['kind'] == 'article' and inside:
        marks = ('„', '”') if language == 'pl' else ('„', '“') if language == 'de' else ('«', '»') if language == 'es' else ('“', '”')
        parts = [f'{marks[0]}{record["container"]}{marks[1]}', record['year'] or words['nodate'], record['volume'] and f'{words["vol"]} {record["volume"]}', record['issue'] and f'{words["no"]} {record["issue"]}']
    else:
        if inside:
            line.add(f', {words["in"].lower()}: ').add(f'{people(record["editors"], False)} ({words["eds" if len(record["editors"]) > 1 else "ed"]}), ' if record['editors'] else '').add(record['container'], True)
        imprint = ': '.join(filter(None, (record['place'], record['publisher'])))
        parts = [record['volume'] and f'{words["vol"]} {record["volume"]}', record['edition'] and edition(record['edition'], language), record['kind'] == 'thesis' and words['thesis'].lower() if language != 'de' else record['kind'] == 'thesis' and words['thesis'], imprint, record['year'] or words['nodate']]
    parts += [record['pages'] and paged(record['pages'], words), record['isbn'] and f'ISBN {record["isbn"]}', link_of(record)]
    line.add(''.join(f', {part}' for part in parts if part))
    return line.add('' if link_of(record) or line.runs[-1][0].endswith('.') else '.').runs


def mla(record, words, language):
    line, inside = Line(), record['kind'] in WITHIN and bool(record['container'])

    def people(persons):
        first = ', '.join(filter(None, (persons[0]['family'], persons[0]['given'])))
        if len(persons) > 2:
            return f'{first}, {words["others"]}'
        return f'{first}{"," if language == "en" else ""} {words["and"]} {persons[1]["given"]} {persons[1]["family"]}'.replace('  ', ' ') if len(persons) == 2 else first

    if record['authors']:
        line.add(f'{closed(people(record["authors"]))} ')
    elif record['editors'] and not inside:
        line.add(f'{people(record["editors"])}, {closed(words["eds" if len(record["editors"]) > 1 else "ed"].lower())} ')
    if inside:
        marks = ('„', '”') if language == 'pl' else ('„', '“') if language == 'de' else ('“', '”')
        line.add(f'{marks[0]}{closed(record["title"])}{marks[1]} ').add(record['container'], True)
        editors = [f'{person["given"]} {person["family"]}'.strip() for person in record['editors']]
        named = f'{editors[0]} {words["others"]}' if len(editors) > 2 else f' {words["and"]} '.join(editors)
        parts = [editors and f'{words["edited"]} {named}']
    else:
        line.add(record['title'], True)
        parts = []
    parts += [record['edition'] and edition(record['edition'], language), record['volume'] and f'{words["vol"]} {record["volume"]}', record['issue'] and f'{words["no"]} {record["issue"]}',
              record['publisher'] if record['kind'] != 'article' else '', record['year'], record['pages'] and paged(record['pages'], words), record['kind'] == 'thesis' and words['thesis'], link_of(record)]
    if record['kind'] == 'thesis' and not inside:
        line.add(f'. {record["year"]}' if record['year'] else '')
        parts = [record['publisher'], words['thesis'], link_of(record)]
    parts = [part for part in parts if part]
    if inside or not parts:
        line.add(''.join(f', {part}' for part in parts))
    else:
        line.add(f'. {parts[0][0].upper() + parts[0][1:] if not parts[0].startswith("http") else parts[0]}').add(''.join(f', {part}' for part in parts[1:]))
    said = ''.join(text for text, _slanted in line.runs)
    return line.add('' if said[-1:] == '.' else '.').runs


def ieee(record, words, language):
    line, inside = Line(), record['kind'] in WITHIN and bool(record['container'])

    def people(persons):
        names = [f'{initials(person["given"])} {person["family"]}'.strip() for person in persons]
        if len(names) > 6:
            return f'{names[0]} {words["others"]}'
        return f' {words["and"]} '.join(names) if len(names) < 3 else f'{", ".join(names[:-1])}{"," if language == "en" else ""} {words["and"]} {names[-1]}'

    editors = f'{people(record["editors"])}, {words["eds" if len(record["editors"]) > 1 else "ed"]}' if record['editors'] else ''
    if record['authors']:
        line.add(f'{people(record["authors"])}, ')
    elif editors and not inside:
        line.add(f'{editors}, ')
    imprint = ': '.join(filter(None, (record['place'], record['publisher'])))
    if inside:
        line.add(f'“{record["title"]}{"" if record["title"][-1:] in "?!" else ","}” ').add('' if record['kind'] == 'article' else f'{words["in"].lower() if language != "de" else words["in"]} ').add(record['container'], True)
        parts = [record['edition'] and edition(record['edition'], language), record['kind'] != 'article' and editors, record['volume'] and f'{words["vol"]} {record["volume"]}', record['issue'] and f'{words["no"]} {record["issue"]}']
        parts += [imprint if record['kind'] != 'article' else '', *((record['pages'] and paged(record['pages'], words), record['year']) if record['kind'] == 'article' else (record['year'], record['pages'] and paged(record['pages'], words)))]
    elif record['kind'] == 'thesis':
        line.add(f'“{record["title"]}{"" if record["title"][-1:] in "?!" else ","}” {words["thesis"]}')
        parts = [record['publisher'], record['place'], record['year']]
    else:
        line.add(record['title'], True)
        parts = [record['edition'] and edition(record['edition'], language), imprint, record['year']]
    parts += [f'doi: {record["doi"]}' if record['doi'] else f'arXiv:{record["arxiv"]}' if record['arxiv'] else record['url']]
    line.add(''.join(f', {part}' for part in parts if part))
    said = ''.join(text for text, _slanted in line.runs)
    return line.add('' if said[-1:] == '.' or said.endswith(record['url']) and record['url'] and not record['doi'] and not record['arxiv'] else '.').runs


WRITERS = {'apa': apa, 'iso': iso, 'mla': mla, 'ieee': ieee}


def alphabetic(text):
    text = text.casefold()
    return [ALPHABET.get(letter, ALPHABET.get(plain_word(letter)[:1], -1)) for letter in text if letter.isalnum() or letter == ' ']


def order_of(entry):
    record = entry['record']
    people = record['authors'] or record['editors']
    named = [f'{person["family"]} {person["given"]}' for person in people] or [re.sub(r'^(?:the|an?|der|die|das|el|la|los|las)\s+', '', record['title'], flags=re.I)]
    return [alphabetic(name) for name in named], record['year'], alphabetic(record['title'])


def usable(entry):
    return bool(entry['record']['title'].strip())


def listed_entries(entries, style):
    chosen = [entry for entry in entries if entry['chosen'] and usable(entry)]
    return chosen if style == 'ieee' else sorted(chosen, key=order_of)


def lines_of(entries, style, language):
    ordered = listed_entries(entries, style)
    made = {entry['id']: WRITERS[style](entry['record'], WORDS[language], language) for entry in ordered}
    if style == 'apa':
        lettered(ordered, made)
    return [{'id': entry['id'], 'runs': ([[f'[{number}] ', False]] if style == 'ieee' else []) + made[entry['id']]} for number, entry in enumerate(ordered, 1)]


def lettered(ordered, made):
    groups = {}
    for entry in ordered:
        record = entry['record']
        if record['year'] and record['authors']:
            groups.setdefault((tuple((person['family'], person['given']) for person in record['authors']), record['year']), []).append(entry)
    for (_people, year), entries in groups.items():
        for letter, entry in zip('abcdefghijklmnopqrstuvwxyz', entries if len(entries) > 1 else ()):
            run = made[entry['id']][0]
            run[0] = run[0].replace(f'({year})', f'({year}{letter})', 1)


def same_work(first, second):
    if first['doi'] and second['doi']:
        return first['doi'].lower() == second['doi'].lower()
    title = letters_of(first['title'])[0]
    return bool(title) and title == letters_of(second['title'])[0] and (not first['year'] or not second['year'] or first['year'] == second['year'])


def keys_of(entries):
    used, made = set(), []
    for entry in entries:
        record = entry['record']
        people = record['authors'] or record['editors']
        words = [word for word in re.findall(r'[a-z]+', plain_word(record['title'])) if len(word) > 3]
        base = re.sub(r'[^a-z0-9]', '', plain_word(people[0]['family']) if people else '') + record['year'] + (words[0] if words else '')
        base = base or 'source'
        key = next(name for name in (base, *(f'{base}{number}' for number in range(2, len(entries) + 2))) if name not in used)
        used.add(key)
        made.append(key)
    return made


def tex(text):
    return ''.join(TEX.get(letter, letter) for letter in text)


def bibtex(entries):
    blocks = []
    for key, entry in zip(keys_of(entries), entries):
        record, kind = entry['record'], entry['record']['kind']
        named = {name: ' and '.join(', '.join(filter(None, (tex(person['family']), tex(person['given'])))) if person['given'] else f'{{{tex(person["family"])}}}' for person in record[name]) for name in ('authors', 'editors')}
        house = {'thesis': 'school', 'report': 'institution'}.get(kind, 'publisher')
        fields = {
            'author': named['authors'], 'editor': named['editors'], 'title': f'{{{tex(record["title"])}}}', 'journal' if kind == 'article' else 'booktitle': tex(record['container']), house: tex(record['publisher']),
            'address': tex(record['place']), 'edition': record['edition'], 'year': record['year'], 'volume': record['volume'], 'number': record['issue'], 'pages': record['pages'].replace('–', '--'),
            'doi': record['doi'], 'isbn': record['isbn'], 'eprint': record['arxiv'], 'archiveprefix': 'arXiv' if record['arxiv'] else '', 'url': record['url'],
        }
        blocks.append(f'@{BIB_KINDS[kind]}{{{key},\n' + ',\n'.join(f'  {name} = {{{value}}}' for name, value in fields.items() if value) + '\n}\n')
    return '\n'.join(blocks)


def ris(entries):
    lines = []
    for entry in entries:
        record = entry['record']
        first, _dash, last = record['pages'].partition('–')
        pairs = [('TY', RIS_KINDS[record['kind']])]
        pairs += [(tag, ', '.join(filter(None, (person['family'], person['given'])))) for tag, name in (('AU', 'authors'), ('ED', 'editors')) for person in record[name]]
        pairs += [('TI', record['title']), ('JO' if record['kind'] == 'article' else 'T2', record['container']), ('PB', record['publisher']), ('CY', record['place']), ('ET', record['edition']), ('PY', record['year']),
                  ('VL', record['volume']), ('IS', record['issue']), ('SP', first), ('EP', last), ('DO', record['doi']), ('SN', record['isbn']), ('UR', record['url'] or (link_of(record) if record['arxiv'] else ''))]
        lines += [f'{tag}  - {value}' for tag, value in pairs if value] + ['ER  - ', '']
    return '\r\n'.join(lines)


def write_docx(entries, style, language, target):
    from docx import Document
    from docx.shared import Cm, Pt
    document = Document()
    document.styles['Normal'].font.name, document.styles['Normal'].font.size = 'Times New Roman', Pt(12)
    document.add_heading(WORDS[language]['title'], 1)
    for line in lines_of(entries, style, language):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.left_indent, paragraph.paragraph_format.first_line_indent, paragraph.paragraph_format.space_after = Cm(1.27), Cm(-1.27), Pt(6)
        for text, slanted in line['runs']:
            paragraph.add_run(text).italic = slanted or None
    document.save(target)


def write_file(entries, file_format, style, language, target):
    if file_format == 'docx':
        return write_docx(entries, style, language, target)
    with open(target, 'w', encoding='utf-8', newline='') as handle:
        handle.write((bibtex if file_format == 'bib' else ris)(listed_entries(entries, style)))
