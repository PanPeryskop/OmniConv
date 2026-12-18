import html
import requests
import json
import logging
import os
import base64
import threading
from contextlib import contextmanager
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_OCR_MODEL = 'qwen/qwen3-vl-8b'
DEFAULT_MODEL = 'google/gemma-4-26b-a4b-qat'


def chosen_model(setting=None) -> str:
    return (setting and os.environ.get(setting)) or os.environ.get('LLM_MODEL') or DEFAULT_MODEL


class LLMService:
    OFFLINE_RETRY_SECONDS = 5.0

    _models_cache = {'at': 0.0, 'keys': None, 'checked': False, 'thinkers': frozenset()}
    _models_lock = threading.Lock()
    _usage = {}
    _usage_lock = threading.Lock()
    _swap_lock = threading.Lock()

    def __init__(self, api_url=None):
        url = api_url or os.environ.get('LMSTUDIO_API_URL', 'http://127.0.0.1:1234/api/v1/chat')
        self.api_url = url.replace('//localhost', '//127.0.0.1', 1)

    @staticmethod
    def ocr_model() -> str:
        return os.environ.get('LLM_OCR_MODEL') or DEFAULT_OCR_MODEL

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

    @classmethod
    @contextmanager
    def using(cls, model_key):
        if not model_key:
            yield
            return
        key = cls().resolve_model(model_key)
        with cls._usage_lock:
            cls._usage[key] = cls._usage.get(key, 0) + 1
        try:
            yield
        finally:
            with cls._usage_lock:
                cls._usage[key] -= 1
                if cls._usage[key] <= 0:
                    del cls._usage[key]

    @classmethod
    def busy_models(cls) -> set:
        with cls._usage_lock:
            return set(cls._usage)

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
            busy = self.busy_models()
            for key, instance_id in loaded:
                if key == target or key not in managed or key in busy:
                    continue
                try:
                    requests.post(f"{self.base_url}/api/v1/models/unload", json={'instance_id': instance_id}, timeout=30)
                    logger.info("Unloaded %s from LM Studio to make room for %s", key, target)
                except Exception as e:
                    logger.warning("Could not unload %s: %s", key, e)

    def available_models(self, max_age: float = 30.0):
        import time
        cache = LLMService._models_cache
        with LLMService._models_lock:
            ttl = max_age if cache['keys'] is not None else min(max_age, self.OFFLINE_RETRY_SECONDS)
            if cache['checked'] and time.time() - cache['at'] < ttl:
                return cache['keys']
            keys, thinkers = None, frozenset()
            try:
                base = self.api_url.rsplit('/api/', 1)[0]
                response = requests.get(f"{base}/api/v1/models", timeout=1.5)
                response.raise_for_status()
                found = [m for m in response.json().get('models', []) if m.get('key')]
                keys = {m['key'] for m in found}
                thinkers = frozenset(
                    m['key'] for m in found
                    if 'off' in (((m.get('capabilities') or {}).get('reasoning') or {}).get('allowed_options') or ())
                )
            except Exception:
                keys, thinkers = None, frozenset()
            cache.update(at=time.time(), keys=keys, checked=True, thinkers=thinkers)
            return keys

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

    @staticmethod
    def reply_text(result) -> str:
        return next((item.get('content', '').strip() for item in result.get('output') or [] if item.get('type') == 'message'), '')

    def _send_request(self, payload):
        if payload.get('model'):
            payload = dict(payload, model=self.resolve_model(payload['model']))
            if self.can_think(payload['model']):
                payload['reasoning'] = 'off'
        try:
            with LLMService.using(payload.get('model')):
                self.ensure_model_ready(payload.get('model'))
                response = requests.post(
                    self.api_url,
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(payload),
                    timeout=1800
                )
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"LLM request failed: {str(e)}")
            raise e

    def correct_text(self, text: str, output_format: str = 'txt') -> Optional[str]:
        if not text or not text.strip():
            return text

        system_prompt = "You are a specialized post-OCR text correction assistant. Fix OCR errors, typos, and formatting inconsistencies."
        
        if output_format == 'md':
            system_prompt += (
                " Format the output as proper Markdown. Use # for main headings, ## for subheadings, "
                "- for bullet lists, 1. for numbered lists, **bold** and *italic* for emphasis, "
                "| table | syntax | for tables. Structure content logically. Do NOT add HTML tags."
            )
        elif output_format in ['txt', 'docx', 'pdf']:
            system_prompt += " Output ONLY plain text. Maintain original layout and spacing. Do NOT use Markdown or HTML."
        else:
            system_prompt += " Maintain original meaning and structure. Output ONLY the corrected text."

        payload = {
            "model": self.formatting_model(),
            "system_prompt": system_prompt,
            "input": text,
            "temperature": 0.3,
            "stream": False,
            "presence_penalty": 0,
        }

        try:
            return self.reply_text(self._send_request(payload)) or None
        except Exception as e:
            logger.warning('Text correction failed: %s', e)
        return None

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

    @staticmethod
    def _plain_html(text: str) -> str:
        body = html.escape(text).replace('\n', '<br>')
        return f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body><p>{body}</p></body></html>'

    def generate_html(self, text: str, theme: str = 'light', css_limit: int = None) -> str:
        if not text or not text.strip():
            return "<html><body></body></html>"

        if theme == 'dark':
             theme_prompt = "Use a DARK THEME (dark background #1a1a1a, light text #e0e0e0)."
        else:
             theme_prompt = "Use a LIGHT THEME (white background, dark text)."

        css_limit_instruction = ""
        if css_limit:
            css_limit_instruction = f"IMPORTANT: Limit the CSS styles to approximately {css_limit} characters. Prioritize essential layout and typography."

        prompt = (
            "Convert the provided text into clean, semantically correct HTML5. "
            "Use appropriate tags (h1, h2, p, ul, li, etc.). "
            f"CRITICAL: Add a <style> block in the <head> with CSS to make the document look simple, modern, and beautiful. {theme_prompt} "
            f"{css_limit_instruction} "
            "(e.g., proper typography, comfortable spacing, clean layout). "
            "Do NOT use frameworks. Do NOT use extensive styling. "
            "Format the output as a full HTML document (<!DOCTYPE html>...). "
            "Output ONLY the raw HTML code. Do NOT wrap in markdown code blocks."
            "Keep css reasonable length it cannot be too long. too be honest shorter the better"
        )

        payload = {
            "model": self.formatting_model(),
            "system_prompt": prompt,
            "input": text,
            "temperature": 0.3,
            "stream": False
        }

        try:
            page = self.reply_text(self._send_request(payload))
            if not page:
                return self._plain_html(text)

            return page.removeprefix("```html").removeprefix("```").removesuffix("```").strip()

        except Exception:
            return self._plain_html(text)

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
                        "data_url": f"data:image/jpeg;base64,{base64_image}"
                    }
                ],
                "temperature": 0.1,
                "stream": False
            }

            return self.reply_text(self._send_request(payload))

        except Exception as e:
            print(f"LLM Image generation failed: {str(e)}")
            raise e
