import json
import unittest
from html.parser import HTMLParser
from unittest.mock import patch

import editorial_gemini_v333 as E
import editorial_v332 as LEGACY
import gemini_outlets_v333 as O
import gemini_transport_v26 as G
from ai_rewriter import AIRewriterError
from test_v332_gemini_first import RULES, gemini_answer


def block(text, kind='paragraph', speaker=''):
    return dict(text=text, kind=kind, speaker=speaker)


def person(name, evidence, is_speaker=True):
    return dict(name=name, evidence=evidence, is_speaker=is_speaker)


class Markup(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.events = []
        self.feed(raw)
    def handle_starttag(self, tag, attrs): self.events.append(('start', tag))
    def handle_endtag(self, tag): self.events.append(('end', tag))


class GeminiEditorial(unittest.TestCase):
    def formatted(self, original, **answer):
        result = E.decode_result(gemini_answer(**answer), original)
        return result, LEGACY.render_news(result, RULES)

    def test_film_emoji_escaping_and_bold_only_header(self):
        res, out = self.formatted('ورایتی: فیلم جدید به زودی پخش می‌شود. نام آن «A & B» است.',
            headline='فیلم تازه به‌زودی میاد', tag='#فیلم_و_سریال', emoji='🎬',
            blocks=[block('اسم فیلم «A & B»ـه. <b>منتظرش باشید</b>')],
            source_type='media', media_name='ورایتی', evidence='ورایتی: فیلم جدید به زودی پخش می‌شود.',
            source_fa='ورایتی', source_en='Variety')
        self.assertTrue(out.startswith('<b>#فیلم_و_سریال | 🎬 فیلم تازه به‌زودی میاد</b>'))
        self.assertIn('A &amp; B', out)
        self.assertIn('&lt;b&gt;منتظرش باشید&lt;/b&gt;', out)
        self.assertIn('<blockquote>ورایتی | Variety</blockquote>', out)
        self.assertEqual(Markup(out).events, [('start','b'),('end','b'),('start','blockquote'),('end','blockquote'),('start','a'),('end','a')])

    def test_speaker_separate_real_quote_points(self):
        news = 'محمد پارسی، تحلیلگر: آمریکا سه تا ناو فرستاده. ۶۰ هزار تفنگدار اومدن. روزانه چند پرواز انجام می‌شه.'
        res, out = self.formatted(news, headline='', source_type='person', person_name='محمد پارسی', speaker_role='تحلیلگر',
            evidence='محمد پارسی، تحلیلگر:', people=[person('محمد پارسی', 'محمد پارسی، تحلیلگر:')],
            blocks=[block('آمریکا سه تا ناو فرستاده.', 'quote_point','محمد پارسی'),
                    block('۶۰ هزار تفنگدار اومدن.', 'quote_point','محمد پارسی'),
                    block('روزانه چند پرواز انجام می‌شه.', 'quote_point','محمد پارسی')], pin='ظاهراً همه رو برای تفریح آوردن!')
        self.assertTrue(out.startswith('<b>#خبر | ⭕️ محمد پارسی، تحلیلگر:</b>'))
        self.assertEqual(out.count('<blockquote>🔹️ '), 3)
        self.assertEqual(out.count('<blockquote>'), 3)
        self.assertIn('\n\n📌 ظاهراً', out)
        self.assertEqual(len(res['people']),1)

    def test_speech_single_point_and_no_forced_media(self):
        raw = 'ترامپ: «ایران را رها نمی‌کنیم.»'
        res = E.decode_result(gemini_answer(headline='ترامپ: ایران رو رها نمی‌کنیم', person_name='ترامپ',
          source_type='person', evidence=raw, people=[person('ترامپ', raw)],
          blocks=[block('«ایران را رها نمی‌کنیم.»', 'quote_point','ترامپ')]), raw, forced='شین|shin')
        out = E.render_news(res,RULES)
        self.assertIn('<b>#خبر | ⭕️ ترامپ: ایران رو رها نمی‌کنیم</b>',out)
        self.assertIn('<blockquote>«ایران را رها نمی‌کنیم.»</blockquote>',out)
        self.assertNotIn('🔹',out); self.assertNotIn('شین',out)

    def test_mixed_report_keeps_only_speech_in_quote(self):
        news = 'رویترز گزارش داد مذاکرات در قطر از سر گرفته شد. عراقچی گفت: «منتظر جواب هستیم.»'
        res,out = self.formatted(news, headline='مذاکرات در قطر دوباره شروع شد', emoji='🇶🇦',
            source_type='media', media_name='رویترز', evidence='رویترز گزارش داد مذاکرات در قطر از سر گرفته شد.',
            source_fa='رویترز', source_en='Reuters',
            people=[person('عراقچی','عراقچی گفت:')],
            blocks=[block('عراقچی درباره ازسرگیری مذاکرات توی قطر 🇶🇦 گفت:'),
                    block('«منتظر جواب هستیم.»','quote','عراقچی')], pin='بالاخره یه جواب هم لازم داریم.')
        self.assertIn('<b>#خبر | 🇶🇦 مذاکرات در قطر دوباره شروع شد</b>',out)
        self.assertIn('عراقچی درباره',out)
        self.assertIn('<blockquote>«منتظر جواب هستیم.»</blockquote>',out)
        self.assertIn('<blockquote>رویترز | Reuters</blockquote>\n\n📌',out)
        self.assertEqual(out.count('<blockquote>'),2)

    def test_subject_not_credited_as_source(self):
        raw = 'در مورد رسانه سی‌ان‌ان بحث‌هایی مطرح شده است.'
        self.assertIsNone(O.explicitly_attributed(raw))
        res,_ = self.formatted(raw, headline='بحث تازه‌ای درباره سی‌ان‌ان شکل گرفته', source_type='none')
        self.assertEqual(res['credit'],'')
        res,_=self.formatted(raw, headline='بحث تازه درباره رسانه',source_type='media',media_name='CNN',evidence='')
        self.assertEqual(res['credit'],'CNN')  # model decision, not local inference

    def test_extended_registry_alias_and_existing_preformatted_input(self):
        self.assertGreater(len(O.entries()),400)
        self.assertEqual(O.canonical('خبرگزاری کار ایران'),'Iranian Labour News Agency (ILNA)')
        raw = '#اقتصاد | 💵 ایلنا: قیمت کالاها بالا رفت.'
        res,out = self.formatted(raw, headline='کالاها گرون‌تر شدن', tag='#اقتصاد', emoji='💵',
            source_type='media',media_name='ایلنا',source_fa='ایلنا',source_en='Iranian Labour News Agency (ILNA)',evidence='')
        self.assertIn('ایلنا | Iranian Labour News Agency (ILNA)',out)
        self.assertNotIn('ایلنا:', out)
        self.assertIn('ایلنا |',json.loads(E.make_payload(raw)['prompt'].split('\n',1)[1])['outlet_name_hints_not_attribution'][0])

    def test_numeric_media_label_not_mistaken_for_factual_number(self):
        raw='شبکه ۱۲ اسرائیل: ۵ پرواز لغو شد.'
        _,out=self.formatted(raw,headline='۵ پرواز لغو شدن',source_type='media',media_name='شبکه ۱۲ اسرائیل',source_fa='شبکه ۱۲ اسرائیل',source_en='N12',evidence='')
        self.assertIn('N12',out)
        self.assertIn('۵ پرواز',out)

    def test_model_text_is_not_rejected_or_rewritten_by_fact_checker(self):
        _,out=self.formatted('قیمت ۲۰۰ بود.',headline='قیمت ۳۰۰ شد')
        self.assertIn('قیمت ۳۰۰ شد',out)
        _,out=self.formatted('ترامپ گفت: «منتظر ماندیم.»',headline='ترامپ گفت',blocks=[block('«منتظر نماندیم.»')])
        self.assertIn('«منتظر نماندیم.»',out)
        _,out=self.formatted('عراقچی به قطر رفت.',headline='سفر به قطر',people=[person('عراقچی','عراقچی به قطر رفت.',False)])
        self.assertNotIn('عراقچی',out)

    def test_uncertainty_preserved(self):
        _,out = self.formatted('احتمال دارد پرواز لغو شود.',headline='ممکنه پرواز لغو بشه')
        self.assertIn('ممکنه',out)
        _,out=self.formatted('احتمال دارد پرواز لغو شود.',headline='پرواز لغو شد')
        self.assertIn('پرواز لغو شد',out)
        _,out=self.formatted('خبر هنوز تایید نشده.',headline='خبر قطعی شد')
        self.assertIn('خبر قطعی شد',out)

    def test_evidence_is_not_checked_or_required(self):
        res,_=self.formatted('هوا گرم شد.',headline='گرمای هوا',source_type='media', media_name='رویترز',evidence='رویترز گزارش داد')
        self.assertEqual(res['credit'],'رویترز')
        _,out=self.formatted('هوا گرم شد.',headline='گرمای هوا',people=[person('ترامپ','ترامپ گفت')])
        self.assertIn('گرمای هوا',out)

    def test_pin_no_invented_numbers_and_invalid_tag_default(self):
        _,out=self.formatted('هوا گرم شد.',headline='هوا گرمتر شده',tag='#اختراعی',emoji='x',pin='دلار شده ۲۷۰ هزار تومن!')
        self.assertTrue(out.startswith('<b>#خبر | 📰'))
        self.assertIn('📌 دلار شده ۲۷۰ هزار تومن!',out)

    def test_reported_bessent_duplicate_removed_no_evidence(self):
        _,out=self.formatted('بسنت درباره ایران:\nبسیاری از رهبران، مثل موش‌های داخل لوله فاضلاب هستند.',
            source_type='person', person_name='بسنت', emoji='⭕️',
            headline='تشبیه رهبران ایران به موش‌های فاضلاب از سوی بسنت',
            blocks=[block('بسنت در اظهاراتی تند درباره وضعیت مقامات ایرانی گفت:'),
                    block('بسیاری از رهبران، مثل موش‌های داخل لوله فاضلاب هستند.','quote','بسنت')])
        self.assertEqual(out.count('بسنت'),1)
        self.assertIn('<blockquote>بسیاری از رهبران، مثل موش‌های داخل لوله فاضلاب هستند.</blockquote>',out)

    def test_reported_isfahani_duplicate_removed_quotes_preserved(self):
        _,out=self.formatted('اسماعیل سقاب اصفهانی: اردیبهشت ۱۴۰۵؛ آبان ۱۴۰۵؛',
            source_type='person',person_name='اسماعیل سقاب اصفهانی',emoji='⛽',
            headline='دو اظهارنظر درباره بنزین در اردیبهشت و آبان',
            blocks=[block('اسماعیل سقاب اصفهانی درباره وضعیت انرژی در آمریکا گفت:'),
                    block('اردیبهشت ۱۴۰۵؛ قیمت انرژی و بنزین برای خانواده های آمریکایی در حال انفجاره.','quote_point','اسماعیل سقاب اصفهانی'),
                    block('آبان ۱۴۰۵؛ ما واقعا مشکل تأمین بنزین داریم. برای سفر سهمیه ذخیره کنید.','quote_point','اسماعیل سقاب اصفهانی')],
            pin='این سنجاق دقیقاً همان متن دریافتی است.')
        self.assertEqual(out.count('اسماعیل سقاب اصفهانی'),1)
        self.assertIn('⭕️ اسماعیل سقاب اصفهانی:',out)
        self.assertEqual(out.count('<blockquote>🔹️ '),2)
        self.assertIn('📌 این سنجاق دقیقاً همان متن دریافتی است.',out)

    def test_keep_context_and_quoted_name(self):
        _,out=self.formatted('خبر',source_type='person',person_name='بسنت',headline='',
            blocks=[block('بسنت روز ۲۳ آبان گفت:'),block('«من، بسنت، این حرف را زدم.»','quote','بسنت')])
        self.assertIn('بسنت روز ۲۳ آبان گفت:',out)
        self.assertIn('<blockquote>«من، بسنت، این حرف را زدم.»</blockquote>',out)

    def test_reported_full_quote_copied_into_title(self):
        name = 'اسماعیل سقاب اصفهانی'
        q1 = 'اردیبهشت ۱۴۰۵؛ قیمت انرژی و بنزین برای خانواده های آمریکایی در حال انفجاره.'
        q2 = 'آبان ۱۴۰۵؛ ما واقعا مشکل تأمین بنزین داریم. برای سفر سهمیه ذخیره کنید.'
        copied = 'اردیبهشت ۱۴۰۵، قیمت انرژی و بنزین برای خانواده‌های آمریکایی در حال انفجاره. آبان ۱۴۰۵، ما واقعاً مشکل تأمین بنزین داریم. برای سفر سهمیه ذخیره کنید.'
        args = dict(source_type='person', person_name=name, blocks=[block(q1,'quote_point',name),block(q2,'quote_point',name)],pin='انگار تو پیش‌بینی آینده هم داریم رکورد می‌زنیم.')
        res,out = self.formatted(q1+'\n'+q2, headline=copied, **args)
        self.assertEqual(res['title'], name+':')
        self.assertIn('<blockquote>🔹️ '+q1+'</blockquote>',out)
        self.assertIn('<blockquote>🔹️ '+q2+'</blockquote>',out)
        self.assertIn('📌 '+args['pin'],out)
        res,_ = self.formatted(q1+'\n'+q2,headline='از گرونی بنزین آمریکا تا کمبود بنزین',**args)
        self.assertEqual(res['title'],name+': از گرونی بنزین آمریکا تا کمبود بنزین')

    def test_long_unique_speaker_title_not_silently_removed(self):
        title = 'این سخنرانی به دنبال دیدار دیروز با اعضای هیئت اقتصادی کشورهای همسایه انجام شد'
        res,_ = self.formatted('خبر', source_type='person',person_name='بسنت',headline=title,
            blocks=[block('ما منتظر نتیجه هستیم.','quote','بسنت')])
        self.assertEqual(res['title'],'بسنت: '+title)

    def test_both_providers_share_schema_and_system(self):
        old = LEGACY.make_payload('هوا گرم شد.',provider='groq')
        new = LEGACY.make_payload('هوا گرم شد.',provider='gemini')
        req = G.build_request(new)
        self.assertEqual(old['system'],new['system'])
        self.assertEqual(old['format'],new['format'])
        self.assertIn('#فیلم_و_سریال',old['format']['properties']['tag']['enum'])
        self.assertIn('#فیلم_و_سریال',new['format']['properties']['tag']['enum'])
        self.assertNotIn('evidence',new['format']['properties'])
        self.assertNotIn('evidence',new['format']['properties']['people']['items']['properties'])
        self.assertEqual(req['systemInstruction']['parts'][0]['text'],E.SYSTEM)
        self.assertEqual(len(req['contents']),1)
        self.assertEqual(req['generationConfig']['responseSchema']['properties']['blocks']['items']['properties']['kind']['enum'],list(E.BLOCK_KINDS))

    def test_missing_arrays_rejected(self):
        with self.assertRaises(AIRewriterError):
            E.decode_result({'response':'{}'}, 'هوا گرم شد.')

if __name__ == '__main__': unittest.main()
