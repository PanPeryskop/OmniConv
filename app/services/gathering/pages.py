import os
import re

from ..formulas.signs import LOWERED, RAISED
from .sheet_print import clock, place_mark

LABELS = {
    'en': {'refs': 'References', 'check': 'Worth checking', 'partial': 'The list may be incomplete.', 'nothing': 'Nothing to check was found.', 'page': 'p.', 'files': 'Files', 'missing': 'Words that are in none of the files', 'plain': 'Quotes from your files, without a written text.',
           'gaps': 'To add to the notes', 'complete': 'Nothing is missing from the notes.', 'partly': 'Only partly in the notes', 'noted': 'In the notes', 'lacking': 'Not there', 'against': 'Different in the notes', 'rough': 'Made without the language model. Only rough: sentences that share almost no words with the notes.', 'drawing': 'formula or drawing, see the source'},
    'pl': {'refs': 'Bibliografia', 'check': 'Warto sprawdzić', 'partial': 'Lista może być niepełna.', 'nothing': 'Nie znaleziono niczego do sprawdzenia.', 'page': 's.', 'files': 'Pliki', 'missing': 'Słowa, których nie ma w żadnym pliku', 'plain': 'Cytaty z Twoich plików, bez napisanego tekstu.',
           'gaps': 'Do dopisania', 'complete': 'Nie znaleziono braków w notatkach.', 'partly': 'Zapisane częściowo', 'noted': 'W notatkach', 'lacking': 'Nie ma tam', 'against': 'W notatkach jest inaczej', 'rough': 'Wersja zgrubna, bez modelu językowego: zdania, które nie mają prawie żadnych wspólnych słów z notatkami.', 'drawing': 'wzór lub rysunek, zobacz w źródle'},
    'de': {'refs': 'Literaturverzeichnis', 'check': 'Zu prüfen', 'partial': 'Die Liste kann unvollständig sein.', 'nothing': 'Es wurde nichts zu prüfen gefunden.', 'page': 'S.', 'files': 'Dateien', 'missing': 'Wörter, die in keiner Datei stehen', 'plain': 'Zitate aus deinen Dateien, ohne geschriebenen Text.',
           'gaps': 'Zu ergänzen', 'complete': 'In den Notizen wurden keine Lücken gefunden.', 'partly': 'Nur teilweise notiert', 'noted': 'In den Notizen', 'lacking': 'Fehlt dort', 'against': 'In den Notizen steht es anders', 'rough': 'Grobe Fassung ohne Sprachmodell: Sätze, die fast keine Wörter mit den Notizen gemeinsam haben.', 'drawing': 'Formel oder Zeichnung, siehe Quelle'},
    'es': {'refs': 'Referencias', 'check': 'Conviene comprobar', 'partial': 'La lista puede estar incompleta.', 'nothing': 'No se encontró nada que comprobar.', 'page': 'pág.', 'files': 'Archivos', 'missing': 'Palabras que no están en ningún archivo', 'plain': 'Citas de tus archivos, sin texto escrito.',
           'gaps': 'Para añadir a los apuntes', 'complete': 'No se encontraron huecos en los apuntes.', 'partly': 'Escrito solo en parte', 'noted': 'En los apuntes', 'lacking': 'No está ahí', 'against': 'En los apuntes es distinto', 'rough': 'Versión aproximada, sin el modelo de lenguaje: frases casi sin palabras en común con los apuntes.', 'drawing': 'fórmula o dibujo, mira la fuente'},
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


def gaps_text(body, title, labels):
    left = {status: [fact for fact in body['facts'] if fact['status'] == status and not fact['done']] for status in ('missing', 'partly')}

    def said(fact):
        places = '; '.join(dict.fromkeys(where(source['place'], labels) for source in fact['sources']))
        return f'{labels["drawing"] if "picture" in fact else escaped(shown(fact))} *({places})*'

    lines = [f'# {labels["gaps"]}: {escaped(title)}' if title else f'# {labels["gaps"]}', *([labels['rough']] if body['unwritten'] else [])]
    lines += ['\n'.join(f'- {said(fact)}' for fact in left['missing'])] if left['missing'] else [] if left['partly'] or body['pairs'] or body['unwritten'] else [labels['complete']]
    if left['partly']:
        lines += [f'## {labels["partly"]}']
        lines += ['\n'.join(f'- {said(fact)} {labels["noted"]}: {escaped(shown(fact["note"]))}' + (f' {labels["lacking"]}: {escaped(fact["lacking"])}' if fact['lacking'] else '') for fact in left['partly'])]
    if body['pairs']:
        lines += [f'## {labels["against"]}']
        lines += [f'- {" ↔ ".join(f"{escaped(shown(side))} *({where(side["place"], labels)})*" for side in pair["sides"])}' for pair in body['pairs']]
    return '\n\n'.join(lines) + '\n'


WRITERS = {'check': check_text, 'topic': topic_text, 'gaps': gaps_text}


def write_file(study, file_format, target, language):
    from ..document import DocumentConverter
    draft = f'{target}.md'
    with open(draft, 'w', encoding='utf-8') as handle:
        handle.write(WRITERS[study['kind']](study['body'], study['title'], LABELS[language]))
    try:
        DocumentConverter().convert(draft, target, file_format, {'title': study['title']})
    finally:
        os.remove(draft)
