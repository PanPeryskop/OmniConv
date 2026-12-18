import json
import os
import unittest
from unittest import mock

from app import create_app
from app.services.llm import DEFAULT_MODEL, DEFAULT_OCR_MODEL, LLMService

SETTINGS = ('LLM_MODEL', 'LLM_TEXT_MODEL', 'LLM_FORMATTING_MODEL', 'LLM_ANKI_MODEL', 'LLM_AGENT_MODEL', 'LLM_OCR_MODEL')


def answer(content):
    response = mock.Mock()
    response.json.return_value = {'output': [{'type': 'reasoning', 'content': 'hidden'}, {'type': 'message', 'content': content}]}
    return response


class ModelSettingsTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in SETTINGS:
            os.environ.pop(name, None)
        cache = mock.patch.dict(LLMService._models_cache, {
            'at': float('inf'), 'checked': True, 'keys': {DEFAULT_MODEL, 'plain/model'}, 'thinkers': frozenset({DEFAULT_MODEL}),
        })
        cache.start()
        self.addCleanup(cache.stop)
        os.environ['OMNICONV_LLM_SWAP'] = '0'

    def sent(self, call, content='ok'):
        with mock.patch('app.services.llm.requests.post', return_value=answer(content)) as post:
            result = call()
        return result, json.loads(post.call_args.kwargs['data'])

    def test_one_setting_changes_every_task_except_ocr(self):
        self.assertEqual(set(LLMService.roles().values()), {DEFAULT_MODEL, DEFAULT_OCR_MODEL})
        os.environ['LLM_MODEL'] = 'plain/model'
        roles = LLMService.roles()
        self.assertEqual(roles.pop('ocr'), DEFAULT_OCR_MODEL)
        self.assertEqual(set(roles.values()), {'plain/model'})

    def test_older_settings_still_win_for_their_task(self):
        os.environ.update(LLM_MODEL='main', LLM_TEXT_MODEL='text', LLM_FORMATTING_MODEL='format', LLM_ANKI_MODEL='cards', LLM_OCR_MODEL='eyes')
        self.assertEqual(LLMService.roles(), {'text': 'text', 'formatting': 'format', 'agent': 'text', 'anki': 'cards', 'ocr': 'eyes'})
        os.environ['LLM_AGENT_MODEL'] = 'agent'
        self.assertEqual(LLMService.agent_model(), 'agent')

    def test_empty_settings_count_as_missing(self):
        os.environ.update(LLM_MODEL='', LLM_TEXT_MODEL='', LLM_OCR_MODEL='')
        self.assertEqual((LLMService.text_model(), LLMService.ocr_model()), (DEFAULT_MODEL, DEFAULT_OCR_MODEL))

    def test_thinking_is_turned_off_only_for_models_that_have_it(self):
        service = LLMService()
        _, payload = self.sent(lambda: service.correct_text('tekst'))
        self.assertEqual((payload['reasoning'], payload['presence_penalty']), ('off', 0))
        os.environ['LLM_MODEL'] = 'plain/model'
        _, payload = self.sent(lambda: service.correct_text('tekst'))
        self.assertNotIn('reasoning', payload)

    def test_hidden_thoughts_do_not_reach_the_result(self):
        result, payload = self.sent(lambda: LLMService().clean_name('umowa_v2_FINAL.pdf'), 'Umowa')
        self.assertEqual(result, 'Umowa')
        self.assertIn('umowa_v2_FINAL.pdf', payload['input'])

    def test_settings_page_groups_tasks_by_model(self):
        client = create_app().test_client()
        models = client.get('/api/settings').get_json()['data']['lm_studio']['models']
        self.assertEqual([(m['roles'], m['model'], m['status']) for m in models], [
            (['text', 'formatting', 'agent', 'anki'], DEFAULT_MODEL, 'ok'),
            (['ocr'], DEFAULT_OCR_MODEL, 'llm_model_missing'),
        ])


if __name__ == '__main__':
    unittest.main()
