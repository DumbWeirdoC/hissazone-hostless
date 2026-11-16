"""Offline presentation/route regressions; sample model answers are hand-authored.

These tests verify code, not the quality of live model generations. No credentials,
Telegram calls or provider calls are used.
"""
import ast
import html
import json
import os
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import editorial_gemini_v333 as editorial
import editorial_v332 as router
from formatter import load_rules
from review_presentation_v326 import clean_post_preview, ai_review_text
from test_v326_review_layout import RecorderBot, FakeStore, extract_nested_function
from test_v332_gemini_first import Store

ROOT = Path(__file__).resolve().parent
RULES = load_rules(ROOT / 'rules.json')


def block(text, kind='paragraph', speaker=''):
    return {'text': text, 'kind': kind, 'speaker': speaker}


def completion(headline, blocks=(), **metadata):
    data = dict.fromkeys(editorial.FIELDS, '')
    data.update(headline=headline, blocks=list(blocks), people=[], tag='#خبر',
                emoji='📰', source_type='none')
    data.update(metadata)
    return {'response': json.dumps(data, ensure_ascii=False), 'done_reason': 'stop'}


SAGHAB = 'اسماعیل سقاب اصفهانی'
SAGHAB_QUOTES = [
    'اردیبهشت ۱۴۰۵؛ قیمت انرژی و بنزین برای خانواده‌های آمریکایی در حال انفجاره.',
    'آبان ۱۴۰۵؛ ما واقعاً مشکل تأمین بنزین داریم. برای سفر سهمیه ذخیره کنید.',
]

SAMPLES = [
    ('bessent', 'بسنت درباره ایران: بسیاری از رهبران، مثل موش‌های داخل لوله فاضلاب هستند.',
     completion('تشبیه رهبران ایران به موش‌های فاضلاب از سوی بسنت', [
         block('بسنت در اظهاراتی تند درباره وضعیت مقامات ایرانی گفت:'),
         block('بسیاری از رهبران، مثل موش‌های داخل لوله فاضلاب هستند.', 'quote', 'بسنت'),
     ], source_type='person', person_name='بسنت')),
    ('dated_saghbab', SAGHAB + ':\n' + '\n'.join(SAGHAB_QUOTES),
     completion('از گرونی بنزین آمریکا تا کمبود بنزین', [
         block(text, 'quote_point', SAGHAB) for text in SAGHAB_QUOTES
     ], source_type='person', person_name=SAGHAB, emoji='⛽')),
    ('single_claim', 'کتابخونه تازه‌ای توی تبریز افتتاح شد.',
     completion('افتتاح یه کتابخونه تازه توی تبریز', emoji='📚')),
    ('unknown_source', 'هنوز معلوم نیست پرواز فردا لغو می‌شه یا نه. @reposter',
     completion('احتمال لغو پرواز فردا همچنان مطرحه', [
         block('تصمیم نهایی هنوز اعلام نشده.')
     ])),
    ('outlet', 'رویترز: مذاکرات در قطر از سر گرفته شد. نتیجه هنوز معلوم نیست.',
     completion('مذاکرات توی قطر دوباره شروع شد', [
         block('نتیجه مذاکرات هنوز معلوم نیست.')
     ], source_type='media', media_name='رویترز', source_fa='رویترز', source_en='Reuters',
         pin='این وسط قیمت‌ها منتظر نتیجه نمی‌مونن.')),
    ('reporter_mixed_quotes', 'رویترز: علی رضایی گزارش داد جلسه ادامه دارد. سخنگو گفت: «منتظریم.»',
     completion('جلسه ادامه داره؛ هنوز خبری نیست', [
         block('علی رضایی، خبرنگار رویترز، می‌گه جلسه ادامه داره. سخنگو هم گفت:'),
         block('«منتظریم.»', 'quote', 'سخنگو')
     ], source_type='reporter_media', person_name='علی رضایی', media_name='رویترز',
         source_fa='رویترز', source_en='Reuters')),
    ('long_report', 'ایسنا: ' + 'گزارش آزمایشی درباره وضعیت حمل‌ونقل شهری. ' * 30,
     completion('تغییر برنامه حمل‌ونقل توی چند محله', [
         block('توی بعضی محله‌ها برنامه حرکت اتوبوس‌ها عوض شده.'),
         block('این تغییر فعلاً آزمایشیه؛ زمان پایانش هنوز اعلام نشده.'),
     ], source_type='media', media_name='ایسنا', source_fa='ایسنا', source_en='ISNA')),
    ('film_html', 'ورایتی: فیلم A & B با نام <جدید> معرفی شد.',
     completion('فیلم تازه‌ای برای سینما معرفی شد', [block('اسم فیلم A & B و عنوانش <جدید>ـه.')],
                tag='#فیلم_و_سریال', emoji='🎬', source_type='media', media_name='ورایتی',
                source_fa='ورایتی', source_en='Variety')),
]


