import csv
import hashlib
import html
import itertools
import json
import re
import sqlite3
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path

from .anki_prompts import CARD_TYPES
from .anki_source import letters
from .anki_text import CLOZE_RE, plain_cloze
from .anki_occlusion import checked_boxes, occlusion_text
from ..utils.exceptions import CodedError
from .card_text import card_html, plain_html, safe_gaps, with_mathjax
from .speech import short_clock

FORMATS = ('apkg', 'csv')
MAX_CARDS = 3000
MAX_FIELD = 10000
MAX_NAME = 100
MAX_ADDRESS = 2000
ADDRESS_RE = re.compile(r'https?://[^\s"<>]+', re.IGNORECASE)
DEFAULT_DECK = 'OmniConv'
BASIC_MODEL_ID = 1607392811
CLOZE_MODEL_ID = 1607392812
OCCLUSION_MODEL_ID = 1607392813
OCCLUSION_KIND = 6
OCCLUSION_FIELDS = ('Occlusion', 'Image', 'Header', 'Back Extra', 'Comments')
PAGE_LABELS = {'en': 'p.', 'pl': 's.', 'de': 'S.', 'es': 'pág.'}
TAG_LABELS = {
    'en': {'chapter': 'chapter', 'page': 'page', 'weight': 'weight', 'visual': 'from_image'},
    'pl': {'chapter': 'rozdział', 'page': 'strona', 'weight': 'waga', 'visual': 'z_obrazka'},
    'de': {'chapter': 'Kapitel', 'page': 'Seite', 'weight': 'Gewicht', 'visual': 'aus_Bild'},
    'es': {'chapter': 'capítulo', 'page': 'página', 'weight': 'peso', 'visual': 'de_imagen'},
}
UID_RE = re.compile(r'[0-9A-Za-z_-]{1,64}')
SOURCE_HTML = '{{#Source}}<div class="source">{{Source}}</div>{{/Source}}'
CARD_CSS = (
    '.card { font-family: arial; font-size: 20px; line-height: 1.5; text-align: center; color: black; background-color: white; }\n'
    '.nightMode.card { color: #eee; background-color: #2c2c2c; }\n'
    '.cloze { font-weight: bold; color: #2563eb; }\n'
    '.nightMode .cloze { color: #7cb3ff; }\n'
    '.source { margin-top: 24px; font-size: 13px; opacity: 0.6; }'
)
OCCLUSION_CSS = (
    CARD_CSS + '\n#image-occlusion-canvas { --inactive-shape-color: #ffeba2; --active-shape-color: #ff8e8e; --inactive-shape-border: 1px #212121; '
    '--active-shape-border: 1px #212121; --highlight-shape-color: #ff8e8e00; --highlight-shape-border: 1px #ff8e8e; }'
)
OCCLUSION_FRONT = (
    '{{#Header}}<div>{{Header}}</div>{{/Header}}\n<div style="display: none">{{cloze:Occlusion}}</div>\n<div id="err"></div>\n'
    '<div id="image-occlusion-container">{{Image}}<canvas id="image-occlusion-canvas"></canvas></div>\n'
    '<script>\ntry { anki.imageOcclusion.setup(); } catch (error) { document.getElementById("err").textContent = `Image Occlusion: ${error}`; }\n</script>\n'
)


def deck_title(name):
    name = re.sub(r'[\x00-\x1f\x7f]+', ' ', name if isinstance(name, str) else '').strip()
    return name[:MAX_NAME].strip() or DEFAULT_DECK


def web_address(value):
    address = value.strip() if isinstance(value, str) else ''
    return address if len(address) <= MAX_ADDRESS and ADDRESS_RE.fullmatch(address) else ''


def valid_cloze(text):
    rest = CLOZE_RE.sub('', text)
    return bool(CLOZE_RE.search(text)) and '{{c' not in rest and all(int(m[1]) > 0 and m[2].strip() for m in CLOZE_RE.finditer(text))


def checked_fields(card):
    names = ('text',) if card['type'] == 'cloze' else ('front', 'back')
    fields = {name: card[name].strip() for name in names if isinstance(card.get(name), str)}
    if 'text' in fields:
        fields['text'] = safe_gaps(fields['text'])
    if any(len(value) > MAX_FIELD for value in fields.values()):
        return None
    if card['type'] == 'occlusion':
        boxes = checked_boxes(card.get('boxes'))
        return boxes and {'front': '', 'back': '', **fields, 'boxes': boxes, 'hide_all': card.get('hide_all') is not False}
    return fields if len(fields) == len(names) and all(fields.values()) else None


