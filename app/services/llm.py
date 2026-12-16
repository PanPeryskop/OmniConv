import requests
import json
import logging
import os
import base64
import threading
from contextlib import contextmanager

logger = logging.getLogger(__name__)

DEFAULT_OCR_MODEL = 'qwen/qwen3-vl-8b'
DEFAULT_FORMATTING_MODEL = 'ministral-3-8b-instruct-2512'
DEFAULT_TEXT_MODEL = 'ministral-3-8b-instruct-2512'
DEFAULT_ANKI_MODEL = 'google/gemma-4-26b-a4b-qat'


class LLMService:
    OFFLINE_RETRY_SECONDS = 5.0

    _models_cache = {'at': 0.0, 'keys': None, 'checked': False}
    _models_lock = threading.Lock()
    _usage = {}
    _usage_lock = threading.Lock()
    _swap_lock = threading.Lock()

    def __init__(self, api_url=None):
        url = api_url or os.environ.get('LMSTUDIO_API_URL', 'http://127.0.0.1:1234/api/v1/chat')
        self.api_url = url.replace('//localhost', '//127.0.0.1', 1)

    @staticmethod
    def ocr_model() -> str:
        return os.environ.get('LLM_OCR_MODEL', DEFAULT_OCR_MODEL)

    @staticmethod
    def formatting_model() -> str:
        return os.environ.get('LLM_FORMATTING_MODEL', DEFAULT_FORMATTING_MODEL)

    @staticmethod
    def text_model() -> str:
        return os.environ.get('LLM_TEXT_MODEL', DEFAULT_TEXT_MODEL)

    @staticmethod
    def anki_model() -> str:
        return os.environ.get('LLM_ANKI_MODEL') or DEFAULT_ANKI_MODEL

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

    def loaded_instances(self):
        try:
            response = requests.get(f"{self.base_url}/api/v1/models", timeout=2)
            response.raise_for_status()
        except Exception:
            return None
        return [
            (model.get('key'), instance.get('id'))
            for model in response.json().get('models', [])
            for instance in model.get('loaded_instances') or []
            if model.get('key') and instance.get('id')
        ]

    def ensure_model_ready(self, model_key: str):
        if not model_key or os.environ.get('OMNICONV_LLM_SWAP', '1') == '0':
            return
        target = self.resolve_model(model_key)
        with LLMService._swap_lock:
            loaded = self.loaded_instances()
            if not loaded or any(key == target for key, _ in loaded):
                return
            managed = {self.resolve_model(m) for m in (self.ocr_model(), self.formatting_model(), self.text_model(), self.anki_model())}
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
            keys = None
            try:
                base = self.api_url.rsplit('/api/', 1)[0]
                response = requests.get(f"{base}/api/v1/models", timeout=1.5)
                response.raise_for_status()
                keys = {m.get('key') for m in response.json().get('models', []) if m.get('key')}
            except Exception:
                keys = None
            cache['at'], cache['keys'], cache['checked'] = time.time(), keys, True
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

    def model_status(self, model_key: str, max_age: float = 30.0) -> str:
        keys = self.available_models(max_age)
        if keys is None:
            return 'llm_offline'
        return 'ok' if self.resolve_model(model_key) in keys else 'llm_model_missing'

    def _send_request(self, payload):
        if payload.get('model'):
            payload = dict(payload, model=self.resolve_model(payload['model']))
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

    def correct_text(self, text: str, output_format: str = 'txt') -> str:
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
            "model": os.environ.get("LLM_FORMATTING_MODEL", "ministral-3-8b-instruct-2512"), 
            "system_prompt": system_prompt,
            "input": text,
            "temperature": 0.3,
            "stream": False,
            "presence_penalty": 0.6,
        }

        try:
            result = self._send_request(payload)
            if 'output' in result and len(result['output']) > 0:
                for item in result['output']:
                    if item.get('type') == 'message':
                        return item['content'].strip()
            return text
        except Exception:
            return text

    def translate_text(self, text: str, target_language: str) -> str:
        if not text or not text.strip() or not target_language:
            return text
            
        system_prompt = (
            f"You are a professional translator. Translate the following text into {target_language}. "
            "Preserve the original tone, style, and formatting. "
            "CRITICAL: Output ONLY the translated text. Do NOT add ANY explanations, notes, or conversational filler. "
            "Do NOT say 'Here is the translation'. Just output the text."
        )
        
        payload = {
            "model": os.environ.get("LLM_TEXT_MODEL", "ministral-3-8b-instruct-2512"),
            "system_prompt": system_prompt,
            "input": text,
            "temperature": 0.3,
            "stream": False
        }
        
        try:
            result = self._send_request(payload)
            if 'output' in result and len(result['output']) > 0:
                for item in result['output']:
                    if item.get('type') == 'message':
                        content = item['content'].strip()
                        # Simple check to remove potential conversational prefixes
                        if content.startswith("**") and "**" in content[2:]:
                             content = content.split("**", 2)[-1].strip()
                        if content.lower().startswith("here is the translation"):
                            content = content.split(":", 1)[-1].strip()
                        return content
            return text
        except Exception:
            return text

    def prep_text_for_audio(self, text: str) -> str:
        if not text or not text.strip(): return ""
        
        system_prompt = (
            "You are an expert editor preparing text for an audiobook. "
            "Your task is to CLEAN and NORMALIZE the text for Text-to-Speech.\n"
            "If the input is an error message, just output it as is.\n"
            "output ONLY the result. Do NOT explain what you did.\n"
            "RULES:\n"
            "1. Remove page numbers, headers, footers, and citation markers.\n"
            "2. Fix broken line breaks within sentences.\n"
            "3. Remove URLs and non-narrative artifacts.\n"
            "4. Expand abbreviations (e.g. 'St.' -> 'Saint').\n"
            "CRITICAL: Output ONLY the clean, narrative text. Do NOT start with 'Here is the cleaned text'. "
            "Do NOT list changes made. Just give the text."
        )
        
        payload = {
            "model": os.environ.get("LLM_FORMATTING_MODEL", "ministral-3-8b-instruct-2512"),
            "system_prompt": system_prompt,
            "input": text,
            "temperature": 0.1,
            "stream": False
        }
        
        try:
            result = self._send_request(payload)
            if 'output' in result and len(result['output']) > 0:
                for item in result['output']:
                    if item.get('type') == 'message':
                        return item['content'].strip()
            return text
        except Exception:
            return text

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
            "model": os.environ.get("LLM_FORMATTING_MODEL", "ministral-3-8b-instruct-2512"), 
            "system_prompt": prompt,
            "input": text,
            "temperature": 0.3,
            "stream": False
        }

        try:
            result = self._send_request(payload)
            html = ""
            if 'output' in result and len(result['output']) > 0:
                for item in result['output']:
                    if item.get('type') == 'message':
                        html = item['content'].strip()
                        break
            
            if not html:
                return f"<html><body><p>{text}</p></body></html>"

            if html.startswith("```html"): html = html[7:]
            if html.startswith("```"): html = html[3:]
            if html.endswith("```"): html = html[:-3]
            return html.strip()

        except Exception:
            return f"<html><body><p>{text.replace(chr(10), '<br>')}</p></body></html>"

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
                "model": os.environ.get("LLM_OCR_MODEL", "qwen/qwen3-vl-8b"),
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

            result = self._send_request(payload)
            if 'output' in result and len(result['output']) > 0:
                for item in result['output']:
                    if item.get('type') == 'message':
                        return item['content'].strip()
            return ""

        except Exception as e:
            print(f"LLM Image generation failed: {str(e)}")
            raise e

    def chat_with_context(self, message: str, previous_response_id: str = None):
        system_msg = None
        if not previous_response_id:
            context = self._get_project_context()
            system_msg = (
                "You are the OmniConv Project Assistant. You are an expert software engineer working on this specific project. "
                "You have full knowledge of the project structure and key files provided below. "
                "Answer questions about the codebase, features, and implementation details accurately. "
                "Note: The system supports two OCR engines: RapidOCR (fast, local, default) and Qwen 3-VL via LM Studio, with optional AI text correction. "
                "Be helpful, concise, and professional.\n\n"
                f"PROJECT CONTEXT:\n{context}"
            )

        payload = {
            "model": os.environ.get("LLM_TEXT_MODEL", "ministral-3-8b-instruct-2512"), 
            "input": message,
            "temperature": 0.7,
            "stream": True,
            "store": True
        }
        
        if system_msg:
            payload["system_prompt"] = system_msg
        
        if previous_response_id:
            payload["previous_response_id"] = previous_response_id

        try:
            self.ensure_model_ready(payload["model"])
            with LLMService.using(payload["model"]), requests.post(self.api_url, json=payload, stream=True, timeout=1800) as response:
                response.raise_for_status()
                
                for line in response.iter_lines():
                    if line:
                        line = line.decode('utf-8')
                        if line.startswith("data: "):
                            json_str = line[6:]
                            if json_str.strip() == "[DONE]":
                                break
                            try:
                                data = json.loads(json_str)
