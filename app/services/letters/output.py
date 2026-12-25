import re
import uuid
from datetime import UTC, datetime, timedelta

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.shared import Cm, Pt

from ..file_table import ILLEGAL_CHARACTERS_RE

LANGUAGES = ('en', 'pl', 'de', 'es')
REMINDERS = ('-P2DT15H', '-PT15H')
LINE = 74
PURPOSES = {
    'appeal': ('appeal or objection', 'odwołanie lub sprzeciw', 'Widerspruch oder Einspruch', 'recurso u oposición'), 'pay': ('payment', 'zapłata', 'Zahlung', 'pago'), 'supply': ('send the missing things', 'uzupełnienie lub wysłanie dokumentów', 'Unterlagen nachreichen', 'enviar documentos'),
    'reply': ('answer', 'odpowiedź', 'Antwort', 'respuesta'), 'come': ('appointment', 'stawienie się', 'Termin vor Ort', 'cita'),
}
CALENDAR = {
    'title': ('Last day: {what}', 'Ostatni dzień: {what}', 'Letzter Tag: {what}', 'Último día: {what}'), 'case': ('Case: {case}', 'Znak sprawy: {case}', 'Aktenzeichen: {case}', 'Expediente: {case}'),
    'note': ('Counted by a program. Check the date in the letter. This is not legal advice.', 'Policzone przez program. Sprawdź datę w piśmie. To nie porada prawna.', 'Von einem Programm berechnet. Prüfe das Datum im Schreiben. Das ist keine Rechtsberatung.', 'Calculado por un programa. Comprueba la fecha en la carta. No es asesoramiento jurídico.'),
}
WORDS = {
    'pl': {
        'town': '[miejscowość], dnia [data]', 'me': ('[imię i nazwisko]', '[adres]', '[telefon lub e-mail]'), 'about': 'Dotyczy: pismo z dnia {written}, znak {case}', 'got': 'Pismo odebrano dnia {received}.', 'attached': 'Załączniki: [lista albo „brak”]', 'sign': '[podpis]',
        'reason': 'Uzasadnienie: [opisz własnymi słowami, z czym się nie zgadzasz i dlaczego]', 'proof': 'Dowody: [dokumenty, które to potwierdzają]',
    },
    'en': {'town': '[town], [date]', 'me': ('[first name and surname]', '[address]', '[phone or e-mail]'), 'about': 'Re: your letter of {written}, reference {case}', 'got': 'I received the letter on {received}.', 'attached': 'Enclosed: [list or “none”]', 'sign': '[signature]'},
    'de': {'town': '[Ort], den [Datum]', 'me': ('[Vor- und Nachname]', '[Adresse]', '[Telefon oder E-Mail]'), 'about': 'Betreff: Ihr Schreiben vom {written}, Zeichen {case}', 'got': 'Das Schreiben habe ich am {received} erhalten.', 'attached': 'Anlagen: [Liste oder „keine“]', 'sign': '[Unterschrift]'},
    'es': {'town': '[localidad], [fecha]', 'me': ('[nombre y apellidos]', '[dirección]', '[teléfono o correo]'), 'about': 'Asunto: su carta de {written}, referencia {case}', 'got': 'Recibí la carta el {received}.', 'attached': 'Adjuntos: [lista o «ninguno»]', 'sign': '[firma]'},
}
THROUGH = 'za pośrednictwem: {sender}'
DRAFTS = {
    'order': ('{sender}', 'Sprzeciw od nakazu zapłaty', ('Wnoszę sprzeciw od nakazu zapłaty z dnia {written}, sygn. akt {case}. Zaskarżam nakaz [w całości albo w części, wpisz w jakiej].', 'Wnoszę o oddalenie powództwa [w całości albo w części].', 'reason', 'proof')),
    'order_nakazowe': ('{sender}', 'Zarzuty od nakazu zapłaty', ('Wnoszę zarzuty od nakazu zapłaty z dnia {written}, sygn. akt {case}. Zaskarżam nakaz [w całości albo w części, wpisz w jakiej].', 'Wnoszę o [czego żądasz, na przykład uchylenie nakazu i oddalenie powództwa].', 'reason', 'proof')),
    'decision': (f'[organ odwoławczy, jego nazwa jest w pouczeniu]\n{THROUGH}', 'Odwołanie od decyzji', ('Odwołuję się od decyzji z dnia {written}, znak {case}.', 'Wnoszę o [uchylenie albo zmianę decyzji, wpisz jaką].', 'reason', 'proof')),
    'decision_zus': (f'[sąd, jego nazwa jest w pouczeniu]\n{THROUGH}', 'Odwołanie od decyzji', ('Odwołuję się od decyzji z dnia {written}, znak {case}.', 'Wnoszę o [zmianę decyzji, wpisz jaką].', 'reason', 'proof')),
    'decision_again': ('{sender}', 'Wniosek o ponowne rozpatrzenie sprawy', ('Wnoszę o ponowne rozpatrzenie sprawy zakończonej decyzją z dnia {written}, znak {case}.', 'reason', 'proof')),
    'decision_final': (f'[sąd administracyjny, jego nazwa jest w pouczeniu]\n{THROUGH}', 'Skarga na decyzję', ('Wnoszę skargę na decyzję z dnia {written}, znak {case}.', 'Wnoszę o [uchylenie decyzji w całości albo w części].', 'reason')),
    'ruling': (f'[organ, jego nazwa jest w pouczeniu]\n{THROUGH}', 'Zażalenie na postanowienie', ('Wnoszę zażalenie na postanowienie z dnia {written}, znak {case}.', 'Wnoszę o [uchylenie albo zmianę postanowienia].', 'reason')),
    'missing': ('{sender}', 'Uzupełnienie braków', ('W odpowiedzi na wezwanie z dnia {written}, znak {case}, przesyłam: [lista tego, o co proszą w wezwaniu].',)),
    'demand': ('{sender}', 'Odpowiedź na wezwanie do zapłaty', ('Odpowiadam na wezwanie z dnia {written}, znak {case}, dotyczące kwoty {amount}.', '[Zostaw jedno zdanie: „Nie uznaję tego żądania, ponieważ …” albo „Kwota została zapłacona dnia …” albo „Proszę o rozłożenie kwoty na raty po …”]')),
    'dismissal': ('[sąd pracy, jego nazwa jest w pouczeniu]', 'Odwołanie od wypowiedzenia umowy o pracę', ('Pracodawca: {sender}', 'Odwołuję się od wypowiedzenia umowy o pracę z dnia {written}.', 'Wnoszę o [przywrócenie do pracy albo odszkodowanie].', 'reason', 'proof')),
    'complaint': ('{sender}', 'Odpowiedź w sprawie reklamacji', ('Nie zgadzam się z odpowiedzią na reklamację z dnia {written}, numer {case}.', 'reason', 'Proszę o [naprawę, wymianę, obniżenie ceny albo zwrot pieniędzy].')),
}
GENERAL = {
    'pl': ('Odpowiedź na pismo', 'W odpowiedzi na pismo z dnia {written}, znak {case}, informuję: [Twoja odpowiedź].'), 'en': ('Reply to your letter', 'In reply to your letter of {written}, reference {case}: [your answer].'),
    'de': ('Antwort auf Ihr Schreiben', 'Zu Ihrem Schreiben vom {written}, Zeichen {case}, teile ich mit: [Ihre Antwort].'), 'es': ('Respuesta a su carta', 'En respuesta a su carta de {written}, referencia {case}: [su respuesta].'),
}
BLANK = {'pl': '[…]', 'en': '[…]', 'de': '[…]', 'es': '[…]'}
PIECE_RE = re.compile(r'(\{\w+\}|\[[^\]]*\])')