def checked_card(card):
    if not isinstance(card, dict) or card.get('type') not in (*CARD_TYPES, 'occlusion'):
        return None
    fields = checked_fields(card)
    if not fields:
        return None
    if card['type'] == 'cloze' and not (valid_cloze(fields['text']) and letters(plain_cloze(fields['text']))):
        return None
    source = card.get('source') if isinstance(card.get('source'), dict) else {}
    page, weight, uid, time = source.get('page'), card.get('weight'), card.get('uid'), source.get('time')
    return {
        'type': card['type'], **fields,
        'uid': uid if isinstance(uid, str) and UID_RE.fullmatch(uid) else None,
        'weight': weight if weight in (1, 2, 3) and not isinstance(weight, bool) else None,
        'visual': card.get('visual') is True,
        'image': card['image'] if isinstance(card.get('image'), dict) and isinstance(card['image'].get('data'), bytes) else None,
        'source': {
            'file': str(source.get('file') or '')[:300],
            'chapter': str(source.get('chapter') or '').strip()[:MAX_NAME],
            'page': page if isinstance(page, int) and not isinstance(page, bool) and page > 0 else None,
            **({'time': time} if isinstance(time, int) and not isinstance(time, bool) and time >= 0 else {}),
            'url': web_address(source.get('url')),
        },
    }


def checked_cards(cards, without_images=False):
    if not isinstance(cards, list) or not cards:
        raise CodedError('err_anki_nothing_to_export', 'There are no cards to export')
    if len(cards) > MAX_CARDS:
        raise CodedError('err_anki_too_many', 'Too many cards', max=MAX_CARDS)
    checked = [checked_card(card) for card in cards]
    invalid = [index for index, card in enumerate(checked) if card is None or (card['type'] == 'occlusion' and not card['image'] and not without_images)]
    if invalid:
        raise CodedError('err_anki_card_invalid', 'Some cards are incomplete', count=len(invalid), indexes=invalid)
    return checked


def source_label(source, language='en'):
    if source['file'] and source['page']:
        return f'{source["file"]}, {PAGE_LABELS.get(language, PAGE_LABELS["en"])} {source["page"]}'
    if source['file'] and 'time' in source:
        return f'{source["file"]}, {short_clock(source["time"])}'
    return source['file']


def source_html(source, language):
    label = plain_html(source_label(source, language))
    return f'<a href="{html.escape(source["url"])}">{label or html.escape(source["url"])}</a>' if source['url'] else label


def source_text(source, language):
    return ' '.join(part for part in (source_label(source, language), source['url']) if part)


def card_tags(card, language='en'):
    labels, source = TAG_LABELS.get(language, TAG_LABELS['en']), card['source']
    values = {'chapter': re.sub(r'[\s:"]+', '_', source['chapter']).strip('_'), 'page': source['page'], 'weight': card['weight']}
    return [f'{labels[name]}::{value}' for name, value in values.items() if value] + ([labels['visual']] if card['visual'] else [])


def build_models():
    import genanki
    basic = genanki.Model(
        BASIC_MODEL_ID, 'OmniConv Basic', css=CARD_CSS,
        fields=[{'name': 'Front'}, {'name': 'Back'}, {'name': 'Source'}],
        templates=[{'name': 'Card 1', 'qfmt': '{{Front}}', 'afmt': '{{FrontSide}}<hr id="answer">{{Back}}' + SOURCE_HTML}],
    )

    class OcclusionModel(genanki.Model):
        def to_json(self, timestamp, deck_id):
            return {**super().to_json(timestamp, deck_id), 'originalStockKind': OCCLUSION_KIND}

    occlusion = OcclusionModel(
        OCCLUSION_MODEL_ID, 'OmniConv Image Occlusion', css=OCCLUSION_CSS, model_type=genanki.Model.CLOZE,
        fields=[*({'name': name, 'tag': tag, 'preventDeletion': name != 'Comments'} for tag, name in enumerate(OCCLUSION_FIELDS)), {'name': 'Source'}],
        templates=[{
            'name': 'Image Occlusion', 'qfmt': OCCLUSION_FRONT,
            'afmt': OCCLUSION_FRONT + '<div><button id="toggle">◐</button></div>\n{{#Back Extra}}<div>{{Back Extra}}</div>{{/Back Extra}}' + SOURCE_HTML,
        }],
    )
    cloze = genanki.Model(
        CLOZE_MODEL_ID, 'OmniConv Cloze', css=CARD_CSS, model_type=genanki.Model.CLOZE,
        fields=[{'name': 'Text'}, {'name': 'Source'}],
        templates=[{'name': 'Cloze', 'qfmt': '{{cloze:Text}}', 'afmt': '{{cloze:Text}}' + SOURCE_HTML}],
    )
    return {'basic': basic, 'cloze': cloze, 'occlusion': occlusion}


