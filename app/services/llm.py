import requests
import json
import logging
import mimetypes
import os
import base64
import threading
import time
from typing import Optional

from . import machine, model_plan
from .llm_queue import MODEL_QUEUE, TurnCancelled
from .settings import settings

logger = logging.getLogger(__name__)

DEFAULT_API_URL = 'http://127.0.0.1:1234/api/v1/chat'
DEFAULT_OCR_MODEL = model_plan.DEFAULT_OCR_MODEL
DEFAULT_MODEL = model_plan.DEFAULT_MODEL
IMAGE_REQUEST_CHARS = 8000
CONNECT_SECONDS = 5
ANSWER_SECONDS = 600
PART_CHARS = 6000
CORRECTION_PROMPT = 'You are a specialized post-OCR text correction assistant. Fix OCR errors, typos, and formatting inconsistencies.'
CORRECTION_FORMATS = {
    'md': (
        ' Format the output as proper Markdown. Use # for main headings, ## for subheadings, '
        '- for bullet lists, 1. for numbered lists, **bold** and *italic* for emphasis, '
        '| table | syntax | for tables. Structure content logically. Do NOT add HTML tags.'
    ),
    'html': (
        ' Return the text as a clean, semantic HTML5 fragment. Use h1, h2, p, ul, ol, li, table, strong and em. '
        'Do NOT add html, head, body, style or script tags, classes or inline styles. Output ONLY the raw HTML, no code fences.'
    ),
    'txt': ' Output ONLY plain text. Maintain original layout and spacing. Do NOT use Markdown or HTML.',
}


def chosen_model(setting=None) -> str:
    named = (setting and os.environ.get(setting)) or os.environ.get('LLM_MODEL')
    if named:
        return named
    installed = LLMService().remembered_models()[0]
    if installed is None:
        return DEFAULT_MODEL
    computer = machine.hardware()
    return model_plan.main_model(computer.card_gb, computer.ram_gb, installed, settings.get('machine_level', 'auto')) or DEFAULT_MODEL


