"""V32.8 regression tests with the actual user-submitted Shin story."""
import asyncio
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
import json
import sys

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from formatter import load_rules, clean_source_text, format_post
from safe_ai_fallback_v322 import make_review_fallback
from review_presentation_v326 import clean_post_preview, ai_review_text
from rejected_ai_preview_v323 import format_rejected_preview
from test_v326_review_layout import extract_nested_function, FakeStore, RecorderBot

SHIN_TELEGRAM_RAW = '''Shin ✓  @hey_itsmyturn

Jet activity heard in Sanandaj
Kurdistan Province, Iran

[Delayed Post via FromIran · 120-second delay]
https://fromiran.sh1n.org/incidents/b2U2UkcEM5hcZa_APNirwEMh

ترجمه خودکار فارسی

صدای پرواز جت‌ها در سنندج شنیده شد
استان کردستان، ایران

[پست با تأخیر از طریق FromIran · ۱۲۰ ثانیه تأخیر]
https://fromiran.sh1n.org/incidents/b2U2UkcEM5hcZa_APNirwEMh

𝕏 · @hey_itsmyturn
@shin_persian'''

AI_LEGACY = '''🤖 <b>نسخه AI (ردشده)</b>

در استان کردستان، صداهای پرواز جت‌ها گزارش شد.

<i>علت رد: خروجی با یکی از قواعد اعتبارسنجی سازگار نبود</i>'''


class TestExactShinSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules=load_rules(ROOT/'rules.json')
    def test_shin_sample_cleanup_and_local_fallback(self):
        clean=clean_source_text(SHIN_TELEGRAM_RAW, self.rules)
        for term in ('fromiran.sh1n.org','Delayed Post via FromIran','پست با تأخیر','Shin ✓','@shin_persian'):
            self.assertNotIn(term,clean)
        title,body,credit,kind,emoji=make_review_fallback(
            clean,channel_name='Shin',channel_username='shin_persian',
            original_source_text=SHIN_TELEGRAM_RAW)
        outgoing=format_post(title+'\n\n'+body,'Shin',self.rules,source_credit=credit,
                             headline_emoji=emoji)
        self.assertIn('#خبر | Jet activity heard in Sanandaj',outgoing)
        self.assertIn('صدای پرواز جت‌ها در سنندج شنیده شد',outgoing)
        self.assertIn('شین|shin',outgoing)
        self.assertIn('@HissAZone',outgoing)
        for term in ('نسخه اصلی','نسخه AI','علت رد','FromIran'):
            self.assertNotIn(term,outgoing)
    def test_ai_is_clean_even_for_a_rejected_incomplete_candidate(self):
        rejected={'headline':'در استان کردستان، صداهای پرواز جت‌ها گزارش شد.', 'body':''}
        fresh=format_rejected_preview(rejected,'Something went wrong',
                                      source='Shin',rules=self.rules,credit='شین|shin')
        self.assertIn('#خبر |',fresh)
        self.assertIn('شین|shin',fresh)
        self.assertIn('@HissAZone',fresh)
        for term in ('نسخه AI','علت رد','ردشده'):
            self.assertNotIn(term,fresh)
        old_post={'ai_rejected_preview':AI_LEGACY,'ai_candidate_body':'',
                  'source_credit':'شین|shin', 'source_name':'Shin'}
        old_clean=ai_review_text(old_post,self.rules)
        self.assertIn('#خبر |',old_clean)
        self.assertIn('در استان کردستان، صداهای پرواز جت‌ها گزارش شد.',old_clean)
        self.assertIn('@HissAZone',old_clean)
        self.assertNotIn('علت رد',old_clean)
    def test_old_status_after_reason_both_removed(self):
        value=AI_LEGACY+'\n\n❌ REJECTED'
        rendered=clean_post_preview(value)
        self.assertEqual(rendered,'در استان کردستان، صداهای پرواز جت‌ها گزارش شد.')
        self.assertNotIn('REJECTED',rendered)
    def test_keep_user_manually_edited_ai_body_exactly(self):
        edited='<b>#خبر | متن ویرایش‌شده</b>\n\nمتن اضافه\n\n<a href="https://t.me/HissAZone">@HissAZone</a>'
        post={'ai_candidate_body':edited,'ai_rejected_preview':AI_LEGACY,'source_name':'Shin'}
        self.assertEqual(ai_review_text(post,self.rules),edited)
    def test_no_ai_output_shows_no_ai(self):
        post={'ai_candidate_body':'','ai_rejected_preview':'','source_name':'Shin'}
        self.assertEqual(ai_review_text(post,self.rules),'')

