"""Provider-switch and request-contract tests; network is always mocked."""
import json
import os
import time
import unittest
from unittest.mock import patch

import editorial_v332 as E
import groq_transport_v27 as G
from ai_rewriter import AIRewriterError
from test_v332_gemini_first import Store, gemini_answer


class SharedRequests(unittest.TestCase):
    def test_same_contract_and_independent_budgets(self):
        with patch.dict(os.environ, {'GROQ_MAX_COMPLETION_TOKENS': '1800',
                                     'GEMINI_MAX_OUTPUT_TOKENS': '3000'}):
            a = E.make_payload('رویترز: پرواز لغو شد.', provider='gemini')
            b = E.make_payload('رویترز: پرواز لغو شد.', provider='groq')
        for field in ('system', 'prompt', 'format'):
            self.assertEqual(a[field], b[field])
        self.assertEqual(b['options']['num_predict'], 1800)
        self.assertEqual(a['options']['num_predict'], 3000)

    def test_groq_json_mode_includes_full_schema(self):
        with patch.dict(os.environ, {'GROQ_MODEL': 'openai/gpt-oss-120b'}):
            body = G.build_request(E.make_payload('خبر', provider='groq'))
        content = body['messages'][-1]['content']
        schema = json.loads(content.split('Output JSON schema (all required fields must be present):\n')[1])
        self.assertEqual(schema['properties']['blocks']['items']['properties']['kind']['enum'],
                         ['paragraph', 'quote', 'quote_point'])
        self.assertEqual(body['response_format'], {'type': 'json_object'})
        self.assertFalse(body['include_reasoning'])
        self.assertLessEqual(body['max_completion_tokens'], 4096)

    def test_non_gpt_model_does_not_get_gpt_reasoning_parameter(self):
        with patch.dict(os.environ, {'GROQ_MODEL': 'llama-3.3-70b-versatile'}):
            body = G.build_request(E.make_payload('خبر', provider='groq'))
        self.assertNotIn('include_reasoning', body)
        self.assertNotIn('reasoning_effort', body)


class ProviderFallback(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        env = patch.dict(os.environ, {'GEMINI_API_KEY': 'test', 'GROQ_API_KEY': 'test',
                                     'GEMINI_DAILY_LIMIT': '500'})
        env.start()
        self.addCleanup(env.stop)
        self.store = Store()

    async def route(self):
        return await E.route_news(self.store, 'قیمت ۲۰۰ بود.', channel_name='Reposter')

    async def test_exhausted_gemini_uses_same_decoder_without_evidence_veto(self):
        self.store.gemini_pause = time.time() + 600
        answer = gemini_answer(headline='قیمت ۳۰۰ شد', evidence='not in original')
        with patch.object(E.gemini, 'make_request') as gem, \
             patch.object(E.groq, 'make_request', return_value=answer) as groq:
            result, provider = await self.route()
        self.assertEqual((result['title'], provider), ('قیمت ۳۰۰ شد', 'groq'))
        gem.assert_not_called()
        groq.assert_called_once()

    async def test_truncated_groq_is_not_regenerated(self):
        self.store.gemini_pause = time.time() + 600
        with patch.object(E.groq, 'make_request', return_value={
                'response': '{', 'done_reason': 'length'}) as groq:
            with self.assertRaises(AIRewriterError):
                await self.route()
        groq.assert_called_once()

    async def test_groq_failure_persists_pause(self):
        self.store.gemini_pause = time.time() + 600
        with patch.object(E.groq, 'make_request', side_effect=G.GroqTransportError('429')) as groq:
            with self.assertRaises(AIRewriterError):
                await self.route()
            self.assertGreater(self.store.groq_pause, time.time())
            with self.assertRaises(AIRewriterError):
                await self.route()
        groq.assert_called_once()
