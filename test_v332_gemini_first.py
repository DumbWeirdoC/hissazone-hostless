import io
import json
import os
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import editorial_v332 as E
import editorial_gemini_v333 as V333
import gemini_transport_v26 as G
from ai_rewriter import AIRewriterError
from formatter import load_rules

RULES = load_rules(Path(__file__).with_name('rules.json'))
NEWS = 'امروز یه کتابخونه توی تبریز افتتاح شد.'


def answer(**kwargs):
    data = dict.fromkeys(E.FIELDS, '')
    data.update(headline=NEWS, tag='#خبر', emoji='📚', source_type='none')
    data.update(kwargs)
    return {'response': json.dumps(data, ensure_ascii=False), 'done_reason': 'stop'}

def gemini_answer(**kwargs):
    data = dict.fromkeys(V333.FIELDS, '')
    data.update(headline=NEWS, tag='#خبر', emoji='📚', source_type='none', people=[], blocks=[])
    data.update(kwargs)
    return {'response': json.dumps(data, ensure_ascii=False), 'done_reason':'stop'}


class Store:
    def __init__(self):
        self.gemini_pause = self.groq_pause = 0
        self.count = {}
    def gemini_pause_until(self): return self.gemini_pause
    def ai_pause_until(self): return self.groq_pause
    def set_gemini_pause_until(self, v): self.gemini_pause = v
    def set_ai_pause_until(self, v): self.groq_pause = v
    def reserve_gemini_request(self, day, limit):
        if self.count.get(day, 0) >= limit: return False
        self.count[day] = self.count.get(day, 0) + 1
        return True


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {'GEMINI_API_KEY':'test-gemini', 'GROQ_API_KEY':'test-groq',
                                          'GEMINI_DAILY_LIMIT':'2'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = Store()

    async def route(self):
        return await E.route_news(self.store, NEWS, channel_name='Reposter')

    async def test_short_news_one_gemini_call_no_groq(self):
        with patch.object(E.gemini, 'make_request', return_value=gemini_answer()) as gem, \
                patch.object(E.groq, 'make_request') as groq:
            result, provider = await self.route()
            self.assertEqual(provider, 'gemini')
            self.assertEqual(result['tag'], '#خبر')
            gem.assert_called_once(); groq.assert_not_called()
            payload = gem.call_args.args[1]
            self.assertIn('بازبینی نهایی', payload['system'])
            self.assertIn('pin', payload['format']['required'])

    async def test_daily_cap_and_next_day(self):
        with patch.object(E.gemini, 'make_request', return_value=gemini_answer()) as gem, \
                patch.object(E.groq, 'make_request', return_value=gemini_answer()) as groq:
            self.assertEqual((await self.route())[1], 'gemini')
            self.assertEqual((await self.route())[1], 'gemini')
            self.assertEqual((await self.route())[1], 'groq')
            self.assertEqual(gem.call_count, 2)
            self.assertEqual(groq.call_count, 1)
            with patch.object(G, 'pacific_day', return_value='2099-01-02'):
                self.assertEqual((await self.route())[1], 'gemini')

    async def test_429_fallback_and_cooldown(self):
        with patch.object(E.gemini, 'make_request', side_effect=G.GeminiTransportError('429', retry_at=time.time()+3600)) as gem, \
                patch.object(E.groq, 'make_request', return_value=gemini_answer()) as groq:
            self.assertEqual((await self.route())[1], 'groq')
            self.assertEqual((await self.route())[1], 'groq')
            gem.assert_called_once()
            self.assertEqual(groq.call_count, 2)
        self.store.gemini_pause = 0
        self.store.groq_pause = time.time()+3600
        with patch.object(E.gemini, 'make_request', return_value=gemini_answer()) as gem:
            self.assertEqual((await self.route())[1], 'gemini')

    async def test_invalid_answer_does_not_consume_second_request(self):
        with patch.object(E.gemini, 'make_request', return_value={'response':'{}'}), \
                patch.object(E.groq, 'make_request') as groq:
            with self.assertRaises(AIRewriterError): await self.route()
            groq.assert_not_called()

    async def test_both_unavailable(self):
        self.store.gemini_pause = self.store.groq_pause = time.time()+3600
        with patch.object(E.gemini, 'make_request') as gem, patch.object(E.groq, 'make_request') as groq:
            with self.assertRaises(AIRewriterError): await self.route()
            gem.assert_not_called(); groq.assert_not_called()


class FormatTests(unittest.TestCase):
    def test_bilingual_source_and_nonbold_body(self):
        source = 'رویترز: امروز قیمت دلار بالا رفت. معامله‌گرها منتظر نتیجه مذاکرات هستند.'
        result = E.decode_result(answer(headline='رویترز: قیمت دلار بالا رفت',
            body='معامله‌گرها منتظر نتیجه مذاکرات هستن.', tag='#اقتصاد', emoji='💵',
            source_type='media', media_name='رویترز', evidence='رویترز: امروز قیمت دلار بالا رفت.',
            source_fa='رویترز', source_en='Reuters', pin='قیمت‌ها که منتظر مذاکرات نمی‌مونن.'), source)
        out = E.render_news(result, RULES)
        self.assertEqual(out.count('<b>'), 1)
        self.assertEqual(out.count('</b>'), 1)
        self.assertTrue(out.startswith('<b>#اقتصاد | 💵 قیمت دلار بالا رفت</b>\n\n'))
        self.assertIn('<blockquote>رویترز | Reuters</blockquote>', out)
        self.assertIn('📌 قیمت‌ها', out)
        self.assertIn('🎃 یه زون برای همه‌چی!', out)

    def test_speaker_quote_without_source(self):
        news = 'ترامپ: «ایران را رها نمی‌کنیم.»'
        result = E.decode_result(answer(headline='ترامپ: ایران رو رها نمی‌کنیم',
            body='«ایران را رها نمی‌کنیم.»', source_type='person', person_name='ترامپ',
            evidence=news, emoji='🇺🇸'), news, forced='شین|shin')
        out = E.render_news(result, RULES)
        self.assertIn('<blockquote>«ایران را رها نمی‌کنیم.»</blockquote>', out)
        self.assertEqual(out.count('<blockquote>'), 1)
        self.assertNotIn('شین', out)

    def test_safe_tag_and_escaped_markup(self):
        res = E.decode_result(answer(headline=NEWS, tag='#کتابخونه_تبریز', emoji='invalid'), NEWS)
        self.assertEqual(res['tag'], '#خبر')
        res['body'] = '<b>بدنه</b>'
        self.assertIn('&lt;b&gt;بدنه&lt;/b&gt;', E.render_news(res,RULES))

    def test_factual_damage_goes_to_review(self):
        with self.assertRaises(AIRewriterError):
            E.decode_result(answer(headline='قیمت به ۳۰۰ رسید'), 'قیمت به ۲۰۰ رسید')

    def test_daily_limit_retry_calculation(self):
        err = HTTPError('https://example.invalid', 429, 'quota', {}, io.BytesIO(
            b'{"error":{"details":[{"violations":[{"quotaId":"GenerateRequestsPerDay"}]}]}}'))
        now = datetime(2026,11,16,12,tzinfo=timezone.utc).timestamp()
        with patch.object(G.time, 'time', return_value=now):
            self.assertEqual(G._rate_limit_retry(err), G.next_daily_reset(now))

    def test_gemini_request_schema(self):
        body = G.build_request(E.make_payload(NEWS, provider='gemini'))
        self.assertEqual(body['generationConfig']['responseMimeType'], 'application/json')
        self.assertEqual(body['generationConfig']['responseSchema']['properties']['tag']['enum'], list(V333.TAGS))


if __name__ == '__main__': unittest.main()
