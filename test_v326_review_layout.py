"""No-network tests for publishable post cleanliness and two-version delivery."""
import ast
import asyncio
import importlib.util
import os
from pathlib import Path
import re
import unittest
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parent
import sys
sys.path.insert(0,str(ROOT))
from formatter import format_post, load_rules
from review_presentation_v326 import clean_post_preview, ai_review_text
from rejected_ai_preview_v323 import format_rejected_preview


class RecorderBot:
    def __init__(self, fail_send_at=None):
        self.sent=[]
        self.edited=[]
        self.fail_send_at=fail_send_at
        self.counter=1000
    async def send_message(self, peer, body, **kwargs):
        if self.fail_send_at == len(self.sent):
            raise ConnectionError('Temporary Telegram failure')
        self.counter += 1
        self.sent.append((self.counter,body,kwargs))
        return SimpleNamespace(id=self.counter)
    async def edit_message(self, peer, mid, body, **kwargs):
        self.edited.append((mid,body,kwargs))

class FakeStore:
    def __init__(self, post): self.post=dict(post)
    def get(self, pid):return dict(self.post)
    def change(self,pid,**kwargs):self.post.update(kwargs)


def extract_nested_function(function_name, env):
    tree=ast.parse((ROOT/'main.py').read_text(encoding='utf8'))
    main=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='main')
    method=next(n for n in ast.walk(main) if isinstance(n,ast.AsyncFunctionDef) and n.name==function_name)
    namespace=dict(env)
    exec(compile(ast.Module(body=[method],type_ignores=[]), 'extracted_main', 'exec'),namespace)
    return namespace[function_name]

