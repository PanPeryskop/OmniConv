import json
from pathlib import Path

import pymupdf

from app.services import reviews as module
from app.services.job_registry import registry
from app.services.reviews import reviews
from app.utils.client import LOCAL_OWNER

EVIL = '<img src=x onerror="window.hacked=1">'
LINES = ['UMOWA NAJMU LOKALU', 'zawarta 5 marca 2026 r. w Katowicach', '', 'Czynsz: 18 400,00 zl miesiecznie', 'Kaucja: 1 850,00 zl', 'NIP: 634-012-54-42', 'Termin platnosci: 14 dni', 'Strony umowy podpisaly dwa egzemplarze.']


def apply(review, folder):
    path = Path(folder, 'umowa.json')
    path.write_text(json.dumps(review.values(), ensure_ascii=False), encoding='utf-8')
    return str(path), path.name


def paper(folder):
    with pymupdf.open() as doc:
        for number in (1, 2):
            page = doc.new_page()
            for row, line in enumerate(LINES if number == 1 else ['Zalacznik numer 1', 'Rachunek: 12 3456 7890']):
                page.insert_text((72, 100 + row * 34), line, fontsize=20 if not row else 13)
        doc.save(folder / 'umowa.pdf')
        doc[0].get_pixmap(dpi=200, clip=pymupdf.Rect(66, 182, 330, 212)).save(folder / 'crop.png')


def items():
    page = {'file': 'umowa', 'page': 1}
    return [
        {'id': 'title', 'kind': 'text', 'label': 'Tytuł', 'value': 'Umowa najmu lokalu', 'place': page, 'quote': LINES[0]},
        {'id': 'rent', 'kind': 'text', 'label': 'Czynsz', 'group': 'Strona 1', 'value': '18 400,00 zl', 'unsure': True, 'reason': 'readings_differ', 'crop': 'crop',
         'place': {**page, 'box': [118, 188, 200, 206], 'size': [595, 842]}, 'choices': [{'text': '18 400,00 zl', 'source': 'ocr'}, {'text': '18 400,00 zł', 'source': 'model'}]},
        {'id': 'deposit', 'kind': 'text', 'label': 'Kaucja', 'group': 'Strona 1', 'value': '', 'unsure': True, 'reason': 'digits', 'quote': LINES[4], 'place': page, 'choices': ['1 850,00 zł', '1 350,00 zł']},
        {'id': 'tax', 'kind': 'text', 'label': EVIL, 'group': EVIL, 'before': EVIL, 'value': EVIL, 'unsure': True, 'reason': EVIL, 'quote': LINES[5], 'place': page, 'choices': [{'text': EVIL, 'source': EVIL}]},
        {'id': 'term', 'kind': 'text', 'label': 'Termin zapłaty', 'before': '14 dni', 'value': '14 Tage', 'place': page, 'quote': LINES[6]},
        {'id': 'term-note', 'kind': 'text', 'label': 'Dopisek o terminie', 'value': 'licząc od podpisania', 'depends_on': ['term']},
        {'id': 'account', 'kind': 'text', 'label': 'Rachunek', 'value': '12 3456 7890', 'place': {'file': 'umowa', 'page': 2}, 'quote': '12 3456 7890'},
    ]


def install():
    module.register('sample', apply)
    if reviews.read('SELECT id FROM reviews WHERE kind = ?', 'sample'):
        return
    folder = Path(reviews.folder).parent / 'sample'
    folder.mkdir(parents=True, exist_ok=True)
    paper(folder)
    registry.start('sample', LOCAL_OWNER, 'steps', f'umowa {EVIL}.pdf', src='pdf', dst='sample')
    reviews.create(LOCAL_OWNER, 'sample', f'umowa {EVIL}.pdf', items(), {'umowa': (str(folder / 'umowa.pdf'), 'umowa.pdf'), 'crop': (str(folder / 'crop.png'), 'crop.png')}, job_id='sample')
    registry.complete('sample', None)