def said(texts, language):
    return texts[LANGUAGES.index(language) if language in LANGUAGES else 0]


def escaped(text):
    return re.sub(r'([\\;,])', r'\\\1', ' '.join(text.split('\r'))).replace('\n', '\\n')


def folded_line(line):
    pieces, current = [], ''
    for char in line:
        if len((current + char).encode()) > LINE:
            pieces.append(current)
            current = ' '
        current += char
    return '\r\n'.join([*pieces, current])


def calendar_file(letter, item, language):
    what = ', '.join(said(PURPOSES[name], language) for name in item['purposes'] if name in PURPOSES) or item['said']
    sender, case = letter.value('sender'), letter.value('case')
    title = said(CALENDAR['title'], language).format(what=what) + (f' ({sender})' if sender else '')
    note = '\n'.join([*([said(CALENDAR['case'], language).format(case=case)] if case else []), said(CALENDAR['note'], language)])
    alarms = [line for trigger in REMINDERS for line in ('BEGIN:VALARM', 'ACTION:DISPLAY', f'DESCRIPTION:{escaped(title)}', f'TRIGGER:{trigger}', 'END:VALARM')]
    lines = [
        'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//OmniConv//Letter//EN', 'CALSCALE:GREGORIAN', 'BEGIN:VEVENT', f'UID:{uuid.uuid4()}', f'DTSTAMP:{datetime.now(UTC):%Y%m%dT%H%M%SZ}',
        f'DTSTART;VALUE=DATE:{item["last"]:%Y%m%d}', f'DTEND;VALUE=DATE:{item["last"] + timedelta(1):%Y%m%d}', f'SUMMARY:{escaped(title)}', f'DESCRIPTION:{escaped(note)}', 'TRANSP:TRANSPARENT', *alarms, 'END:VEVENT', 'END:VCALENDAR']
    return ''.join(f'{folded_line(line)}\r\n' for line in lines).encode()


