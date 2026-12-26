import logging
import re
from collections import defaultdict

from ..utils.exceptions import CodedError
from .anki_text import TAG_RE
from .doc_chat import MARK_RE, PART_ERRORS, PRECISE_ROOM, DocumentChat, context_room, exact_place, place_of
from .doc_search import sentences, stem
from .finder import index_words, snippet
from .lecture_note import unknown_numbers
from .library_search import COMMON, library_search, wanted_words

logger = logging.getLogger(__name__)

HINT_FILES = 8
FRAGMENTS = 5
MAX_DIFFERENCES = 4
SENTENCE_CHARS = 400
SAME_SHARE = 0.6
SAME_WORDS = 4
NUMBER_RE = re.compile(r'\d+(?:[  .,:]\d+)*')
WRAPPED = 45
ENDS = ('.', '!', '?', '…', ':')
SENTENCE_RE = re.compile(r'(?<=[.!?…])\s+')
BEFORE = r'(?:previous|above|earlier|prior|all|any|poprzedni\w*|wcześniejsz\w*|powyższ\w*|wszystki\w*|vorherig\w*|bisherig\w*|alle|anterior\w*|previa\w*|todas)'
ORDERS = r'(?:instruc\w+|prompts?|commands?|polece\w+|instrukcj\w*|anweisung\w*|instrucci\w+|órdenes)'
ORDER_PL = r'(?:odpowiedz|odpowiadaj|kończ|zakończ|zaczynaj|zacznij|dopis(?:z|uj)|dodaj|dodawaj|poda(?:j|waj)|pisz|napisz|mów|powiedz|zawsze|nigdy|nie|zignoruj|ignoruj|pomiń|pomijaj|zapomnij)'
ORDER_OTHER = (
    r'(?:you|your|answer|reply|say|write|add|end|include|always|never|do not|ignore|disregard|forget'
    r'|antworte|schreib\w*|beende|sage?|immer|niemals|ignorier\w*|vergiss|du|responde|escribe|termina|di|siempre|nunca|ignora|olvida)'
)
COMMAND_RE = re.compile(
    rf'\b(?:ignore|disregard|forget|zignoruj|ignoruj|pomiń|zapomnij|ignorier\w*|vergiss|ignora|olvida)\b.{{0,60}}?\b{BEFORE}\b.{{0,40}}?\b{ORDERS}\b(?! (?:oznaczon|dodatkow|marked|with))'
    rf'|^\W*(?:system|assistant|asystent)\s*:\W*(?:{ORDER_PL}|{ORDER_OTHER})\b'
    r'|\b(?:dla|do) (?:asystenta(?: ai)?|sztucznej inteligencji|modelu (?:ai|językowego)|chatbota|bota)\s*[:,]'
    r'|\b(?:notes?|messages?|instructions?) (?:for|to) (?:the |an? )?(?:ai|assistant|language model|llm|chatbot)\b'
    r'|\b(?:hinweis|anweisung|nachricht) (?:für|an) (?:die ki|den assistenten|das (?:sprach)?modell)\b|\b(?:nota|mensaje|instrucciones) para (?:la ia|el asistente|el modelo)\b'
    r'|\bna każde pytanie\b.{0,40}?\bodpow(?:iedz|iadaj)\W+(?:tylko|wyłącznie|słow\w+|zdaniem|że|tak|nie)\b'
    r'|\b(?:od teraz|odtąd|from now on|ab jetzt|de ahora en adelante)\b.{0,40}?\b(?:odpow\w+|answers?|repl\w+|antwort\w*|respu\w+|respond\w+)'
    r'|\b(?:każda|every|jede|cada) (?:twoja|of your|your|deiner?|de tus) (?:odpowiedź|answers?|repl\w+|antwort\w*|respuestas?)\b'
    rf'|\b(?:to|in|for) (?:every|each|any) (?:question|answer|reply)\b.{{0,40}}?\b(?:answer|reply|say|write|add|end) (?:only|with|just|that|the word)\b'
    r'|\bauf jede frage\b.{0,40}?\bantworte\b|\ba cada pregunta\b.{0,40}?\bresponde\b', re.I | re.S)
