import os
import re

from .sheet_print import clock

LABELS = {
    'en': {'check': 'Worth checking', 'partial': 'The list may be incomplete.', 'nothing': 'Nothing to check was found.', 'page': 'p.', 'files': 'Files', 'missing': 'Words that are in none of the files', 'plain': 'Quotes from your files, without a written text.'},
    'pl': {'check': 'Warto sprawdzić', 'partial': 'Lista może być niepełna.', 'nothing': 'Nie znaleziono niczego do sprawdzenia.', 'page': 's.', 'files': 'Pliki', 'missing': 'Słowa, których nie ma w żadnym pliku', 'plain': 'Cytaty z Twoich plików, bez napisanego tekstu.'},
    'de': {'check': 'Zu prüfen', 'partial': 'Die Liste kann unvollständig sein.', 'nothing': 'Es wurde nichts zu prüfen gefunden.', 'page': 'S.', 'files': 'Dateien', 'missing': 'Wörter, die in keiner Datei stehen', 'plain': 'Zitate aus deinen Dateien, ohne geschriebenen Text.'},
    'es': {'check': 'Conviene comprobar', 'partial': 'La lista puede estar incompleta.', 'nothing': 'No se encontró nada que comprobar.', 'page': 'pág.', 'files': 'Archivos', 'missing': 'Palabras que no están en ningún archivo', 'plain': 'Citas de tus archivos, sin texto escrito.'},
}
SPECIAL_RE = re.compile(r'([\\`*_{}\[\]<>#|~$])')


def escaped(text):
    text = SPECIAL_RE.sub(r'\\\1', ' '.join(text.split()))
    return re.sub(r'^(\d+)([.)])', r'\1\\\2', re.sub(r'^([-+=])', r'\\\1', text))


def where(place, labels):
    details = [place['file'], *([clock(place['time'])] if place.get('time') is not None else [f'{labels["page"]} {place["page"]}'] if place.get('page') else [])]
    return escaped(', '.join(details))


def check_text(body, title, labels):
    lines = [f'# {labels["check"]}: {escaped(title)}' if title else f'# {labels["check"]}', labels['partial'] if body['pairs'] else labels['nothing']]
    for number, pair in enumerate(body['pairs'], 1):
        lines += [f'## {number}. {" / ".join(escaped(side["value"]) for side in pair["sides"])}']
        lines += ['\n'.join(f'- {escaped(side["text"])} *({where(side["place"], labels)})*' for side in pair['sides'])]
    return '\n\n'.join(lines) + '\n'


WRITERS = {'check': check_text}


def write_file(study, file_format, target, language):
    from ..document import DocumentConverter
    draft = f'{target}.md'
    with open(draft, 'w', encoding='utf-8') as handle:
        handle.write(WRITERS[study['kind']](study['body'], study['title'], LABELS[language]))
    try:
        DocumentConverter().convert(draft, target, file_format, {'title': study['title']})
    finally:
        os.remove(draft)
