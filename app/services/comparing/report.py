import io
import os
import tempfile


from PIL import Image, ImageChops, ImageDraw

from ..anki_view import render_page
from ..pages.model import Block, Document, Page, Span
from ..pages.store import DocumentStore
from ..pages.text import as_html
from ..pages.write_docx import write_docx
from ..story_pdf import write_pdf
from .rules import IMPORTANT, LAYOUT, MISREAD, WORDS

FORMATS = ('docx', 'pdf')
SIZE = (595, 842)
MARGIN = 54
SHOWN = 1000
CROPS = 100
LONG = 400
COLORS = {'left': (255, 205, 200), 'right': (190, 240, 200)}
NAMES = {'en': 'changes', 'pl': 'zmiany', 'de': 'Aenderungen', 'es': 'cambios'}
TEXTS = {
    'en': {
        'title': 'What changed', 'old': 'Older version: {}', 'new': 'Newer version: {}', IMPORTANT: 'Important changes ({})', MISREAD: 'Maybe a reading mistake ({})', WORDS: 'Changed words ({})', LAYOUT: 'Only layout ({})',
        'unsure': 'The scan was hard to read in places. Check these places yourself.',
        'none': 'No changes were found in numbers, dates and terms. Check the list of words too.', 'same': 'No differences in the text were found.', 'misread_about': 'The scan was read unclearly here. Compare the pictures yourself.',
        'added': 'Added', 'removed': 'Removed', 'changed': 'Changed', 'moved': 'Moved', 'numbering': 'New numbering', 'spacing': 'Other spaces', 'picture_added': 'New pictures', 'picture_removed': 'Removed pictures',
        'page': 'page {}', 'crop': 'Older version, page {}', 'crop_new': 'Newer version, page {}', 'more': 'And {} more. You can see all of them in the app.',
    },
    'pl': {
        'title': 'Co się zmieniło', 'old': 'Starsza wersja: {}', 'new': 'Nowsza wersja: {}', IMPORTANT: 'Ważne zmiany ({})', MISREAD: 'Może to błąd odczytu ({})', WORDS: 'Zmienione słowa ({})', LAYOUT: 'Tylko układ ({})',
        'unsure': 'Skan był miejscami niewyraźny. Sprawdź te miejsca samodzielnie.',
        'none': 'Nie znaleziono zmian w liczbach, datach i warunkach. Sprawdź też listę słów.', 'same': 'Nie znaleziono różnic w tekście.', 'misread_about': 'Skan był tu niewyraźny. Porównaj obrazki samodzielnie.',
        'added': 'Dodano', 'removed': 'Usunięto', 'changed': 'Zmieniono', 'moved': 'Przeniesiono', 'numbering': 'Nowa numeracja', 'spacing': 'Inne odstępy', 'picture_added': 'Nowe obrazki', 'picture_removed': 'Usunięte obrazki',
        'page': 'strona {}', 'crop': 'Starsza wersja, strona {}', 'crop_new': 'Nowsza wersja, strona {}', 'more': 'I jeszcze {}. Wszystkie zobaczysz w aplikacji.',
    },
    'de': {
        'title': 'Was sich geändert hat', 'old': 'Ältere Version: {}', 'new': 'Neuere Version: {}', IMPORTANT: 'Wichtige Änderungen ({})', MISREAD: 'Vielleicht ein Lesefehler ({})', WORDS: 'Geänderte Wörter ({})', LAYOUT: 'Nur Layout ({})',
        'unsure': 'Der Scan war stellenweise schwer lesbar. Prüfe diese Stellen selbst.',
        'none': 'Keine Änderungen bei Zahlen, Daten und Bedingungen gefunden. Prüfe auch die Liste der Wörter.', 'same': 'Keine Unterschiede im Text gefunden.', 'misread_about': 'Der Scan war hier undeutlich. Vergleiche die Bilder selbst.',
        'added': 'Hinzugefügt', 'removed': 'Entfernt', 'changed': 'Geändert', 'moved': 'Verschoben', 'numbering': 'Neue Nummerierung', 'spacing': 'Andere Abstände', 'picture_added': 'Neue Bilder', 'picture_removed': 'Entfernte Bilder',
        'page': 'Seite {}', 'crop': 'Ältere Version, Seite {}', 'crop_new': 'Neuere Version, Seite {}', 'more': 'Und {} weitere. Alle siehst du in der App.',
    },
    'es': {
        'title': 'Qué ha cambiado', 'old': 'Versión antigua: {}', 'new': 'Versión nueva: {}', IMPORTANT: 'Cambios importantes ({})', MISREAD: 'Quizá un error de lectura ({})', WORDS: 'Palabras cambiadas ({})', LAYOUT: 'Solo diseño ({})',
        'unsure': 'El escaneo no se leía bien en algunas partes. Revisa tú esos lugares.',
        'none': 'No se han encontrado cambios en números, fechas y condiciones. Revisa también la lista de palabras.', 'same': 'No se han encontrado diferencias en el texto.', 'misread_about': 'El escaneo no se leía bien aquí. Compara tú las imágenes.',
        'added': 'Añadido', 'removed': 'Quitado', 'changed': 'Cambiado', 'moved': 'Movido', 'numbering': 'Nueva numeración', 'spacing': 'Otros espacios', 'picture_added': 'Imágenes nuevas', 'picture_removed': 'Imágenes quitadas',
        'page': 'página {}', 'crop': 'Versión antigua, página {}', 'crop_new': 'Versión nueva, página {}', 'more': 'Y {} más. Puedes verlos todos en la aplicación.',
    },
}


