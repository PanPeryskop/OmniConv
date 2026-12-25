import hashlib
import json
import logging
import math
import threading
from concurrent.futures import ThreadPoolExecutor

import requests

from . import anki_gaps, anki_occlusion, anki_scope, anki_visual, anki_words
from .agent_providers import LMSTUDIO_TIMEOUT, StepStopped, stream_lines
from .anki_card import card_front, card_key, graphic_card, is_duplicate, make_card, occlusion_id, parse_cards, reversed_card
from .anki_prompts import ACTIONS, GRAPHIC_FORMAT, MAX_AVOID, RANK_FORMAT, REVIEW_FORMAT, REVIEW_PROMPT, REVIEW_SCHEMA, language_target, parse_choice, rank_prompt, response_format, system_prompt, user_prompt
from .anki_source import ocr_service
from ..utils.exceptions import CodedError
from .anki_text import CHUNK_CHARS, MATH_RE, TAG_RE, build_chunks, chapter_at, locate, plain_cloze, previous_text
from .llm import LLMService
from .llm_queue import MODEL_QUEUE, TurnCancelled

logger = logging.getLogger(__name__)
MODES = ('fast', 'thorough')
MAX_COUNT = 300
AUTO_CHUNK_CHARS = 2500
AUTO_CHARS_PER_CARD = 400
AUTO_ROOM = 5
GAP_SHARE = 0.34
REVIEW_CARDS = 60
REVIEW_ANSWER = 200
MAX_REVIEW_SHARE = 0.5
MAX_AUTO = 1000
LONG_CHUNK_CHARS = 4000
MAX_PER_REQUEST = 8
MAX_PARALLEL = 4
GAP_REQUEST_CHARS = 2500
MAX_WEAK = 20
MAX_BLANK = 60
EXTRA_CARDS = 3
SMALL_COUNT = 40
CANDIDATE_ROOM = 1.6
CANDIDATE_PARTS = 12
MAX_CANDIDATE_CHARS = 12000
LONG_MATERIAL = 25000
OFF_TOPIC = 1_000_000