def cut_text(text: str, limit: int) -> tuple:
    if len(text) <= limit:
        return text, '', ''
    line, word = text.rfind('\n', limit // 2, limit), text.rfind(' ', 1, limit)
    at = line if line > 0 else word
    return (text[:at], text[at], text[at + 1:]) if at > 0 else (text[:limit], '', text[limit:])


def text_parts(text: str, limit: int = PART_CHARS) -> list:
    parts = []
    for paragraph in text.split('\n\n'):
        glue, rest = '\n\n', paragraph
        while True:
            piece, gap, rest = cut_text(rest, limit)
            if parts and len(parts[-1][1]) + len(glue) + len(piece) <= limit:
                parts[-1][1] += glue + piece
            else:
                parts.append([glue, piece])
            if not rest:
                break
            glue = gap
    return [(glue, part) for glue, part in parts if part.strip()]


class LLMService:
    OFFLINE_RETRY_SECONDS = 5.0

    _models_cache = {'at': 0.0, 'keys': None, 'checked': False, 'thinkers': frozenset(), 'seers': frozenset(), 'last': (None, frozenset())}
    _models_lock = threading.Lock()
    _look_lock = threading.Lock()
    _swap_lock = threading.Lock()

    def __init__(self, api_url=None, stopped=None):
        self.stopped = stopped
        url = api_url or os.environ.get('LMSTUDIO_API_URL', DEFAULT_API_URL)
        self.api_url = url.replace('//localhost', '//127.0.0.1', 1)

    @staticmethod
    def ocr_model() -> str:
        if os.environ.get('LLM_OCR_MODEL'):
            return os.environ['LLM_OCR_MODEL']
        installed, seers = LLMService().remembered_models()
        if installed is None:
            return DEFAULT_OCR_MODEL
        computer = machine.hardware()
        level = settings.get('machine_level', 'auto')
        return model_plan.sight_model(chosen_model(), computer.card_gb, computer.ram_gb, installed, seers, level) or DEFAULT_OCR_MODEL

    @staticmethod
    def formatting_model() -> str:
        return chosen_model('LLM_FORMATTING_MODEL')

    @staticmethod
    def text_model() -> str:
        return chosen_model('LLM_TEXT_MODEL')

    @staticmethod
    def anki_model() -> str:
        return chosen_model('LLM_ANKI_MODEL')

    @staticmethod
    def agent_model() -> str:
        return os.environ.get('LLM_AGENT_MODEL') or LLMService.text_model()

    @classmethod
    def roles(cls) -> dict:
        return {
            'text': cls.text_model(),
            'formatting': cls.formatting_model(),
            'agent': cls.agent_model(),
            'anki': cls.anki_model(),
            'ocr': cls.ocr_model(),
        }

    @property
    def base_url(self) -> str:
        return self.api_url.rsplit('/api/', 1)[0]

    def models_info(self):
        try:
            response = requests.get(f"{self.base_url}/api/v1/models", timeout=2)
            response.raise_for_status()
            return response.json().get('models', [])
        except Exception:
            return None

    def instances(self):
        models = self.models_info()
        if models is None:
            return None
        return [
            (model['key'], instance)
            for model in models
            for instance in model.get('loaded_instances') or []
            if model.get('key') and instance.get('id')
        ]

    def loaded_instances(self):
        found = self.instances()
        return None if found is None else [(key, instance['id']) for key, instance in found]

    def context_sizes(self):
        return [(key, (instance.get('config') or {}).get('context_length')) for key, instance in self.instances() or []]

    def sees_images(self, model):
        info = next((item for item in self.models_info() or () if item.get('key') == self.resolve_model(model)), None)
        return (info.get('capabilities') or {}).get('vision') if info else None

    def parallel_requests(self, model_key: str) -> int:
        limits = [(instance.get('config') or {}).get('parallel') for key, instance in self.instances() or [] if key == model_key]
        return max((limit for limit in limits if isinstance(limit, int)), default=1)

    def ensure_model_ready(self, model_key: str):
        if not model_key or os.environ.get('OMNICONV_LLM_SWAP', '1') == '0':
            return
        target = self.resolve_model(model_key)
        with LLMService._swap_lock:
            loaded = self.loaded_instances()
            if not loaded or any(key == target for key, _ in loaded):
                return
            managed = {self.resolve_model(model) for model in self.roles().values()}
            busy = MODEL_QUEUE.running_models()
            for key, instance_id in loaded:
                if key == target or key not in managed or key in busy:
                    continue
                try:
                    requests.post(f"{self.base_url}/api/v1/models/unload", json={'instance_id': instance_id}, timeout=30)
                    logger.info("Unloaded %s from LM Studio to make room for %s", key, target)
                except Exception as e:
                    logger.warning("Could not unload %s: %s", key, e)

    def available_models(self, max_age: float = 30.0):
        cache = LLMService._models_cache
        with LLMService._models_lock:
            ttl = max_age if cache['keys'] is not None else min(max_age, self.OFFLINE_RETRY_SECONDS)
            if cache['checked'] and time.time() - cache['at'] < ttl:
                return cache['keys']
            found = self.ask_for_models()
            self.keep_models(found)
            return found['keys']

    def ask_for_models(self) -> dict:
        try:
            response = requests.get(f"{self.base_url}/api/v1/models", timeout=1.5)
            response.raise_for_status()
            found = [m for m in response.json().get('models', []) if m.get('key')]
            return {
                'keys': {m['key'] for m in found},
                'thinkers': frozenset(
                    m['key'] for m in found
                    if 'off' in (((m.get('capabilities') or {}).get('reasoning') or {}).get('allowed_options') or ())
                ),
                'seers': frozenset(m['key'] for m in found if (m.get('capabilities') or {}).get('vision')),
            }
        except Exception:
            return {'keys': None, 'thinkers': frozenset(), 'seers': frozenset()}

    @staticmethod
    def keep_models(found):
        cache = LLMService._models_cache
        cache.update(at=time.time(), checked=True, **found)
        if found['keys'] is not None:
            cache['last'] = (found['keys'], found['seers'])

    def remembered_models(self, max_age: float = 30.0) -> tuple:
        cache = LLMService._models_cache
        fresh = max_age if cache['keys'] is not None else self.OFFLINE_RETRY_SECONDS
        if not cache['checked'] or time.time() - cache['at'] > fresh:
            self.look_in_background()
        return (cache['keys'], cache['seers']) if cache['keys'] is not None else cache['last']

    def look_in_background(self):
        if not LLMService._look_lock.acquire(blocking=False):
            return
        before = LLMService._models_cache['at']

        def look():
            try:
                found = self.ask_for_models()
                with LLMService._models_lock:
                    if LLMService._models_cache['at'] == before:
                        self.keep_models(found)
            finally:
                LLMService._look_lock.release()

        threading.Thread(target=look, daemon=True, name='lm-models').start()

    def seers(self) -> frozenset:
        return (self.available_models() or set()) & LLMService._models_cache['seers']

    def resolve_model(self, model_key: str) -> str:
        keys = self.available_models() or set()
        if model_key in keys:
            return model_key
        short = model_key.split('/')[-1].lower()
        for key in sorted(keys):
            if key.split('/')[-1].lower() == short:
                return key
        return model_key

    def can_think(self, model_key: str) -> bool:
        key = self.resolve_model(model_key)
        return key in (LLMService._models_cache.get('thinkers') or ())

    def model_status(self, model_key: str, max_age: float = 30.0) -> str:
        keys = self.available_models(max_age)
        if keys is None:
            return 'llm_offline'
        return 'ok' if self.resolve_model(model_key) in keys else 'llm_model_missing'

    def chosen_status(self, choose, max_age: float = 30.0) -> tuple:
        model = choose()
        status = self.model_status(model, max_age)
        newer = choose() if status == 'llm_model_missing' else model
        return (status, model) if newer == model else (self.model_status(newer, max_age), newer)

    @staticmethod
    def reply_text(result) -> str:
        return next((item.get('content', '').strip() for item in result.get('output') or [] if item.get('type') == 'message'), '')

    def _send_request(self, payload):
        if payload.get('model'):
            payload = dict(payload, model=self.resolve_model(payload['model']))
            if self.can_think(payload['model']):
                payload['reasoning'] = 'off'
        try:
            given = payload.get('input')
            size = len(given) if isinstance(given, str) else IMAGE_REQUEST_CHARS
            with MODEL_QUEUE.turn(payload.get('model'), size=size, slots=self.parallel_requests(payload.get('model')), stopped=self.stopped):
                self.ensure_model_ready(payload.get('model'))
                if self.stopped:
                    return self._streamed(payload)
                response = requests.post(
                    self.api_url,
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(payload),
                    timeout=(CONNECT_SECONDS, ANSWER_SECONDS)
                )
            response.raise_for_status()
            return response.json()
        except TurnCancelled:
            raise
        except Exception as e:
            logger.warning('Model request failed: %s', e)
            raise

    def _streamed(self, payload):
        with requests.post(self.api_url, json={**payload, 'stream': True}, stream=True, timeout=(CONNECT_SECONDS, ANSWER_SECONDS)) as response:
            response.raise_for_status()
            if 'text/event-stream' not in response.headers.get('Content-Type', ''):
                return response.json()
            for line in response.iter_lines():
                if self.stopped():
                    raise TurnCancelled()
                if not line.startswith(b'data:'):
                    continue
                event = json.loads(line[5:])
                if event.get('type') == 'chat.end':
                    return event['result']
                if event.get('type') == 'error':
                    raise requests.RequestException(str(event.get('error'))[:300])
        raise requests.ConnectionError('The answer ended too early')

    def correct_text(self, text: str, output_format: str = 'txt') -> Optional[str]:
        if not text or not text.strip():
            return text
        payload = {
            'model': self.formatting_model(),
            'system_prompt': CORRECTION_PROMPT + CORRECTION_FORMATS.get(output_format, CORRECTION_FORMATS['txt']),
            'temperature': 0.3,
            'stream': False,
            'presence_penalty': 0,
        }
        answers = []
        try:
            for glue, part in text_parts(text):
                answers.append((glue, self.reply_text(self._send_request({**payload, 'input': part}))))
        except TurnCancelled:
            return None
        except Exception as e:
            logger.warning('Text correction failed: %s', e)
            return None
        if not all(answer for _, answer in answers):
            return None
        return ''.join(answer if number == 0 else glue + answer for number, (glue, answer) in enumerate(answers))

    def clean_name(self, filename: str) -> str:
        prompt = (
            f"You are a file renamer. Extract a clean, highly readable, and professional title from this raw filename: '{filename}'. "
            "Remove generic phrases like 'official music video', random alphanumeric strings, hashes, IDs, 'hd', '1080p', underscores, and extensions. "
            "Keep author/artist names if present. Return ONLY the clean name, nothing else. DO NOT return the extension."
        )
        payload = {
            "model": self.formatting_model(),
            "system_prompt": "You are a smart filename cleaner.",
            "input": prompt,
            "temperature": 0.1,
            "stream": False
        }
        return self.reply_text(self._send_request(payload)) or filename

    def generate_from_image(self, image_path: str, prompt: str = None) -> str:
        if not prompt:
            prompt = "Transcribe the text from this image exactly as it appears."

        try:
            with open(image_path, "rb") as image_file:
                base64_image = base64.b64encode(image_file.read()).decode('utf-8')

            full_prompt = (
                f"{prompt}\n\n"
                "Ensure outstanding formatting. If outputting Markdown, use proper headers, lists, and tables. "
                "If outputting HTML, ensure semantic tags. "
                "Do not include any conversational filler."
            )

            payload = {
                "model": self.ocr_model(),
                "input": [
                    {
                        "type": "text",
                        "content": full_prompt
                    },
                    {
                        "type": "image",
                        "data_url": f"data:{mimetypes.guess_type(image_path)[0] or 'image/jpeg'};base64,{base64_image}"
                    }
                ],
                "temperature": 0.1,
                "stream": False
            }

            return self.reply_text(self._send_request(payload))

        except Exception as e:
            logger.warning('Model could not read the image: %s', e)
            raise