def file_name(result, language, extension):
    stem = os.path.splitext(result['right']['name'])[0]
    return f'{stem}_{NAMES.get(language, NAMES["en"])}.{extension}'


def shortened(text):
    return f'{text[:LONG].rstrip()}…' if len(text) > LONG else text


def marked_crop(path, crop, places, side):
    data = render_page(path, crop['page'], 1100, crop=crop['box'])
    x0, y0, x1, y1 = crop['box']
    with Image.open(io.BytesIO(data)) as found:
        picture = found.convert('RGB')
    layer = Image.new('RGB', picture.size, 'white')
    draw = ImageDraw.Draw(layer)
    for place in places:
        if place['page'] == crop['page']:
            left, top, right, bottom = place['box']
            box = [(left - x0) / (x1 - x0) * picture.width, (top - y0) / (y1 - y0) * picture.height, (right - x0) / (x1 - x0) * picture.width, (bottom - y0) / (y1 - y0) * picture.height]
            if box[2] > box[0] and box[3] > box[1]:
                draw.rectangle(box, fill=COLORS[side])
    kept = io.BytesIO()
    ImageChops.multiply(picture, layer).save(kept, 'JPEG', quality=85)
    return kept.getvalue()


class Report:
    def __init__(self, result, files, language, folder):
        self.result, self.files, self.texts, self.store = result, files, TEXTS.get(language, TEXTS['en']), DocumentStore(folder)
        self.blocks, self.crops = [], 0

    def add(self, kind, *spans, **more):
        self.blocks.append(Block(f'b{len(self.blocks)}', kind, spans=[span if isinstance(span, Span) else Span(span) for span in spans], box=(MARGIN, MARGIN, SIZE[0] - MARGIN, MARGIN + 10), **more))

    def build(self):
        texts, changes = self.texts, self.result['changes']
        self.add('title', texts['title'], level=1, size=20)
        self.add('paragraph', texts['old'].format(self.result['left']['name']))
        self.add('paragraph', texts['new'].format(self.result['right']['name']))
        unread = any(note['code'] == 'note_compare_empty' for note in self.result.get('notes', ()))
        if not changes:
            self.add('paragraph', texts['same'])
        if self.result['groups'][MISREAD] or unread:
            self.add('paragraph', Span(texts['unsure'], bold=True))
        elif changes and not self.result['groups'][IMPORTANT]:
            self.add('paragraph', Span(texts['none'], bold=True))
        for group in (IMPORTANT, MISREAD, WORDS, LAYOUT):
            items = sorted((item for item in changes if item['group'] == group), key=lambda item: group == MISREAD and not item['reasons'])
            if not items:
                continue
            self.add('heading', texts[group].format(self.result['groups'][group]), level=2, size=15)
            if group == MISREAD:
                self.add('paragraph', texts['misread_about'])
            for number, item in enumerate(items[:SHOWN], 1):
                self.item(number, item, group in (IMPORTANT, MISREAD))
            if self.result['groups'][group] > SHOWN or len(items) < self.result['groups'][group]:
                self.add('paragraph', texts['more'].format(self.result['groups'][group] - min(SHOWN, len(items))))
        return Document([Page(1, *SIZE, blocks=self.blocks)])

    def item(self, number, item, crops):
        texts, kind = self.texts, item['kind']
        place = (item['right'] or item['left'] or [item['right_at']])[0]
        before, after = shortened(item['before']), shortened(item['after'])
        value = f'{before} → {after}' if kind not in ('moved',) and before and after else after or before
        spans = [Span(f'{number}. {texts[kind]}', bold=True)]
        spans += [Span(f': {item["count"]}')] if item.get('count') else [Span(': '), Span(value, bold=crops)]
        self.add('paragraph', *spans, Span(f' ({", ".join(filter(None, (item.get("times") and f"×{item["times"]}", item["cell"], texts["page"].format(place["page"] + 1))))})'))
        if item.get('about'):
            self.add('paragraph', item['about'])
        elif crops and item['context']:
            self.add('paragraph', Span(' '.join(filter(None, ('…', item['context'], after or before, item['following'], '…'))), italic=True))
        if crops and self.crops < CROPS:
            for side, name in (('left', 'crop'), ('right', 'crop_new')):
                self.crop(item, side, texts[name])

    def crop(self, item, side, title):
        crop = item[f'{side}_crop']
        if not crop:
            return
        self.crops += 1
        name = self.store.add_picture(f'c{self.crops}.jpg', marked_crop(self.files[side]['path'], crop, item[side], side))
        self.add('caption', title.format(crop['page'] + 1), size=9)
        self.add('picture', picture=name)


def make(result, files, language, target):
    with tempfile.TemporaryDirectory(dir=os.path.dirname(target), ignore_cleanup_errors=True) as folder:
        report = Report(result, files, language, folder)
        document = report.build()
        if target.endswith('.pdf'):
            body = as_html(document, report.store)[0].replace('<img alt=""', f'<img alt="" width="{SIZE[0] - 2 * MARGIN}"')
            write_pdf(body, target)
        else:
            write_docx(document, report.store, target)
    return target