def spread(items, size):
    return [items[i * len(items) // size] for i in range(size)]


def share(weights, count):
    total = sum(weights) or 1
    exact = [count * weight / total for weight in weights]
    shares = [int(value) for value in exact]
    by_rest = sorted(range(len(weights)), key=lambda i: shares[i] - exact[i])
    for i in by_rest[:count - sum(shares)]:
        shares[i] += 1
    return shares


def pick(tier, room, chunks):
    if len(tier) <= room:
        return tier
    groups = {}
    for index in tier:
        groups.setdefault(chunks[index][0]['group'], []).append(index)
    groups = list(groups.values())
    if room <= len(groups) and len(groups) > 1:
        return [group[0] for group in spread(groups, room)]
    sizes = [1 + extra for extra in share([len(group) for group in groups], room - len(groups))]
    return [index for group, size in zip(groups, sizes, strict=True) for index in spread(group, min(size, len(group)))]


def fair_shares(sizes, limit):
    total, shares, reached = sum(sizes), [], 0
    for size in sizes:
        reached += size
        shares.append(max(1, reached * limit // total - sum(shares)))
    return shares


def joined_chunks(chunks, limit):
    joined, size = [], 0
    for passages in chunks:
        length = sum(len(passage['text']) for passage in passages)
        if joined and size + length <= limit:
            joined[-1] = joined[-1] + passages
            size += length
        else:
            joined.append(passages)
            size = length
    return joined


def plan(chunks, loads, count, skip=()):
    usable = [i for i in range(len(chunks)) if i not in skip]
    picked = []
    for load in sorted({loads[i] for i in usable}):
        room = count - len(picked)
        if room <= 0:
            break
        picked += pick([i for i in usable if loads[i] == load], room, chunks)
    picked.sort()
    sizes = [sum(len(passage['text']) for passage in chunks[i]) for i in picked]
    return [(i, 1 + extra) for i, extra in zip(picked, share(sizes, count - len(picked)), strict=True)]


def source_graphics(source):
    if source['kind'] == 'image':
        return [(source, segment, 0, [0, 0, 1, 1]) for segment in source['segments'][:1]]
    if source['kind'] != 'pdf':
        return []
    pages = set(source['visual'])
    return [
        (source, segment, segment['page'] - 1, crop)
        for segment in source['segments'] if segment['page'] in pages
        for crop in anki_visual.graphics(source['path'], segment['page'] - 1)
    ]


def chunk_id(passages):
    return hashlib.sha256('|'.join(f'{p["file"]}:{p["unit"]}:{p["text"]}' for p in passages).encode()).hexdigest()[:12]


class CardGenerator:
    def __init__(self, on_progress=None):
        self.on_progress = on_progress or (lambda **values: None)
        self.stopped = False
        self.finishing = False
        self.workers = None
        self.session = None

    def cancel(self):
        self.stopped = True

    def finish(self):
        self.finishing = True

    def check_cancelled(self):
        if self.stopped or self.finishing:
            raise CodedError('err_cancelled', 'Cancelled')

    def model_name(self):
        return LLMService.anki_model()

    def request(self, output, system, user, max_tokens, on_text):
        service = LLMService()
        model = service.resolve_model(self.model_name())
        payload = {
            'model': model, 'stream': True, 'temperature': 0.3, 'max_tokens': max_tokens,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            'response_format': output, 'reasoning_effort': 'none',
        }
        try:
            size, slots = len(system) + len(user), service.parallel_requests(model)
            with MODEL_QUEUE.turn(model, self, size, slots, lambda: self.stopped or self.finishing, lambda queued: self.on_progress(queued=queued)):
                loaded = service.loaded_instances()
                if loaded is not None and all(key != model for key, _ in loaded):
                    self.on_progress(phase='loading')
                service.ensure_model_ready(model)
                for optional in ('reasoning_effort', 'response_format', None):
                    with requests.post(f'{service.base_url}/v1/chat/completions', json=payload, stream=True, timeout=LMSTUDIO_TIMEOUT) as response:
                        if response.status_code == 400 and optional:
                            payload.pop(optional)
                            continue
                        if response.status_code == 404:
                            raise CodedError('err_anki_model_missing', 'The model is missing', model=model)
                        if response.status_code >= 400:
                            logger.warning('Anki model request failed with HTTP %s', response.status_code)
                            raise CodedError('err_anki_model_failed', 'The model could not answer', model=model)
                        return self.read(response, model, on_text)
        except (StepStopped, TurnCancelled) as e:
            raise CodedError('err_cancelled', 'Cancelled') from e
        except requests.ConnectionError as e:
            raise CodedError('err_anki_llm_offline', 'LM Studio is not available') from e
        except requests.RequestException as e:
            raise CodedError('err_anki_model_failed', 'The model stopped answering', model=model) from e

    def read(self, response, model, on_text):
        content = ''
        for chunk in stream_lines(response, lambda: self.stopped or self.finishing):
            if chunk.get('error'):
                raise CodedError('err_anki_model_failed', 'The model could not answer', model=model)
            for choice in chunk.get('choices') or []:
                piece = (choice.get('delta') or {}).get('content')
                if piece:
                    content += piece
                    if on_text(content, '}' in piece) or len(content) - len(content.rstrip()) > MAX_BLANK:
                        return content
        return content

    def ask(self, output, system, user, count, accept):
        for _attempt in range(2):
            self.check_cancelled()
            self.on_progress(phase='reading')
            taken = 0

            def take(content, complete=True):
                nonlocal taken
                self.on_progress(phase='writing')
                found = parse_cards(content) if complete else None
                for item in (found or [])[taken:]:
                    accept(item)
                    taken += 1
                return found

            def enough(content, complete):
                return len(take(content, complete) or []) >= count + EXTRA_CARDS

            if take(self.request(output, system, user, 600 + count * (400 if count <= MAX_PER_REQUEST else 200), enough)) is not None:
                return True
        return False

    def narrow(self, sources, instructions):
        prompt = anki_scope.scope_prompt(sources, instructions)
        for _attempt in range(2):
            self.check_cancelled()
            self.on_progress(phase='scope')
            scope = anki_scope.parse_scope(self.request(anki_scope.RESPONSE_FORMAT, anki_scope.SYSTEM_PROMPT, prompt, 1000, lambda *_: self.on_progress(phase='scope')))
            if scope:
                return (*anki_scope.apply_scope(sources, scope), scope['terms'])
        raise CodedError('err_anki_scope_failed', 'The instructions could not be understood')

    def find_topics(self, source):
        system, user = anki_scope.topics_prompt(source)
        for _attempt in range(2):
            self.check_cancelled()
            self.on_progress(phase='topics')
            topics = anki_scope.parse_topics(self.request(anki_scope.TOPICS_FORMAT, system, user, 1500, lambda *_: self.on_progress(phase='topics')), source)
            if topics:
                return topics
        raise CodedError('err_anki_topics_failed', 'No separate topics were found')

    def parallel(self):
        service = LLMService()
        return min(MAX_PARALLEL, service.parallel_requests(service.resolve_model(self.model_name())))

    def run_tasks(self, tasks, work):
        tasks = list(tasks)
        if tasks and self.workers is None:
            work(tasks.pop(0))
            self.workers = self.parallel()
        if not tasks:
            return
        if self.workers < 2 or len(tasks) < 2:
            for task in tasks:
                work(task)
            return
        with ThreadPoolExecutor(min(self.workers, len(tasks))) as pool:
            futures = [pool.submit(work, task) for task in tasks]
        for future in futures:
            future.result()

    def generate(self, sources, card_type, language, count=None, existing=(), instructions='', mode='thorough', done=(), only_gaps=False, reverse=False, visuals=False, occlusions=False):
        instructions = TAG_RE.sub('', instructions).strip()
        auto, reverse = count is None, reverse and card_type == 'basic'
        scope, terms = [], []
        if not build_chunks(sources):
            raise CodedError('err_anki_no_material', 'There is no text to work with')
        if instructions:
            sources, scope, terms = self.narrow(sources, instructions)
        total = sum(len(segment['text']) for source in sources for segment in source['segments'])
        selecting = not auto and not existing and count <= SMALL_COUNT and total > LONG_MATERIAL
        most = count or MAX_AUTO
        crowded = auto and not only_gaps and total / AUTO_CHARS_PER_CARD > most
        chunks = build_chunks(sources, AUTO_CHUNK_CHARS if auto else CHUNK_CHARS)
        relevant = anki_scope.relevant_chunks(chunks, terms)
        if (auto or selecting) and relevant:
            chunks = [chunks[i] for i in sorted(relevant)]
            relevant = set()
        if selecting:
            chunks = joined_chunks(chunks, min(MAX_CANDIDATE_CHARS, max(CHUNK_CHARS, total // CANDIDATE_PARTS)))
        if crowded:
            chunks = joined_chunks(chunks, LONG_CHUNK_CHARS)
        self.workers = None
        self.session = Session(chunks, card_type, existing, most, self.on_progress, reverse)
        session, guided, warning = self.session, bool(instructions), None
        session.finished = {i for i, passages in enumerate(chunks) if chunk_id(passages) in set(done)}

        def ask(index, want, passages=None, whole=False, missing=False):
            chosen = passages or chunks[index]
            system = system_prompt(card_type, language, want, guided, auto and not crowded, reverse, any(passage.get('bold') for passage in chosen), missing)
            user = user_prompt(chosen, session.avoid_for(index), instructions, '' if passages else previous_text(chunks, index))
            taken = [0]
            limit = want * AUTO_ROOM if auto and not crowded and not missing else want

            def accept(item):
                if taken[0] < limit and session.accept(index, item, chosen):
                    taken[0] += 1

            readable = self.ask(response_format(card_type, reverse), system, user, limit, accept)
            session.saw(index, readable, taken[0])
            if whole:
                session.finish(index)
            return taken[0]

        def write(task):
            index, want = task
            while want > 0 and index not in session.dry and session.room() > 0:
                batch = min(want, MAX_PER_REQUEST)
                want -= batch
                ask(index, batch)

        self.on_progress(cards_ready=0, cards_wanted=count, parts_seen=len(session.finished), parts_total=len(chunks))
        try:
            if auto:
                if not only_gaps:
                    sizes = [sum(len(passage['text']) for passage in passages) for passages in chunks]
                    wanted = fair_shares(sizes, most) if crowded else [math.ceil(size / AUTO_CHARS_PER_CARD) for size in sizes]
                    self.run_tasks([(i, wanted[i]) for i in range(len(chunks)) if i not in session.finished], lambda task: ask(*task, whole=True))
                if only_gaps or (mode == 'thorough' and not crowded):
                    self.fill_gaps(session, ask, only_gaps)
                if not guided:
                    self.drop_examples(session)
            else:
                if selecting and len(chunks) > 1:
                    self.select(session, ask, count)
                while session.room() > 0 and len(session.dry) < len(chunks):
                    loads = [len(items) + (OFF_TOPIC if relevant and i not in relevant else 0) for i, items in enumerate(session.fronts)]
                    self.run_tasks(plan(chunks, loads, session.room(), session.dry), write)
        except CodedError as e:
            if self.stopped or not session.cards:
                raise
            warning = None if self.finishing else e.code
        if count and len(session.cards) > count:
            session.keep(session.by_weight()[:count])
        session.draft = False
        if not self.finishing and not warning:
            self.check_words(session, language)
        skipped = 0
        if (visuals or occlusions) and not self.finishing and not warning:
            try:
                skipped = self.read_graphics(session, sources, language, instructions, visuals, occlusions)
            except CodedError as e:
                if self.stopped:
                    raise
                warning = None if self.finishing else e.code
        cards = session.ordered()
        if not cards and not only_gaps:
            if session.unreadable:
                raise CodedError('err_anki_bad_output', 'The model returned unusable data')
            raise CodedError('err_anki_no_match' if guided else 'err_anki_no_cards', 'No cards could be made from this material')
        return {
            'cards': cards, 'requested': count, 'warning': warning, 'scope': scope, 'finished_early': self.finishing, 'guided': guided,
            'parts_used': len(session.used), 'parts_total': len(chunks),
            'parts_done': [chunk_id(chunks[i]) for i in sorted(session.finished)] if auto else [],
            'coverage': anki_gaps.find_gaps(chunks, list(existing) + cards), 'graphics_skipped': skipped, 'limit': most if crowded else None,
        }

    def select(self, session, ask, count):
        sizes = [sum(len(passage['text']) for passage in passages) for passages in session.chunks]
        shares = [max(2, math.ceil(count * CANDIDATE_ROOM * size / sum(sizes))) for size in sizes]
        session.draft, session.limit = True, sum(shares)
        self.run_tasks(list(enumerate(shares)), lambda task: ask(*task))
        session.limit = count
        if len(session.cards) > count:
            self.on_progress(phase='choosing')
            listing = '\n'.join(
                f'{number}. {"[" + card["source"]["chapter"] + "] " if card["source"]["chapter"] else ""}{card_front(card)} {card.get("back") or ""}'
                for number, card in enumerate(session.cards, 1))
            best = parse_choice(self.request(RANK_FORMAT, rank_prompt(count), listing, 200 + count * 8, lambda *_: False), len(session.cards))
            session.keep((best + [i for i in session.by_weight() if i not in best])[:count])
        session.draft = False
        self.on_progress(cards_ready=len(session.cards))

    def choose_labels(self, path, index, crop, language, service, sees=True, auto=False):
        labels = anki_occlusion.find_labels(path, index, crop, service)
        if auto and (anki_occlusion.is_table(labels) or anki_occlusion.is_chart(labels)):
            return '', [{**label, 'keep': False} for label in labels]
        if not sees or not any(label['keep'] for label in labels):
            return '', labels
        user = [
            {'type': 'text', 'text': anki_occlusion.listed(labels)},
            {'type': 'image_url', 'image_url': {'url': anki_visual.image_url(path, index, crop)}},
        ]
        content = self.request(anki_occlusion.CHOICE_FORMAT, anki_occlusion.choice_prompt(language_target(language)), user, 700, lambda *_: False)
        self.check_cancelled()
        choice = anki_scope.parse_reply(content, anki_occlusion.CHOICE_SCHEMA)
        if not choice:
            return '', labels
        if choice['kind'] != 'diagram':
            return choice['title'].strip(), [{**label, 'keep': False} for label in labels]
        return choice['title'].strip(), [{**label, 'keep': number in choice['labels']} for number, label in enumerate(labels, 1)]

    def read_graphics(self, session, sources, language, instructions, visuals=True, occlusions=False):
        if LLMService().sees_images(LLMService.anki_model()) is False:
            raise CodedError('err_anki_no_vision', 'The model cannot read images')
        self.on_progress(phase='graphics')
        found = [item for source in sources if source.get('path') for item in source_graphics(source)]
        system, service = anki_visual.system_prompt(language_target(language)), ocr_service(lambda *_: None)

        def read(item):
            source, segment, index, crop = item
            chapter = chapter_at(source, segment['unit'])
            place = {'file': source['name'], 'file_id': source.get('id'), 'page': segment['page'], 'unit': segment['unit'], 'chapter': chapter['title'] if chapter else ''}
            image = {'file_id': source.get('id'), 'page': index + 1, 'crop': crop, 'side': 'front'}
            covered = False
            if occlusions:
                title, labels = self.choose_labels(source['path'], index, crop, language, service, auto=True)
                boxes = [{'box': label['box'], 'text': label['text']} for label in labels if label['keep']]
                if title and len(boxes) >= anki_occlusion.MIN_LABELS:
                    card = {'type': 'occlusion', 'front': title, 'back': '', 'boxes': boxes, 'hide_all': True, 'weight': 3, 'source': place, 'quote': '', 'visual': True, 'image': image}
                    session.add_graphic({**card, 'uid': occlusion_id(card), 'weak': None})
                    covered = True
            if not visuals or covered:
                return
            context = TAG_RE.sub('', segment['text'])[:anki_visual.CONTEXT_CHARS]
            text = f'<context>\n{context}\n</context>'
            if instructions:
                text += f'\n\n<instructions>\n{instructions}\n</instructions>'
            avoid = session.avoid_for_place(place)
            if avoid:
                listing = '\n'.join(f'- {front}' for front in avoid)
                text += f'\n\nThese cards already exist. Cover only additional facts visible in the image and do not repeat them:\n{listing}'
            user = [
                {'type': 'text', 'text': text},
                {'type': 'image_url', 'image_url': {'url': anki_visual.image_url(source['path'], index, crop)}},
            ]
            taken = []
            back_image = {**image, 'side': 'back'}

            def accept(raw):
                if len(taken) < anki_visual.CARDS_PER_GRAPHIC:
                    card = graphic_card(raw, place, back_image)
                    if card and session.add_graphic(card):
                        taken.append(card)

            self.ask(GRAPHIC_FORMAT, system, user, anki_visual.CARDS_PER_GRAPHIC, accept)

        self.run_tasks(found[:anki_visual.MAX_GRAPHICS], read)
        return max(0, len(found) - anki_visual.MAX_GRAPHICS)

    def drop_examples(self, session):
        cards, found = list(session.cards), []
        if not cards:
            return
        self.on_progress(phase='checking')

        def check(start):
            part = cards[start:start + REVIEW_CARDS]
            listing = '\n'.join(f'{number}. {card_front(card)} => {(card.get("back") or "")[:REVIEW_ANSWER]}' for number, card in enumerate(part, 1))
            content = self.request(REVIEW_FORMAT, REVIEW_PROMPT, f'<cards>\n{listing}\n</cards>', 100 + 6 * len(part), lambda *_: False)
            reply = anki_scope.parse_reply(content, REVIEW_SCHEMA)
            found.extend(start + number - 1 for number in (reply['example'] if reply else []) if 0 < number <= len(part))

        try:
            self.run_tasks(list(range(0, len(cards), REVIEW_CARDS)), check)
        except CodedError as e:
            if self.stopped or self.finishing:
                raise
            logger.warning('Example check skipped: %s', e.code)
            return
        if len(set(found)) <= len(cards) * MAX_REVIEW_SHARE:
            session.keep(set(range(len(cards))) - set(found))
            self.on_progress(cards_ready=len(session.cards))

    def check_words(self, session, language):
        texts = ['\n'.join(card.get(name) or '' for name in ('text', 'front', 'back', 'term')) for card in session.cards]
        texts = [MATH_RE.sub(' ', plain_cloze(text)).strip() for text in texts]
        source = '\n'.join(passage['text'] for passages in session.chunks for passage in passages)
        items = [(card, text, words) for card, text, words in zip(session.cards, texts, anki_words.suspicious_words(texts, source), strict=True) if words]
        if not items:
            return
        self.on_progress(phase='checking')
        size = anki_words.CARDS_PER_REQUEST

        def check(batch):
            pairs = [(text, words) for _card, text, words in batch]
            content = self.request(anki_words.RESPONSE_FORMAT, anki_words.SYSTEM_PROMPT, anki_words.fix_prompt(pairs, source), 200 + 40 * len(batch), lambda *_: False)
            for fix in anki_words.parse_fixes(content):
                if anki_words.usable_fix(fix, pairs):
                    card = batch[fix['card'] - 1][0]
                    for name in ('text', 'front', 'back', 'term'):
                        if card.get(name):
                            card[name] = anki_words.replace_word(card[name], fix['word'].strip(), fix['replacement'].strip())

        try:
            self.run_tasks([items[i:i + size] for i in range(0, len(items), size)], check)
        except CodedError as e:
            if self.stopped:
                raise
            logger.warning('Word check skipped: %s', e.code)

    def fill_gaps(self, session, ask, everything):
        tasks = []
        for index, passages in enumerate(session.chunks):
            found = [gap for group in anki_gaps.find_gaps([passages], session.known(index)) for gap in group['gaps']]
            if found:
                tasks.append((index, found))
        self.on_progress(phase='gaps')

        def fill(task):
            index, found = task
            by_unit = {}
            for gap in found:
                by_unit.setdefault(gap['unit'], []).append(gap['text'])
            passages = [{**passage, 'text': '\n'.join(by_unit[passage['unit']])} for passage in session.chunks[index] if passage['unit'] in by_unit]
            share = math.ceil(sum(len(passage['text']) for passage in session.chunks[index]) / AUTO_CHARS_PER_CARD * GAP_SHARE)
            ask(index, len(found) + 1 if everything else min(len(found), share), passages, missing=not everything)

        self.run_tasks(tasks, fill)


    def revise(self, card, action, language, passages):
        fields = {'front': card.get('front'), 'back': card.get('back')} if card['type'] == 'basic' else {'text': plain_cloze(card.get('text') or '')}
        count = 2 if action == 'split' else 1
        prompt = f'{user_prompt(passages, [])}\n\n<card>\n{json.dumps(fields, ensure_ascii=False)}\n</card>'
        system = system_prompt(card['type'], language, count) + f' The user already has the card in <card>. {ACTIONS[action]}'
        old, cards = card_key(card), []

        def accept(item):
            made = make_card(card['type'], item, passages)
            if made and len(cards) < count and not is_duplicate(card_key(made), [card_key(other) for other in cards]) and (action != 'similar' or not is_duplicate(card_key(made), [old])):
                cards.append(made)

        if not self.ask(response_format(card['type']), system, prompt, count, accept) or len(cards) < count:
            raise CodedError('err_anki_revise', 'The card could not be changed')
        return cards


class Session:
    def __init__(self, chunks, card_type, existing, limit, on_progress, reverse=False):
        self.chunks, self.card_type, self.limit, self.on_progress = chunks, card_type, limit, on_progress
        self.reverse, self.draft = reverse, False
        self.lock = threading.Lock()
        self.existing = list(existing)
        self.keys = [card_key(card) for card in existing]
        self.fronts = [[] for _ in chunks]
        self.written = [(None, card_front(card)) for card in existing]
        self.cards, self.homes, self.graphics = [], [], []
        self.dry, self.used, self.finished = set(), set(), set()
        self.unreadable = 0
        for card in existing:
            home = next((i for i, passages in enumerate(chunks) if card.get('quote') and locate(card['quote'], passages)), None)
            if home is not None:
                self.fronts[home].append(card_front(card))
                self.written.append((chunks[home][0]['group'], card_front(card)))

    def room(self):
        return self.limit - len(self.cards)

    def accept(self, index, item, passages):
        card = make_card(self.card_type, item, passages, self.reverse)
        with self.lock:
            if not card or self.room() <= 0 or is_duplicate(card_key(card), self.keys):
                return False
            self.keys.append(card_key(card))
            self.cards.append(card)
            self.homes.append(index)
            self.fronts[index].append(card_front(card))
            self.written.append((self.chunks[index][0]['group'], card_front(card)))
            if not self.draft:
                self.on_progress(cards_ready=len(self.cards))
        return True

    def add_graphic(self, card):
        with self.lock:
            if is_duplicate(card_key(card), self.keys):
                return False
            self.keys.append(card_key(card))
            self.graphics.append(card)
            self.on_progress(cards_ready=len(self.cards) + len(self.graphics))
        return True

    def by_weight(self):
        return sorted(range(len(self.cards)), key=lambda i: -self.cards[i]['weight'])

    def keep(self, indexes):
        with self.lock:
            kept = set(indexes)
            self.cards = [card for i, card in enumerate(self.cards) if i in kept]
            self.homes = [home for i, home in enumerate(self.homes) if i in kept]

    def avoid_for(self, index):
        group = self.chunks[index][0]['group']
        with self.lock:
            return list(dict.fromkeys(front for _, front in sorted(self.written, key=lambda item: item[0] == group)))

    def avoid_for_place(self, place):
        with self.lock:
            cards = list(self.existing) + list(self.cards) + list(self.graphics)
        ordered = sorted(
            cards,
            key=lambda card: (
                card.get('source', {}).get('file') == place['file'],
                card.get('source', {}).get('unit') == place['unit'],
            ),
        )
        return list(dict.fromkeys(card_front(card) for card in ordered if card.get('type') != 'occlusion'))[-MAX_AVOID:]

    def saw(self, index, readable, count):
        with self.lock:
            self.unreadable += not readable
            if not readable or not count:
                self.dry.add(index)
            self.used.add(index)
            self.on_progress(parts_seen=len(self.used | self.finished))

    def finish(self, index):
        with self.lock:
            self.finished.add(index)
            self.on_progress(parts_done=[chunk_id(self.chunks[i]) for i in sorted(self.finished)])

    def known(self, index):
        with self.lock:
            return self.existing + [card for card, home in zip(self.cards, self.homes, strict=True) if home == index]

    def ordered(self):
        order = sorted(range(len(self.cards)), key=lambda i: self.homes[i])
        cards = [self.cards[i] for i in order]
        if self.reverse:
            cards = [item for card in cards for item in ([{key: value for key, value in card.items() if key != 'term'}, reversed_card(card)] if card.get('term') else [card])]
        return cards + sorted(self.graphics, key=lambda card: (card['source']['file'], card['source']['unit']))
