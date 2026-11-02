"""No-network checks: casual Persian in the SAME Groq call, unchanged editorial flow."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import editorial_pipeline_v31 as editorial
from formatter import format_post, load_rules
from groq_transport_v27 import build_request


LONG_SOURCE = (
    'امروز در شهر تبریز مراسمی برای افتتاح یک کتابخانه جدید برگزار شد. '
    'مسئولان اعلام کردند این کتابخانه برای استفاده دانشجویان و شهروندان آماده شده است. '
    'در این مراسم، ساعات کاری کتابخانه هم اعلام شد.'
)
CASUAL_RESULT = {
    'headline': 'یه کتابخونه جدید توی تبریز افتتاح شد',
    'body': ('امروز توی تبریز یه کتابخونه جدید افتتاح شد. '
             'مسئول‌ها گفتن این کتابخونه برای دانشجوها و بقیه شهروندا آماده‌ست. '
             'ساعت کاریش رو هم اعلام کردن.'),
    'emoji': '',
}


class FakeGroq:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def __call__(self, endpoint, payload, timeout):
        self.calls.append((endpoint, payload, timeout))
        return {
            'response': json.dumps(self.reply, ensure_ascii=False),
            'prompt_count': 550,
            'eval_count': 130,
            'done_reason': 'stop',
        }


class ColloquialRewriteTests(unittest.TestCase):
    def long_rewrite(self, fake, source=LONG_SOURCE, **kwargs):
        with patch.object(editorial, '_check_endpoint', return_value=None), \
             patch.object(editorial, '_make_request', side_effect=fake):
            return editorial.process_news_v31(
                source, channel_name='Shin', channel_username='shin_persian',
                original_source_text=source, **kwargs)

    def test_long_news_single_groq_call_and_no_extra_passes(self):
        fake = FakeGroq(CASUAL_RESULT)
        title, body, credit, kind, emoji, calls = self.long_rewrite(fake)
        self.assertEqual(len(fake.calls), 1, 'Style must NOT use a second API request')
        self.assertEqual(calls, 1)
        self.assertEqual(title, CASUAL_RESULT['headline'])
        self.assertEqual(body, CASUAL_RESULT['body'])
        self.assertEqual((credit, kind), ('شین|shin', 'channel'))
        self.assertEqual(emoji, '')
        payload = fake.calls[0][1]
        self.assertIn('خودمونی', payload['system'])
        self.assertIn('محاوره‌ای', payload['system'])
        self.assertIn('خودمونی', payload['prompt'])
        self.assertIn('نقل‌قول', payload['system'])
        self.assertIn('میزان قطعیت', payload['system'])
        self.assertEqual(payload['options']['num_predict'], 900)
        self.assertEqual(set(payload['format']['required']), {'headline','body','emoji'})
        outgoing = format_post(title+'\n\n'+body, 'Shin', load_rules(Path(__file__).parent/'rules.json'), source_credit=credit)
        self.assertIn('#خبر |', outgoing)
        self.assertIn('شین|shin', outgoing)
        self.assertIn('@HissAZone', outgoing)
        self.assertNotIn('نسخه AI', outgoing)
        self.assertNotIn('علت رد', outgoing)

    def test_user_workshop_sample_keeps_casual_tone_and_details(self):
        source = ('تو یه کارگاه ضایعاتی، کارگر موقع باز کردن صندوقی که براش ارسال شده بود، '
                  'با اسکلت یه انسان روبه‌رو شد! جزئیات بیشترشو توی ویدیو ببینید')
        fake = FakeGroq({
            'headline':'کارگر توی کارگاه با یه اسکلت روبه‌رو شد',
            'body': ('توی یه کارگاه ضایعاتی، کارگر موقع باز کردن صندوقی که براش فرستاده بودن، '
                     'با اسکلت یه انسان روبه‌رو شد! جزئیات بیشترشو توی ویدیو ببینید.'),
            'emoji':''
        })
        title, body, credit, kind, emoji, calls = self.long_rewrite(fake, source)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(calls, 1)
        for phrase in ('توی یه کارگاه', 'صندوق', 'ویدیو ببینید'):
            self.assertIn(phrase, title+' '+body)
        self.assertNotIn('نسخه AI', body)
        self.assertEqual(credit, 'شین|shin')

    def test_combined_source_attribution_and_edit_still_one_call(self):
        fake = FakeGroq({**CASUAL_RESULT, 'source_type':'none',
                         'person_name':'','media_name':'','evidence':''})
        with patch.object(editorial, '_check_endpoint', return_value=None), \
             patch.object(editorial, '_make_request', side_effect=fake):
            result = editorial.process_news_v31(
                LONG_SOURCE, channel_name='Unrelated Source',
                channel_username='some_unrelated_channel', original_source_text=LONG_SOURCE)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(result[5], 1)
        self.assertEqual((result[2],result[3]), ('','none'))
        payload=fake.calls[0][1]
        self.assertEqual(set(payload['format']['required']),
                         {'headline','body','emoji','source_type','person_name','media_name','evidence'})
        self.assertIn('منبع را فقط از انتساب صریح',payload['prompt'])
        self.assertIn('خودمونی',payload['system'])

    def test_very_short_local_claim_never_calls_ai(self):
        fake = FakeGroq(CASUAL_RESULT)
        source = 'هوا امروز توی شیراز بارونیه'
        with patch.object(editorial, '_check_endpoint', return_value=None), \
             patch.object(editorial, '_make_request', side_effect=fake):
            result=editorial.process_news_v31(
                source, channel_name='General',channel_username='unrelated',
                original_source_text=source)
        self.assertEqual(fake.calls, [])
        self.assertEqual(result[5], 0)
        self.assertIn('هوا امروز', result[0])

    def test_source_only_path_does_not_get_stylistic_prompt(self):
        fake=FakeGroq({'source_type':'none','person_name':'','media_name':'','evidence':'','emoji':''})
        with patch.object(editorial, '_check_endpoint', return_value=None), \
             patch.object(editorial, '_make_request', side_effect=fake):
            editorial._source_only_once('سخنگوی سازمان گفت: یک اطلاعیه منتشر شده است',
                model='openai/gpt-oss-120b', endpoint='groq-api',timeout=20)
        self.assertEqual(len(fake.calls), 1)
        payload=fake.calls[0][1]
        self.assertNotIn('خودمونی', payload['system'])
        self.assertEqual(payload['options']['num_predict'],220)

    def test_incomplete_output_is_still_rejected_without_api_retry(self):
        fake=FakeGroq({'headline':'یه کتابخونه جدید افتتاح شد','body':'','emoji':''})
        with self.assertRaises(editorial.AIRewriterError) as error:
            self.long_rewrite(fake)
        self.assertEqual(len(fake.calls),1)
        self.assertIn('body', error.exception.rejected_ai_output)

    def test_casual_factual_differences_are_warned_not_blocked(self):
        title,body=editorial._validate_content(
            'طبق گزارش‌ها، ۱۵ نفر در ایستگاه حاضر شدند و گفتند «منتظر ماندیم».',
            '۱۵ نفر توی ایستگاه حاضر شدن',
            'طبق گزارش‌ها، ۱۵ نفر توی ایستگاه بودن و گفتن «منتظر موندیم».')
        self.assertIn('توی',title)
        self.assertIn('منتظر موندیم',body)

    def test_direct_quote_remains_unchanged_when_model_preserves_it(self):
        source = (
            'در نشست امروز، یک مسئول اعلام کرد که از فردا این مرکز خدمات بیشتری ارائه می‌کند. '
            'او گفت: «زمان شروع کار ساعت هشت صبح است.» '
            'همچنین تأکید شد که زمان‌بندی هنوز قابل تغییر است.'
        )
        direct_quote = '«زمان شروع کار ساعت هشت صبح است.»'
        fake=FakeGroq({
            'headline':'این مرکز قراره از فردا خدمات بیشتری بده',
            'body': ('توی نشست امروز، یه مسئول گفته از فردا این مرکز خدمات بیشتری می‌ده. '
                     'او گفت: '+direct_quote+' زمان‌بندی هم هنوز ممکنه تغییر کنه.'),
            'emoji':''
        })
        title, body, credit, kind, emoji, calls = self.long_rewrite(fake, source)
        self.assertIn(direct_quote,body)
        self.assertIn('ممکنه',body)
        self.assertEqual(calls,1)
        self.assertEqual(len(fake.calls),1)

    def test_transport_remains_json_mode_one_request(self):
        fake=FakeGroq(CASUAL_RESULT)
        self.long_rewrite(fake)
        payload=fake.calls[0][1]
        with patch.dict(os.environ, {'GROQ_MODEL':'openai/gpt-oss-120b'}):
            http_body=build_request(payload)
        self.assertEqual(len(http_body['messages']),2)
        self.assertEqual(http_body['response_format'],{'type':'json_object'})
        self.assertEqual(http_body['max_completion_tokens'],900)
        self.assertEqual(http_body['reasoning_effort'],'low')


if __name__=='__main__':
    unittest.main()
