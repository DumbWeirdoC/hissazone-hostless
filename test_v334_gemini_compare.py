import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import editorial_v332 as E
import gemini_transport_v26 as G
from ai_rewriter import AIRewriterError
from gemini_compare_v334 import comparison_preview, send_comparison
from test_v332_gemini_first import Store, NEWS, RULES, answer, gemini_answer
from formatter import html_to_text, utf16_length, clean_source_text, format_post
from safe_ai_fallback_v322 import make_review_fallback


def post(snapshot, outcome='gemini', reason=''):
    return {'id': 42, 'compare_snapshot': json.dumps(snapshot, ensure_ascii=False),
            'compare_outcome':outcome, 'compare_reason':reason, 'compare_preview_id':None}


class CompareRouting(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {'GEMINI_API_KEY':'test','GROQ_API_KEY':'test','GEMINI_DAILY_LIMIT':'5'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = Store()
        self.trace = []

    async def route(self):
        return await E.route_news(self.store, NEWS, channel_name='test', observe=self.trace.append)

    async def test_raw_saved_before_decoder_and_once(self):
        raw = gemini_answer()
        with patch.object(E.gemini,'make_request',return_value=raw) as gem, \
             patch.object(E.groq,'make_request') as groq, \
             patch.object(E.gemini_editorial,'decode_result',side_effect=AIRewriterError('Bad quote')):
            with self.assertRaisesRegex(AIRewriterError,'Bad quote'):
                await self.route()
            gem.assert_called_once(); groq.assert_not_called()
        self.assertEqual(self.trace,[{'status':'received','raw':raw['response'],'reason':''}])
        msg = comparison_preview(post(self.trace[0],'fallback','Bad quote'))
        self.assertIn('Bad quote',msg)
        self.assertIn('fallback',msg)

    async def test_groq_actual_provider_is_clear(self):
        err = G.GeminiTransportError('Gemini HTTP 429 RESOURCE_EXHAUSTED')
        with patch.object(E.gemini,'make_request',side_effect=err) as gem, \
             patch.object(E.groq,'make_request',return_value=answer()) as groq:
            _, provider = await self.route()
            gem.assert_called_once(); groq.assert_called_once()
        self.assertEqual(provider,'groq')
        msg = comparison_preview(post(self.trace[0],provider))
        self.assertIn('Groq',msg); self.assertIn('429',msg)
        self.assertIn('هیچ خروجی',msg)

    async def test_no_gemini_key_is_explicit(self):
        with patch.dict(os.environ,{'GEMINI_API_KEY':''}), \
             patch.object(E.gemini,'make_request') as gem, \
             patch.object(E.groq,'make_request',return_value=answer()):
            _, provider = await self.route()
            gem.assert_not_called()
        self.assertEqual(provider,'groq')
        self.assertEqual(self.trace[0]['status'],'skipped')

    async def test_truncated_response_retained(self):
        payload = {'candidates':[{'finishReason':'MAX_TOKENS','content':{'parts':[{'text':'{"headline": "ناتمام'}]}}]}
        with self.assertRaises(G.GeminiOutputError) as caught:
            G._extract_text(payload)
        with patch.object(E.gemini,'make_request',side_effect=caught.exception), \
             patch.object(E.groq,'make_request') as groq:
            with self.assertRaises(AIRewriterError): await self.route()
            groq.assert_not_called()
        self.assertEqual(self.trace[0]['raw'],'{"headline": "ناتمام')
        self.assertIn('MAX_TOKENS',comparison_preview(post(self.trace[0],'fallback')))

    async def test_comparison_unpublishable_and_resume(self):
        bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(id=77)))
        store = Mock()
        p = post({'status':'received','raw':gemini_answer()['response']})
        await send_comparison(bot,'review',store,p)
        bot.send_message.assert_awaited_once()
        self.assertNotIn('buttons',bot.send_message.call_args.kwargs)
        store.change.assert_called_once_with(42,compare_preview_id=77)
        p['compare_preview_id'] = 77
        await send_comparison(bot,'review',store,p)
        bot.send_message.assert_awaited_once()


class CompareRendering(unittest.TestCase):
    def test_raw_keeps_model_decisions_final_validates(self):
        original = 'بسنت: ایران آماده است.'
        raw = gemini_answer(headline='', person_name='بسنت', source_type='person', evidence='بسنت:',
            emoji='📰', people=[{'name':'بسنت','evidence':'بسنت:','is_speaker':True}],
            blocks=[{'kind':'paragraph','text':'ایران آماده است.','speaker':''}])
        msg = comparison_preview(post({'status':'received','raw':raw['response']}))
        final = E.render_news(E.gemini_editorial.decode_result(raw,original),RULES)
        self.assertIn('📰 بسنت:',msg)
        self.assertNotIn('<blockquote>ایران آماده است.',msg)
        self.assertIn('⭕️ بسنت:</b>',final)
        self.assertIn('<blockquote>ایران آماده است.</blockquote>',final)
        self.assertNotIn('🧪',final)

    def test_invalid_html_escaped_and_long_preview_bounded(self):
        msg = comparison_preview(post({'status':'received','raw':'<b>bad</b>'},'fallback','<x>'))
        self.assertIn('&lt;b&gt;bad&lt;/b&gt;',msg)
        self.assertIn('&lt;x&gt;',msg)
        msg = comparison_preview(post({'status':'received','raw':'😀'*5000},'fallback'))
        self.assertLessEqual(utf16_length(html_to_text(msg)),3800)
        self.assertIn('کوتاه شده',msg)

    def test_user_reported_both_outputs_reproduce_legacy_fallback(self):
        inputs = [
          ('🔴 بسنت درباره ایران:\n\nبسیاری از رهبران، مثل موش‌های داخل لوله فاضلاب هستند.\n\nآن‌ها در پناهگاه‌های زیرزمینی هستند و نمی‌بینند که اوضاع در بالا چقدر بد است.',
           '<b>#خبر | 🔴 بسنت درباره ایران:</b>', ''),
          ('اسماعیل سقاب اصفهانی:\n\nاردیبهشت ۱۴۰۵؛\nقیمت انرژی و بنزین برای خانواده های آمریکایی در حال انفجاره.\n\nآبان ۱۴۰۵؛\nما واقعا مشکل تأمین (بنزین)  داریم. برای سفر سهمیه ذخیره کنید.\n\n@HutNewsPlus',
           '<b>#خبر | اسماعیل سقاب اصفهانی:</b>','اسماعیل سقاب اصفهانی'),
        ]
        for raw, header, name in inputs:
            title, body, credit, _, emoji = make_review_fallback(clean_source_text(raw,RULES),channel_name='test')
            old = format_post(title+'\n\n'+body,'test',RULES,source_credit=credit,headline_emoji=emoji)
            self.assertTrue(old.startswith(header))
            self.assertEqual(credit,name)
            if name: self.assertIn('<blockquote>'+name+'</blockquote>',old)