class TestV326(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rules=load_rules(ROOT/'rules.json')
        self.clean_original=format_post('خبر اصلی و تیتر\n\nجزئیات اصلی خبر','Shin',self.rules,source_credit='شین | shin')
        self.clean_ai=format_rejected_preview({'headline':'تیتر هوش مصنوعی','body':'جزئیات هوش مصنوعی'},'error',source='Shin',rules=self.rules, credit='شین | shin')
        self.post={
            'id':199,'source_name':'Shin','body':self.clean_original,'body_format':'html',
            'media_json':'[]','ai_rejected_preview':self.clean_ai,'ai_candidate_body':self.clean_ai,
            'ai_review_fallback':1,'ai_rejected_sent':0,'ai_preview_id':None,'preview_id':None,
            'original_intro_id':None,'ai_intro_id':None,'preview_media_next':0,
            'state':'queued', 'next_retry_at':0
        }
        self.bot=RecorderBot()
        self.store=FakeStore(self.post)
    def construct_show_review(self):
        import json
        from types import SimpleNamespace
        class DummyLock:
            async def __aenter__(self):pass
            async def __aexit__(self,*args):pass
        def fake_buttons(pid,variant='original'):
            return [('Publish',variant),('Edit',variant),('Reject',variant)]
        from review_presentation_v326 import clean_post_preview
        def fake_preview_text(post):return clean_post_preview(post['body'])
        def fake_media_items(post):return json.loads(post['media_json'])
        return extract_nested_function('show_review', {
            'store':self.store,'review_lock':DummyLock(), 'media_items':fake_media_items,
            'media_transfer':'telegram_copy','media_batches':lambda x: [],
            'bot':self.bot,'review_peer':object(),'buttons':fake_buttons,
            'preview_text':fake_preview_text,
            'clean_post_preview':clean_post_preview,'ai_review_text':ai_review_text,'rules':self.rules,
            'log':SimpleNamespace(info=lambda *a,**k:None),
        })
    async def test_two_clean_previews_and_no_labels_or_intro_messages(self):
        await self.construct_show_review()(self.post['id'])
        self.assertEqual(self.store.post['state'],'pending')
        self.assertEqual(len(self.bot.sent),2)
        ai_body, original_body = [item[1] for item in self.bot.sent]
        self.assertEqual(ai_body,self.clean_ai)
        self.assertEqual(original_body,self.clean_original)
        for body in (ai_body,original_body):
            self.assertIn('#خبر |',body)
            self.assertIn('@HissAZone',body)
            self.assertNotIn('نسخه',body)
            self.assertNotIn('علت رد',body)
            self.assertNotIn('REJECTED',body)
        self.assertEqual(self.bot.sent[0][2]['buttons'][0][1],'ai')
        self.assertEqual(self.bot.sent[1][2]['buttons'][0][1],'original')
        self.assertEqual(self.store.post['ai_preview_id'],1001)
        self.assertEqual(self.store.post['preview_id'],1002)
        self.assertIsNone(self.store.post['ai_intro_id'])
        self.assertIsNone(self.store.post['original_intro_id'])
    async def test_legacy_ai_label_is_not_sent(self):
        self.store.post['ai_rejected_preview'] = ('🤖 <b>نسخه AI (ردشده)</b>\n\n'
            + self.clean_ai + '\n\n<i>علت رد: کوتاه بود</i>')
        await self.construct_show_review()(199)
        self.assertEqual(len(self.bot.sent),2)
        self.assertEqual(self.bot.sent[0][1], self.clean_ai)
        self.assertNotIn('نسخه AI', self.bot.sent[0][1])
    async def test_no_ai_response_is_one_normal_message(self):
        self.store.post['ai_rejected_preview']=''
        await self.construct_show_review()(199)
        self.assertEqual(len(self.bot.sent),1)
        self.assertEqual(self.bot.sent[0][1], self.clean_original)
    async def test_retry_after_failed_original_message_does_not_duplicate_prior(self):
        self.bot.fail_send_at=1
        with self.assertRaises(ConnectionError):
            await self.construct_show_review()(199)
        self.assertEqual(len(self.bot.sent),1)
        self.bot.fail_send_at=None
        await self.construct_show_review()(199)
        self.assertEqual(len(self.bot.sent),2)
        self.assertEqual([v[1] for v in self.bot.sent],[self.clean_ai,self.clean_original])
        self.assertEqual(self.store.post['state'],'pending')
    async def test_status_is_not_appended_to_publishable_body(self):
        from review_presentation_v326 import clean_post_preview
        self.store.post.update(ai_preview_id=100, preview_id=101)
        mark=extract_nested_function('mark_review_pair',{
            'bot':self.bot, 'review_peer':object(), 'preview_text':lambda x:clean_post_preview(x['body']),
            'clean_post_preview':clean_post_preview,'ai_review_text':ai_review_text,'rules':self.rules,
            'MessageNotModifiedError':type('MessageNotModifiedError',(Exception,),{}),
            'log':SimpleNamespace(exception=lambda *a,**k:None)
        })
        await mark(self.store.post, '❌ REJECTED')
        self.assertEqual(len(self.bot.edited),2)
        self.assertEqual([m[1] for m in self.bot.edited],[self.clean_ai,self.clean_original])
        self.assertTrue(all(m[2]['buttons'] is None for m in self.bot.edited))
        self.assertIn('REJECTED',self.bot.sent[0][1])
    def test_legacy_labels_can_be_stripped(self):
        legacy='🤖 <b>نسخه AI (ردشده)</b>\n\nتیتر\n\n<i>علت رد: خروجی ناقص است</i>'
        self.assertEqual(clean_post_preview(legacy),'تیتر')
        self.assertEqual(clean_post_preview('📝 <b>نسخه اصلی (برای بررسی دستی)</b>\n\nمتن\n\n❌ REJECTED'),'متن')
    def test_partial_candidate_still_channel_format_but_requires_edit(self):
        result=format_rejected_preview({'headline':'استان کردستان، ایران','body':''}, 'bad', source='Shin', rules=self.rules, credit='شین | shin')
        self.assertIn('#خبر | استان کردستان، ایران',result)
        self.assertIn('@HissAZone',result)
        self.assertNotIn('نسخه AI',result)
        self.assertNotIn('علت رد',result)
    def test_groq_rate_limit_honors_retry_after_header(self):
        import io
        from urllib.error import HTTPError
        from groq_transport_v27 import _http_error, cooldown_remaining
        err=HTTPError('https://api.groq.com',429,'Too Many Requests',
                      {'Retry-After':'720'},io.BytesIO(b'{"error":{"message":"limit reached"}}'))
        error=_http_error(err)
        self.assertIn('429',str(error))
        self.assertGreater(cooldown_remaining(),710)

    def test_publish_both_variants_preserves_identical_album_media(self):
        import json
        from formatter import delivery_parts, html_to_text, utf16_length
        tree=ast.parse((ROOT/'main.py').read_text('utf8'))
        fns=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))
             and n.name in ('media_batches','publish_steps')]
        self.assertEqual(len(fns),2)
        class AlbumCaptionTooLong(ValueError):pass
        scope={'delivery_parts':delivery_parts,'html_to_text':html_to_text,
               'utf16_length':utf16_length,'CAPTION_SAFE_LIMIT':1000,
               'AlbumCaptionTooLong':AlbumCaptionTooLong,
               'json':json,'media_items':lambda post: json.loads(post['media_json'])}
        exec(compile(ast.Module(body=fns,type_ignores=[]),'test_main','exec'),scope)
        album=[{'kind':'photo','relay_id':501},{'kind':'video','relay_id':502}]
        before=[]
        for variant_body in (self.clean_ai,self.clean_original):
            p={'body':variant_body,'body_format':'html','media_json':json.dumps(album)}
            steps=scope['publish_steps'](p)
            self.assertEqual([step[0] for step in steps],['relay','album_caption'])
            self.assertEqual(steps[0][1],album)
            self.assertEqual(steps[1][1],variant_body)
            before.append(steps[0][1])
        self.assertEqual(before[0],before[1])

    def test_no_api_key_rotation_on_429(self):
        transport=(ROOT/'groq_transport_v27.py').read_text(encoding='utf8')
        self.assertIn("if exc.code == 429:",transport)
        self.assertIn('Groq HTTP 429',transport)
        self.assertNotIn('GROQ_API_KEY_2',transport)

if __name__=='__main__':unittest.main()