def deck_id(title):
    return (1 << 30) + int.from_bytes(hashlib.sha256(title.encode()).digest()[:4], 'big') % (1 << 30)


def card_values(card):
    if card['type'] == 'occlusion':
        return [occlusion_text(card['boxes'], card['hide_all']), card['front'], card['back']]
    return [card['text']] if card['type'] == 'cloze' else [card['front'], card['back']]


def chapter_deck(title, card, by_chapter):
    chapter = re.sub(r':{2,}', ':', deck_title(card['source']['chapter'])) if by_chapter and card['source']['chapter'] else ''
    return f'{title}::{chapter}' if chapter else title


def note_ids(title, cards):
    import genanki
    seen, ids = {}, []
    for card in cards:
        base = ('omniconv', card['uid']) if card['uid'] else (title, card['type'], *card_values(card))
        seen[base] = seen.get(base, 0) + 1
        ids.append(genanki.guid_for(*base, *([seen[base]] if seen[base] > 1 else [])))
    return ids


def write_media(folder, card):
    if not card['image']:
        return None
    name = f'omniconv_{hashlib.sha256(card["image"]["data"]).hexdigest()[:20]}.png'
    Path(folder, name).write_bytes(card['image']['data'])
    return name


def write_apkg(path, title, cards, language='en', by_chapter=False):
    with tempfile.TemporaryDirectory() as folder:
        write_package(path, title, cards, language, by_chapter, folder)


def write_package(path, title, cards, language, by_chapter, folder):
    import genanki
    models = build_models()
    decks, media = {}, []
    for card, guid in zip(cards, note_ids(title, cards), strict=True):
        values, name = [card_html(value) for value in card_values(card)], chapter_deck(title, card, by_chapter)
        source, picture = source_html(card['source'], language), write_media(folder, card)
        if picture:
            media.append(str(Path(folder, picture)))
            tag = f'<img src="{picture}">'
            if card['type'] == 'occlusion':
                values = [card_values(card)[0], tag, values[1], values[2], '']
            elif card['type'] == 'basic':
                side = 0 if card['image']['side'] == 'front' else 1
                values[side] += f'<br>{tag}'
            else:
                source = f'{tag}<br>{source}'
        deck = decks.setdefault(name, genanki.Deck(deck_id(name), name))
        deck.add_note(genanki.Note(
            model=models[card['type']],
            fields=[*values, source], guid=guid, tags=card_tags(card, language),
        ))
    package = genanki.Package(list(decks.values()))
    package.media_files = sorted(set(media))
    save_package(package, path, folder)


def save_package(package, path, folder):
    collection, started = Path(folder, 'collection.anki2'), time.time()
    with closing(sqlite3.connect(collection)) as db, db:
        package.write_to_db(db.cursor(), started, itertools.count(int(started * 1000)))
    names = {str(number): file for number, file in enumerate(package.media_files)}
    with zipfile.ZipFile(path, 'w') as archive:
        archive.write(collection, 'collection.anki2')
        archive.writestr('media', json.dumps({number: Path(file).name for number, file in names.items()}))
        for number, file in names.items():
            archive.write(file, number)


def write_csv(path, title, cards, language='en', by_chapter=False):
    if any(card['type'] == 'occlusion' for card in cards):
        raise CodedError('err_anki_occlusion_csv', 'CSV cannot hold cards with covered labels')
    if len({card['type'] for card in cards}) > 1:
        raise CodedError('err_anki_mixed_csv', 'CSV needs cards of one type')
    columns = ['Text', 'Source', 'Tags'] if cards[0]['type'] == 'cloze' else ['Front', 'Back', 'Source', 'Tags']
    rows = [([with_mathjax(value) for value in card_values(card)], source_text(card['source'], language), ' '.join(card_tags(card, language))) for card in cards]
    styled = any(card_html(value) != plain_html(value) for values, _, _ in rows for value in values)
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(f'#separator:Comma\n#html:{str(styled).lower()}\n#columns:{",".join(columns)}\n#tags column:{len(columns)}\n')
        writer = csv.writer(handle)
        for values, source, tags in rows:
            writer.writerow([*map(card_html, values), plain_html(source), tags] if styled else [*values, source, tags])


WRITERS = {'apkg': write_apkg, 'csv': write_csv}