class PresentationCases(unittest.TestCase):
    def render(self, response, news, **kwargs):
        return router.render_news(editorial.decode_result(response, news, **kwargs), RULES)

    def test_diverse_mock_samples_have_one_heading_footer_and_no_debug_chrome(self):
        for label, news, response in SAMPLES:
            with self.subTest(label=label):
                rendered = self.render(response, news)
                self.assertEqual(rendered.count('<b>'), 1)
                self.assertEqual(rendered.count('</b>'), 1)
                self.assertEqual(rendered.count('https://t.me/HissAZone'), 1)
                for marker in ('🧪', 'source_type=', 'headline=', 'blocks=', 'fallback', 'قبل از بررسی'):
                    self.assertNotIn(marker, rendered)
                data = json.loads(response['response'])
                for b in data['blocks']:
                    if b['kind'] != 'paragraph':
                        self.assertIn(html.escape(b['text']), rendered)

    def test_named_speakers_not_duplicated_and_dated_quotes_stay_separate(self):
        first = self.render(SAMPLES[0][2], SAMPLES[0][1])
        self.assertEqual(first.count('بسنت'), 1)
        dated = self.render(SAMPLES[1][2], SAMPLES[1][1])
        self.assertEqual(dated.count(SAGHAB), 1)
        self.assertEqual(dated.count('<blockquote>🔹️ '), 2)
        for quote in SAGHAB_QUOTES:
            self.assertIn('<blockquote>🔹️ ' + quote + '</blockquote>', dated)
        self.assertNotIn('۱۴۰۵', dated.split('</b>', 1)[0])

    def test_no_evidence_or_numeric_veto_changes_the_received_model_text(self):
        response = completion('احتمال افزایش قیمت دوباره مطرح شد', [
            block('قیمت اعلام‌شده ۳۰۰ تومنه، ولی زمان اجرای تغییر معلوم نیست.')
        ], evidence='not in original', source_type='media', media_name='خبرگزاری نمونه',
            source_fa='خبرگزاری نمونه', source_en='Example News')
        rendered = self.render(response, 'قیمت ۲۰۰ تومان است.')
        self.assertIn('۳۰۰ تومنه', rendered)
        self.assertIn('خبرگزاری نمونه | Example News', rendered)

    def test_shin_exception_applies_only_to_non_person_reports(self):
        response = completion('احتمال تغییر برنامه سفر مطرح شد', [block('هنوز تصمیم قطعی نیست.')])
        rendered = self.render(response, 'خبر', forced='شین|shin')
        self.assertIn('<blockquote>شین | shin</blockquote>', rendered)
        person_rendered = self.render(SAMPLES[0][2], SAMPLES[0][1], forced='شین|shin')
        self.assertNotIn('شین', person_rendered)

    def test_html_is_escaped_and_outlet_credit_precedes_pin(self):
        rendered = self.render(SAMPLES[-1][2], SAMPLES[-1][1])
        self.assertIn('A &amp; B', rendered)
        self.assertIn('&lt;جدید&gt;', rendered)
        outlet = self.render(SAMPLES[4][2], SAMPLES[4][1])
        self.assertLess(outlet.index('رویترز | Reuters'), outlet.index('📌'))
        unknown = self.render(SAMPLES[3][2], SAMPLES[3][1])
        self.assertNotIn('reposter', unknown)
        self.assertNotIn('<blockquote>', unknown)

    def test_media_only_caption_is_only_channel_signature(self):
        tree = ast.parse((ROOT / 'main.py').read_text(encoding='utf-8'))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'media_only_post')
        namespace = {'html': html}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'media_only_post', 'exec'), namespace)
        result = namespace['media_only_post']('Fighter Radar', RULES, channel_username='Fighter_Radar')
        expected = '🎃 یه زون برای همه‌چی! | <a href="https://t.me/HissAZone">@HissAZone</a>'
        self.assertEqual(result, expected)