class Bot(RecorderBot):
    def __init__(self):
        super().__init__()
        self.deleted=[]
    async def delete_messages(self,peer,ids):
        self.deleted.extend(ids)

class TestRepairAlreadySent(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rules=load_rules(ROOT/'rules.json')
        self.cleaned_original=format_post('Jet activity heard in Sanandaj\n\nصدای پرواز جت‌ها در سنندج شنیده شد',
                                          'Shin',self.rules,source_credit='شین|shin')
        self.old_post={
            'id':1099,'state':'pending','source_name':'Shin','source_credit':'شین|shin',
            'ai_rejected_preview':AI_LEGACY,'ai_candidate_body':'',
            'ai_preview_id':3099,'preview_id':3100,
            'body':('📝 <b>نسخه اصلی (برای بررسی دستی)</b>\n\n'+self.cleaned_original+'\n\n❌ REJECTED'),
            'body_format':'html', 'ai_intro_id':3097,'original_intro_id':3098,
            'review_cleaned_v328':0,
        }
        self.bot=Bot()
        self.store=FakeStore(self.old_post)
        self.store.legacy_review_posts=lambda limit=100: [dict(self.store.post)] if not self.store.post['review_cleaned_v328'] else []
    async def test_existing_pending_messages_edited_in_place(self):
        f=extract_nested_function('repair_legacy_reviews',{
            'store':self.store,'os':SimpleNamespace(getenv=lambda k,d: d),'bot':self.bot,
            'review_peer':object(),'ai_review_text':ai_review_text,'rules':self.rules,
            'preview_text':lambda post: clean_post_preview(post['body']),
            'buttons':lambda pid,variant: [('Publish',variant),('Edit',variant),('Reject',variant)],
            'MessageNotModifiedError':type('MessageNotModifiedError',(Exception,),{}),
            'asyncio':asyncio,'log':SimpleNamespace(warning=lambda *a,**k:None,info=lambda *a,**k:None),
        })
        await f()
        self.assertEqual(len(self.bot.edited),2)
        self.assertEqual([v[0] for v in self.bot.edited],[3099,3100])
        self.assertEqual(len(self.bot.sent),0)
        self.assertEqual(set(self.bot.deleted),{3097,3098})
        self.assertEqual(self.store.post['review_cleaned_v328'],1)
        for mid,body,kwargs in self.bot.edited:
            self.assertNotIn('نسخه AI',body)
            self.assertNotIn('نسخه اصلی',body)
            self.assertNotIn('علت رد',body)
            self.assertNotIn('REJECTED',body)
            self.assertIn('#خبر |',body)
            self.assertIn('@HissAZone',body)
            self.assertIsNotNone(kwargs['buttons'])
        # No edits on a second restart.
        await f()
        self.assertEqual(len(self.bot.edited),2)
    async def test_old_rejected_buttons_not_restored(self):
        self.old_post['state']='rejected'
        self.store.post['state']='rejected'
        f=extract_nested_function('repair_legacy_reviews',{
            'store':self.store,'os':SimpleNamespace(getenv=lambda k,d: d),'bot':self.bot,
            'review_peer':object(),'ai_review_text':ai_review_text,'rules':self.rules,
            'preview_text':lambda post: clean_post_preview(post['body']),
            'buttons':lambda pid,variant: [('Publish',variant)],
            'MessageNotModifiedError':type('MessageNotModifiedError',(Exception,),{}),
            'asyncio':asyncio,'log':SimpleNamespace(warning=lambda *a,**k:None,info=lambda *a,**k:None),
        })
        await f()
        self.assertTrue(all(x[2]['buttons'] is None for x in self.bot.edited))

if __name__=='__main__':unittest.main()
