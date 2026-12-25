import re

from ..forms.checks import full_iban
from ..forms.match import numbers_of
from ..invoices.reading import folded
from .kinds import PUBLIC
from .phrases import one_line, sentences

OFFICIAL = ('gov.pl', 'zus.pl', 'policja.pl', 'krus.gov.pl')
LINK_RE = re.compile(r'(?:https?://|www\.)[^\s<>"]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:pl|com|net|info|link|online|site|top|xyz|shop|app|me|ly|eu)/[^\s<>"]+', re.I)
PAYING_RE = re.compile(r'zaplac|zaplat|wplac|wplat|platnosc|doplat|oplac|uregulu|\blink|klikni|\bpay\b|payment|\bclick|bezahl|zahl(?:en|ung)|\bpagar|\bpago|\bpague|\benlace', re.I)
RUSH_RE = re.compile(r'\b(?:\d{1,2}|dwudziestu\s+czterech)\s*(?:h\b|godz\w*|hours?\b|stunden\b|horas\b)|\bnatychmiast(?:ow\w+)?\b(?!\s+wykon)|\bimmediately\b|\bsofort\w*|\binmediatamente\b|\baresztow?\w*|\barrest\w*|\bverhaft\w*', re.I)
OFFICE_HOURS_RE = re.compile(r'\bgodz(?:in(?:ach|y))?\b\.?\s*(?:od|pracy|otwarcia|\d)|\b\d{1,2}\s*[-:.]\s*\d{1,2}\b.{0,12}\bgodz', re.I)
SECRET_RE = re.compile(r'\b(?:podaj\w*|przeslij|podac|wpisz|potwierdz\w*|enter|confirm|provide|send|geben\s+sie|introduzca)\b.{0,60}\b(?:haslo|hasla|pin\b|cvv|cvc|numer\w*\s+karty|kod\w*\s+blik|blik|dane\s+logowania|password|card\s+number|passwort|kartennummer|contrasena|tarjeta)|\b(?:zainstaluj|install)\w*\b.{0,40}\b(?:aplikacj|program|app|software)', re.I)
ODD_PAY_RE = re.compile(r'\b(?:bitcoin|btc|usdt|ethereum|kryptowalut\w*|crypto\w*|kart\w*\s+(?:podarunkow|przedplacon)\w*|gift\s+cards?|western\s+union|paysafecard)\b', re.I)
FREE_MAIL_RE = re.compile(r'[\w.+-]+@(?:gmail\.com|outlook\.com|hotmail\.com|yahoo\.[a-z.]+|proton(?:mail)?\.(?:com|me)|wp\.pl|o2\.pl|onet\.pl|interia\.pl|op\.pl|tlen\.pl)\b', re.I)


def official(link):
    host = re.sub(r'^(?:https?://)?(?:[^/@\s]*@)?', '', link.lower()).split('/')[0].split(':')[0].rstrip('.,;)')
    return any(host == name or host.endswith(f'.{name}') for name in OFFICIAL)


def warnings_of(letter):
    text, plain, found = letter.text, folded(letter.text), []

    def add(code, quote):
        if not any(item['code'] == code for item in found):
            found.append({'code': code, 'quote': one_line(quote)[:300]})
    accounts = {full_iban(number): quote for number, quote in numbers_of('iban', text).items()}
    foreign = next((number for number in accounts if not number.startswith('PL')), '')
    if foreign and letter.language == 'pl':
        add('foreign_office' if letter.family in PUBLIC else 'foreign_account', accounts[foreign])
    if len(accounts) > 1:
        add('many_accounts', '; '.join(accounts))
    if letter.fields['account'].get('wrong'):
        add('wrong_account', letter.fields['account']['wrong'])
    for start, end in sentences(text):
        sentence = plain[start:end]
        link = next((match for match in LINK_RE.finditer(sentence) if not official(match[0])), None)
        if link and PAYING_RE.search(sentence.replace(link[0], ' ')):
            add('payment_link', text[start:end])
        if RUSH_RE.search(sentence) and PAYING_RE.search(sentence) and not OFFICE_HOURS_RE.search(sentence):
            add('rush', text[start:end])
        if SECRET_RE.search(sentence):
            add('secret', text[start:end])
        if ODD_PAY_RE.search(sentence):
            add('odd_payment', text[start:end])
    mail = FREE_MAIL_RE.search(plain)
    if mail and letter.family in PUBLIC:
        add('free_mail', text[mail.start():mail.end()])
    if letter.commands:
        found.append({'code': 'command', 'quote': ''})
    if letter.hidden:
        found.append({'code': 'hidden', 'quote': ''})
    return found
