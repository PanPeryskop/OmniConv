import csv
import hashlib
import html
import re

from .anki_cards import CARD_TYPES, CLOZE_RE, letters, plain_cloze
from .anki_source import AnkiError

FORMATS = ('apkg', 'csv')
MAX_CARDS = 1000
MAX_FIELD = 10000
MAX_NAME = 100
DEFAULT_DECK = 'OmniConv'
BASIC_MODEL_ID = 1607392811
CLOZE_MODEL_ID = 1607392812
PAGE_LABELS = {'en': 'p.', 'pl': 's.', 'de': 'S.'}
SOURCE_HTML = '{{#Source}}<div class="source">{{Source}}</div>{{/Source}}'
CARD_CSS = (
    '.card { font-family: arial; font-size: 20px; line-height: 1.5; text-align: center; color: black; background-color: white; }\n'
    '.nightMode.card { color: #eee; background-color: #2c2c2c; }\n'
    '.cloze { font-weight: bold; color: #2563eb; }\n'
    '.nightMode .cloze { color: #7cb3ff; }\n'
    '.source { margin-top: 24px; font-size: 13px; opacity: 0.6; }'
)


def deck_title(name):
    name = re.sub(r'[\x00-\x1f\x7f]+', ' ', name if isinstance(name, str) else '').strip()
    return name[:MAX_NAME].strip() or DEFAULT_DECK


def valid_cloze(text):
    rest = CLOZE_RE.sub('', text)
    return bool(CLOZE_RE.search(text)) and '{{c' not in rest and all(int(m[1]) > 0 and m[2].strip() for m in CLOZE_RE.finditer(text))


def checked_card(card):
    if not isinstance(card, dict) or card.get('type') not in CARD_TYPES:
        return None
    names = ('text',) if card['type'] == 'cloze' else ('front', 'back')
    fields = {name: card[name].strip() for name in names if isinstance(card.get(name), str)}
    if len(fields) != len(names) or any(not value or len(value) > MAX_FIELD for value in fields.values()):
        return None
    if card['type'] == 'cloze' and not (valid_cloze(fields['text']) and letters(plain_cloze(fields['text']))):
        return None
    source = card.get('source') if isinstance(card.get('source'), dict) else {}
    page = source.get('page')
    return {
        'type': card['type'], **fields,
        'source': {
            'file': str(source.get('file') or '')[:300],
            'chapter': str(source.get('chapter') or '').strip()[:MAX_NAME],
            'page': page if isinstance(page, int) and not isinstance(page, bool) and page > 0 else None,
        },
    }


def checked_cards(cards):
    if not isinstance(cards, list) or not cards:
        raise AnkiError('err_anki_nothing_to_export', 'There are no cards to export')
    if len(cards) > MAX_CARDS:
        raise AnkiError('err_anki_too_many', 'Too many cards', max=MAX_CARDS)
    checked = [checked_card(card) for card in cards]
    invalid = [index for index, card in enumerate(checked) if card is None]
    if invalid:
        raise AnkiError('err_anki_card_invalid', 'Some cards are incomplete', count=len(invalid), indexes=invalid)
    return checked


def source_label(source, language='en'):
    if source['file'] and source['page']:
        return f'{source["file"]}, {PAGE_LABELS.get(language, PAGE_LABELS["en"])} {source["page"]}'
    return source['file']


def as_html(text):
    return html.escape(text, quote=False).replace('\r\n', '\n').replace('\n', '<br>')


def build_models():
    import genanki
    basic = genanki.Model(
        BASIC_MODEL_ID, 'OmniConv Basic', css=CARD_CSS,
        fields=[{'name': 'Front'}, {'name': 'Back'}, {'name': 'Source'}],
        templates=[{'name': 'Card 1', 'qfmt': '{{Front}}', 'afmt': '{{FrontSide}}<hr id="answer">{{Back}}' + SOURCE_HTML}],
    )
    cloze = genanki.Model(
        CLOZE_MODEL_ID, 'OmniConv Cloze', css=CARD_CSS, model_type=genanki.Model.CLOZE,
        fields=[{'name': 'Text'}, {'name': 'Source'}],
        templates=[{'name': 'Cloze', 'qfmt': '{{cloze:Text}}', 'afmt': '{{cloze:Text}}' + SOURCE_HTML}],
    )
    return {'basic': basic, 'cloze': cloze}


def deck_id(title):
    return (1 << 30) + int.from_bytes(hashlib.sha256(title.encode()).digest()[:4], 'big') % (1 << 30)


def card_values(card):
    return [card['text']] if card['type'] == 'cloze' else [card['front'], card['back']]


def chapter_deck(title, card, by_chapter):
    chapter = re.sub(r':{2,}', ':', deck_title(card['source']['chapter'])) if by_chapter and card['source']['chapter'] else ''
    return f'{title}::{chapter}' if chapter else title


def write_apkg(path, title, cards, language='en', by_chapter=False):
    import genanki
    models = build_models()
    decks = {}
    for card in cards:
        values, name = card_values(card), chapter_deck(title, card, by_chapter)
        deck = decks.setdefault(name, genanki.Deck(deck_id(name), name))
        deck.add_note(genanki.Note(
            model=models[card['type']],
            fields=[as_html(value) for value in values + [source_label(card['source'], language)]],
            guid=genanki.guid_for(title, card['type'], *values),
        ))
    genanki.Package(list(decks.values())).write_to_file(path)


def write_csv(path, title, cards, language='en', by_chapter=False):
    if len({card['type'] for card in cards}) > 1:
        raise AnkiError('err_anki_mixed_csv', 'CSV needs cards of one type')
    columns = ['Text', 'Source'] if cards[0]['type'] == 'cloze' else ['Front', 'Back', 'Source']
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(f'#separator:Comma\n#html:false\n#columns:{",".join(columns)}\n')
        writer = csv.writer(handle)
        for card in cards:
            writer.writerow(card_values(card) + [source_label(card['source'], language)])


WRITERS = {'apkg': write_apkg, 'csv': write_csv}