\
                                
                                content = ""
                                if "choices" in data:
                                    delta = data["choices"][0].get("delta", {})
                                    content = delta.get("content", "")
                                    
                                if not content and "content" in data:
                                    content = data["content"]
                                    
                                if content:
                                    yield content
                                    
                            except json.JSONDecodeError:
                                pass
                                
        except Exception as e:
            yield f"Error: {str(e)}"

    def generate_dialogue_stream(self, prompt: str, mode: str = "dialogue", character_count: int = 2):
        if mode == "story":
            system_prompt = (
                "You are a creative storyteller. Write a compelling short story or monologue based on the user's prompt. "
                "The output should be a single cohesive text suitable for a voiceover or audiobook. "
                "Do NOT use script format (Character: Line). Write in standard prose. "
                "Keep it engaging and within 200-300 words unless specified otherwise."
            )
        elif mode == "description":
            system_prompt = (
                "You are an expert audio director. Create a detailed voice description for a text-to-speech AI. "
                "Based on the user's input/context, describe the speaker's gender, age, tone, emotion, pace, and accent. "
                "Keep it concise (1-2 sentences). Example: 'A raspy, elderly male voice, speaking slowly with a hint of melancholy.'"
            )
        elif mode == "character_profiles":
            system_prompt = (
                "You are an expert casting director. Given a script or scene description, analyze the characters and propose detailed voice descriptions for a TTS engine. "
                "Format the output strictly as:\n"
                "Character Name: Voice Description\n"
                "Character Name: Voice Description\n"
                "Include details like gender, age, accent, tone, pitch, and emotion. Keep descriptions concise (under 20 words).\n"
                "CRITICAL: Do NOT write any dialogue lines. Do NOT write a script. ONLY write the voice descriptions."
            )
        else:
            system_prompt = (
                f"You are an expert scriptwriter for audio dramas. Write a compelling, natural dialogue based on the user's prompt. "
                f"The scene involves exactly {character_count} characters. "
                "Format the output strictly as follows:\n"
                "Character Name: [Dialogue line]\n"
                "Character Name: [Dialogue line]\n\n"
                "Do NOT include scene descriptions, parentheticals, or actions (e.g., *laughs*, (sighs)). "
                "Focus purely on the spoken words. "
                "Keep the dialogue engaging, with distinct character voices. "
                "Ensure the conversation flows logically and has a clear beginning, middle, and end."
            )

        payload = {
            "model": os.environ.get("LLM_TEXT_MODEL", "ministral-3-8b-instruct-2512"),
            "system_prompt": system_prompt,
            "input": prompt,
            "temperature": 0.7,
            "stream": True
        }

        try:
            self.ensure_model_ready(payload["model"])
            with LLMService.using(payload["model"]), requests.post(self.api_url, json=payload, stream=True, timeout=1800) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if line:
                        line = line.decode('utf-8')
                        if line.startswith("data: "):
                            json_str = line[6:]
                            if json_str.strip() == "[DONE]": break
                            try:
                                data = json.loads(json_str)
                                content = ""
                                if "choices" in data:
                                    delta = data["choices"][0].get("delta", {})
                                    content = delta.get("content", "")
                                if not content and "content" in data:
                                    content = data["content"]
                                if content: yield content
                            except json.JSONDecodeError: pass
        except Exception as e:
            yield f"Error: {str(e)}"

    def generate_dialogue(self, prompt: str, character_count: int = 2) -> str:
        full_text = ""
        for chunk in self.generate_dialogue_stream(prompt, character_count):
             if not chunk.startswith("Error:"):
                 full_text += chunk
        return full_text

    def _get_project_context(self) -> str:
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        context = []
        
        ignore_dirs = {'.git', '__pycache__', 'venv', '.venv', 'env', '.env', 'node_modules', '.idea', '.vscode', 'upload', 'output', 'brain', 'Lib', 'site-packages', 'Scripts', 'Include'}
        ignore_files = {'.DS_Store', 'Thumbs.db', 'package-lock.json'}
        
        context.append("File Structure:")
        for root, dirs, files in os.walk(project_root):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            rel_path = os.path.relpath(root, project_root)
            if rel_path == '.': rel_path = ''
            
            for f in files:
                if f in ignore_files: continue
                context.append(os.path.join(rel_path, f))

        key_files = ['pyproject.toml', 'app/routes/api.py', 'app/services/ocr.py']
        context.append("\nKey File Contents:")
        for kf in key_files:
            kf_path = os.path.join(project_root, kf)
            if os.path.exists(kf_path):
                try:
                    with open(kf_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                        if len(content) > 2000: content = content[:2000] + "...[TRUNCATED]"
                        context.append(f"--- {kf} ---\n{content}\n")
                except:
                    pass
                    
        return "\n".join(context)
