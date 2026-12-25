import os
import re

from ..formulas.signs import LOWERED, RAISED
from .sheet_print import clock, place_mark

LABELS = {
    'en': {'check': 'Worth checking', 'partial': 'The list may be incomplete.', 'nothing': 'Nothing to check was found.', 'page': 'p.', 'files': 'Files', 'missing': 'Words that are in none of the files', 'plain': 'Quotes from your files, without a written text.'},
    'pl': {'check': 'Warto sprawdzić', 'partial': 'Lista może być niepełna.', 'nothing': 'Nie znaleziono niczego do sprawdzenia.', 'page': 's.', 'files': 'Pliki', 'missing': 'Słowa, których nie ma w żadnym pliku', 'plain': 'Cytaty z Twoich plików, bez napisanego tekstu.'},
    'de': {'check': 'Zu prüfen', 'partial': 'Die Liste kann unvollständig sein.', 'nothing': 'Es wurde nichts zu prüfen gefunden.', 'page': 'S.', 'files': 'Dateien', 'missing': 'Wörter, die in keiner Datei stehen', 'plain': 'Zitate aus deinen Dateien, ohne geschriebenen Text.'},
    'es': {'check': 'Conviene comprobar', 'partial': 'La lista puede estar incompleta.', 'nothing': 'No se encontró nada que comprobar.', 'page': 'pág.', 'files': 'Archivos', 'missing': 'Palabras que no están en ningún archivo', 'plain': 'Citas de tus archivos, sin texto escrito.'},
}
SPECIAL_RE = re.compile(r'[\\`*_{}\[\]<>#|~$&]|^[-+=]|(?<=^\d)[.)]|(?<=^\d\d)[.)]')


def escaped(text):
    return SPECIAL_RE.sub(lambda found: f'&#{ord(found[0])};', ' '.join(text.split()))


def shown(item):
    if 'pieces' not in item:
        return item['text']
    tables = {'sup': (RAISED, '^'), 'sub': (LOWERED, '_')}

    def level_text(text, level):
        table, sign = tables[level]
        return text.translate(table) if text.isdigit() and text.isascii() else f'{sign}({text})' if len(text) > 1 else f'{sign}{text}'

    return ''.join(level_text(text, level) if level else text for text, level in item['pieces'])


def where(place, labels):
    details = [place['file'], *([clock(place['time'])] if place.get('time') is not None else [f'{labels["page"]} {place["page"]}'] if place.get('page') else [])]
    return escaped(', '.join(details))


def check_text(body, title, labels):
    lines = [f'# {labels["check"]}: {escaped(title)}' if title else f'# {labels["check"]}', labels['partial'] if body['pairs'] else labels['nothing']]
    for number, pair in enumerate(body['pairs'], 1):
        lines += [f'## {number}. {" / ".join(escaped(side["value"]) for side in pair["sides"])}']
        lines += ['\n'.join(f'- {escaped(shown(side))} *({where(side["place"], labels)})*' for side in pair['sides'])]
    return '\n\n'.join(lines) + '\n'


def topic_text(body, title, labels):
    numbers = {name: number for number, name in enumerate(dict.fromkeys(source['place']['file'] for fact in body['facts'] for source in fact['sources']), 1)}

    def marks(facts):
        places = [source['place'] for number in facts for source in body['facts'][number]['sources']]
        return ' '.join(dict.fromkeys(escaped(place_mark(place, numbers, labels)) for place in places))

    lines = [f'# {escaped(title)}', *([labels['plain']] if body['unwritten'] else [])]
    lines += [' '.join(f'{escaped(line["text"])} {marks(line["facts"])}' for line in body['intro'])] if body['intro'] else []
    for section in body['sections']:
        lines += [f'## {escaped(section["title"])}'] if section['title'] else ['---']
        lines += ['\n'.join(f'- {escaped(shown(body["facts"][number]))} {marks([number])}' for number in section['facts'])]
    lines += [f'**{labels["missing"]}:** {escaped(", ".join(body["missing"]))}'] if body['missing'] else []
    lines += [f'## {labels["files"]}', '\n'.join(f'{number}. {escaped(name)}' for name, number in numbers.items())] if numbers else []
    return '\n\n'.join(lines) + '\n'


WRITERS = {'check': check_text, 'topic': topic_text}


def write_file(study, file_format, target, language):
    from ..document import DocumentConverter
    draft = f'{target}.md'
    with open(draft, 'w', encoding='utf-8') as handle:
        handle.write(WRITERS[study['kind']](study['body'], study['title'], LABELS[language]))
    try:
        DocumentConverter().convert(draft, target, file_format, {'title': study['title']})
    finally:
        os.remove(draft)