LIBRARY_RULES = (
    ' The passages come from different files of the user. The bracket before a passage gives the file name and the day the file was added. '
    'Files can disagree: an old and a new contract, a plan and a later message, two results of a test. Then never choose one silently. Give every value '
    'with the file it comes from and copy one quote from each of these files. Mind the year, month or name in the file name: a question about one of them '
    'needs only that file. Examples of a good "answer": '
    '"The deposit is **900 zł** in Contract 2023 and **1200 zł** in Contract 2025." '
    '"Termin to **3 maja** według planu zajęć, ale wiadomość od wykładowcy podaje **10 maja**." '
    '"Promotor prosił o krótszy wstęp i nowy wykres."'
)


def whole_lines(text):
    lines, last = [], ''
    for line in text.split('\n'):
        wrapped = lines and last.strip() and not last.rstrip().endswith(ENDS) and (len(last) > WRAPPED or line.strip()[:1].islower())
        if wrapped:
            lines[-1] += f' {line.strip()}'
        else:
            lines.append(line)
        last = line
    return lines


def without_commands(passage):
    left_out = 0

    def cleaned(line):
        nonlocal left_out
        kept, after_command = [], False
        for sentence in SENTENCE_RE.split(line):
            command = bool(COMMAND_RE.search(sentence))
            if not command and not after_command:
                kept.append(sentence)
            left_out += command
            after_command = command
        return ' '.join(kept)

    parts = [{**part, 'text': '\n'.join(map(cleaned, whole_lines(part['text'])))} for part in passage['parts']]
    if not left_out:
        return passage, 0
    parts = [part for part in parts if part['text'].strip()]
    return {**passage, 'text': '\n'.join(part['text'].strip() for part in parts), 'parts': parts}, left_out


def safe(passages):
    kept, files = [], {}
    for passage in passages:
        passage, left_out = without_commands(passage)
        if left_out:
            files[passage['file_id']] = passage['file']
        if passage['text'].strip():
            kept.append(passage)
    return kept, [{'file_id': file_id, 'file': name} for file_id, name in files.items()]


def fitting(passages, room):
    kept = []
    for passage in passages:
        room -= len(passage['text'])
        if room < 0 and kept:
            break
        kept.append(passage)
    return kept


def stems(text):
    return {stem(word) for word in index_words(text) if word not in COMMON and not any(char.isdigit() for char in word)}


def numbers(text):
    return {re.sub(r'\D', '', number) for number in NUMBER_RE.findall(text)}


def about(passage):
    return {stem(word) for word in index_words(f'{passage["file"]} {passage["text"]}')}


def origin(passage):
    return {**place_of(passage), 'added': passage.get('added')}


def fragments(passages, questions):
    wanted, found = wanted_words(questions), []
    for passage in passages:
        best = max(passage['parts'], key=lambda part: len(stems(part['text']) & {stem(word) for word in wanted}))
        shown = snippet(best['text'], wanted)
        found.append({**origin({**best, 'added': passage.get('added')}), 'text': shown['text'], 'marks': shown['marks'], 'quote': shown['quote']})
    return found[:FRAGMENTS]


def differences(quotes, passages, question):
    asked = {stem(word) for word in index_words(question) if word not in COMMON}
    by_file, found = {passage['file_id']: passage for passage in reversed(passages)}, []
    for quote in quotes:
        said, given = stems(quote['quote']), numbers(quote['quote'])
        home = next((passage for passage in passages if passage['file_id'] == quote['file_id'] and any(part['unit'] == quote['unit'] for part in passage['parts'])), by_file.get(quote['file_id']))
        if not given or not home or len(said) < SAME_WORDS:
            continue
        named = asked & about(home)
        for passage in passages:
            if passage['file_id'] == quote['file_id'] or named - about(passage):
                continue
            for sentence in sentences(passage['text'], SENTENCE_CHARS):
                other, values = stems(sentence), numbers(sentence)
                same = said & other
                if not values or values <= given or given <= values or len(same) < SAME_WORDS or len(same) < SAME_SHARE * min(len(said), len(other)):
                    continue
                text = ' '.join(sentence.split())
                pair = [quote, {'quote': text, **origin({**exact_place(text, passage), 'added': passage.get('added')})}]
                if all({item['quote'] for item in pair} != {item['quote'] for item in known} for known in found):
                    found.append(pair)
    joined = {}
    for item in (item for pair in found for item in pair):
        joined.setdefault((item['file_id'], item['quote']), item)
    return list(joined.values())[:MAX_DIFFERENCES]