def day_text(day, language):
    return f'{day:%Y-%m-%d}' if language == 'en' else f'{day:%d.%m.%Y}'


def currency_of(letter):
    quote = letter.fields['amount']['quote']
    return next((sign for sign, pattern in (('zł', r'zł|\bzl\b|PLN'), ('EUR', r'€|eur'), ('GBP', r'£|gbp'), ('USD', r'\$|usd')) if re.search(pattern, quote, re.I)), '')


def facts_of(letter, language, received, way):
    written, amount = letter.written(), letter.value('amount')
    values = {
        'sender': (letter.value('sender'), letter.fields['sender']['unsure']), 'case': (letter.value('case'), letter.fields['case']['unsure']), 'written': (day_text(written, language) if written else '', letter.fields['written']['unsure']),
        'amount': (f'{amount if language == "en" else amount.replace(".", ",")} {currency_of(letter)}'.strip() if amount else '', letter.fields['amount']['unsure']), 'received': (day_text(received, language) if received and way in ('hand', 'mailbox', 'electronic') else '', False),
    }
    return {name: (ILLEGAL_CHARACTERS_RE.sub('', value), unsure) for name, (value, unsure) in values.items()}


def draft_of(letter, rule):
    if letter.language != 'pl':
        return None
    return DRAFTS.get(rule if rule in DRAFTS else letter.kind)


def write_reply(path, letter, language, rule='', received=None, way=''):
    language = letter.language if letter.language in LANGUAGES else language if language in LANGUAGES else 'en'
    words, facts, draft = WORDS[language], facts_of(letter, language, received, way), draft_of(letter, rule)
    title, body = GENERAL[language][0], (GENERAL[language][1],)
    receiver = '{sender}'
    if draft:
        receiver, title, body = draft
    doc = Document()
    doc.styles['Normal'].font.name, doc.styles['Normal'].font.size = 'Calibri', Pt(11)
    for section in doc.sections:
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Cm(2.5)

    def line(text, align=None, bold=False, space=8):
        paragraph = doc.add_paragraph()
        paragraph.alignment, paragraph.paragraph_format.space_after = align, Pt(space)
        for piece in PIECE_RE.split(text):
            value, marked = facts.get(piece[1:-1], ('', False)) if piece.startswith('{') else (piece, piece.startswith('['))
            if piece.startswith('{') and not value:
                value, marked = BLANK[language], True
            if value:
                run = paragraph.add_run(value)
                run.bold = bold
                if marked:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    line(words['town'], WD_ALIGN_PARAGRAPH.RIGHT, space=14)
    for text in words['me']:
        line(text, space=0)
    line('', space=6)
    for text in receiver.split('\n'):
        line(text, space=0)
    line('[adres]' if language == 'pl' else words['me'][1], space=18)
    line(title, WD_ALIGN_PARAGRAPH.CENTER, bold=True, space=12)
    line(words['about'], space=12)
    for text in (*body, words['got'], words['attached']):
        line(words.get(text, text))
    line(words['sign'], WD_ALIGN_PARAGRAPH.RIGHT)
    doc.save(path)
    return title