class ProviderParity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'GEMINI_API_KEY': 'offline-test', 'GROQ_API_KEY': 'offline-test',
                                          'GEMINI_DAILY_LIMIT': '500'})
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_each_mock_news_renders_identically_from_gemini_and_groq(self):
        for label, news, response in SAMPLES:
            with self.subTest(label=label):
                with patch.object(router.gemini, 'make_request', return_value=response) as gem, \
                     patch.object(router.groq, 'make_request', return_value=response) as groq:
                    store = Store()
                    gem_result, provider = await router.route_news(store, news, channel_name='Reposter')
                    self.assertEqual(provider, 'gemini')
                    gem.assert_called_once()
                    groq.assert_not_called()
                    store.gemini_pause = float('inf')
                    groq_result, provider = await router.route_news(store, news, channel_name='Reposter')
                    self.assertEqual(provider, 'groq')
                    groq.assert_called_once()
                    self.assertEqual(router.render_news(gem_result, RULES), router.render_news(groq_result, RULES))

    def test_both_providers_receive_same_editorial_contract(self):
        news = SAMPLES[1][1]
        gem = router.make_payload(news, provider='gemini')
        groq = router.make_payload(news, provider='groq')
        self.assertEqual(gem['system'], groq['system'])
        self.assertEqual(gem['format'], groq['format'])
        self.assertEqual(gem['prompt'], groq['prompt'])
        self.assertIn('blocks', groq['format']['properties'])
        self.assertNotIn('evidence', groq['format']['required'])

    def test_groq_wire_request_exposes_required_fields_to_the_model(self):
        payload = router.make_payload('خبر آزمایشی', provider='groq')
        wire = router.groq.build_request(payload)
        # Merely carrying a schema in an internal Python dictionary is not
        # enough: JSON-object mode must also describe the schema to the model.
        schema_wire = wire.get('response_format', {})
        if schema_wire.get('type') == 'json_schema':
            contract = json.dumps(schema_wire, ensure_ascii=False)
        else:
            contract = '\n'.join(m['content'] for m in wire['messages'])
        for field in payload['format']['required']:
            with self.subTest(field=field):
                self.assertIn('"' + field + '"', contract)
        self.assertIn('quote_point', contract)
        self.assertEqual(wire['stream'], False)


class ReviewDelivery(unittest.IsolatedAsyncioTestCase):
    async def test_successful_news_has_one_approval_message_with_buttons(self):
        rendered = router.render_news(editorial.decode_result(SAMPLES[1][2], SAMPLES[1][1]), RULES)
        post = dict(id=338, body=rendered, body_format='html', state='queued', media_json='[]',
                    preview_media_next=0, preview_id=None, ai_preview_id=None,
                    ai_rejected_preview='', ai_candidate_body='', source_name='Reposter')
        store, bot = FakeStore(post), RecorderBot()

        class Lock:
            async def __aenter__(self):
                pass
            async def __aexit__(self, *args):
                pass

        review = extract_nested_function('show_review', {
            'store': store, 'review_lock': Lock(), 'media_items': lambda p: [],
            'media_transfer': 'telegram_copy', 'media_batches': lambda items: [],
            'bot': bot, 'review_peer': object(), 'rules': RULES,
            'buttons': lambda pid, variant='original': [('publish', pid, variant), ('edit', pid), ('reject', pid)],
            'preview_text': lambda p: clean_post_preview(p['body']),
            'ai_review_text': ai_review_text,
            'log': SimpleNamespace(info=lambda *args: None),
        })
        await review(post['id'])
        await review(post['id'])
        self.assertEqual(len(bot.sent), 1)
        self.assertEqual(bot.sent[0][1], rendered)
        self.assertEqual(len(bot.sent[0][2]['buttons']), 3)
        self.assertEqual(store.post['state'], 'pending')


if __name__ == '__main__':
    unittest.main()