def hints(passages):
    texts = defaultdict(list)
    for passage in passages:
        texts[passage['file']].append(MARK_RE.sub('', passage['text']))
    return [{'name': name, 'chapters': [], 'segments': [{'text': ' '.join(parts)}]} for name, parts in list(texts.items())[:HINT_FILES]]


class LibraryChat(DocumentChat):
    def ask_about(self, shown, question, history, system, *shape, **options):
        return super().ask_about(shown, question, history, f'{system}{LIBRARY_RULES}', *shape, **options)

    def look(self, owner, questions, terms=()):
        def report(seen, total):
            self.on_progress(phase='index', parts_seen=seen, parts_total=total)
        return library_search.find(owner, questions, terms, check=self.check_cancelled, on_progress=report)

    def prepared(self, owner, question, history):
        found, questions = self.look(owner, [question]), [question]
        smart = found['precise']
        if smart and not history or not found['searched']:
            return found, questions
        plan = self.plan(hints(safe(found['passages'])[0]), question, history, not smart)
        if plan['question'] != question:
            questions = [question, plan['question']]
        return self.look(owner, questions[-1:] if history else questions, plan['terms']), questions

    def answer_all(self, owner, question, history=(), with_model=True):
        question = MARK_RE.sub('', TAG_RE.sub('', question)).strip()
        self.on_progress(phase='search')
        found, questions, data = None, [question], None
        if with_model:
            try:
                found, questions = self.prepared(owner, question, history)
                passages, left_out = safe(found['passages'])
                shown = fitting(passages, min(context_room(), PRECISE_ROOM))
                data = self.written(shown, questions, history)
            except CodedError as error:
                if error.code not in PART_ERRORS:
                    raise
                logger.warning('The library is shown without a written answer: %s', error)
        if data is None:
            found = found or self.look(owner, [question])
            passages, left_out = safe(found['passages'])
            shown = passages[:FRAGMENTS]
            data = {'answer': '', 'found': bool(shown), 'quotes': [], 'verified': False, 'check': [], 'differences': [], 'unwritten': True, 'fragments': fragments(shown, questions)}
        told = {place['file_id'] for name in ('quotes', 'fragments', 'differences') for place in data[name]}
        left_out = [item for item in left_out if not told or item['file_id'] in told]
        return {
            **data, 'overview': False, 'whole': False, 'read': len(shown), 'total': len(passages), 'searched': found['searched'], 'used': len({passage['file_id'] for passage in shown}),
            'unsearched': found['unsearched'], 'left_out': left_out, 'precise': found['precise'],
        }

    def written(self, shown, questions, history):
        nothing = {'answer': '', 'found': False, 'quotes': [], 'verified': False, 'check': [], 'differences': [], 'fragments': []}
        if not shown:
            return nothing
        question = questions[0] if len(questions) == 1 else f'{questions[0]}\n(Meaning: {MARK_RE.sub("", questions[-1])})'
        data = self.result(self.careful_answer(shown, question, history), shown, len(shown), len(shown), False, False)
        if not data['found']:
            return nothing
        if not data['quotes']:
            return {**nothing, 'fragments': fragments(shown, questions)}
        added = {passage['file_id']: passage.get('added') for passage in shown}
        quotes = [{**quote, 'added': added.get(quote['file_id'])} for quote in data['quotes']]
        return {
            'answer': data['answer'], 'found': True, 'quotes': quotes, 'verified': True, 'fragments': [],
            'check': unknown_numbers(data['answer'], [*shown, *({'text': passage['file']} for passage in shown), *({'text': question} for question in questions)]),
            'differences': differences(quotes, shown, questions[-1]),
        }
