"""No-network behavior checks for review callbacks and manual replacements."""
import ast
import asyncio
import html
from pathlib import Path
from types import SimpleNamespace
import unittest

from formatter import html_to_text, utf16_length
from manual_edit import render_preserving_edit, _styled
from review_presentation_v326 import clean_post_preview, ai_review_text
from review_edit_v339 import (PROMPT_FIELDS, full_variant_html, edit_prompt_text,
                             prompt_variant, render_review_edit, replace_command)

ROOT = Path(__file__).resolve().parent
RULES = {'footer_link_url': 'https://t.me/HissAZone', 'footer_link_label': '@HissAZone'}
OLD = ('<b>#خبر | خبر تازه از تبریز</b>\n\n'
       '<blockquote>یه جمله درباره اتفاق امروز.</blockquote>\n\n'
       '<a href="https://t.me/HissAZone">@HissAZone</a>')


def nested(name, env):
    tree = ast.parse((ROOT / 'main.py').read_text('utf-8'))
    main = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'main')
    fn = next(n for n in ast.walk(main) if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    fn.decorator_list = []
    scope = dict(env)
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'review_callback_under_test', 'exec'), scope)
    return scope[name]


def preview_text(post):
    tree = ast.parse((ROOT / 'main.py').read_text('utf-8'))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'preview_text')
    scope = dict(clean_post_preview=clean_post_preview, html_escape=html.escape,
                 utf16_length=utf16_length, html_to_text=html_to_text)
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'preview_under_test', 'exec'), scope)
    return scope['preview_text'](post)


class Store:
    def __init__(self, **changes):
        self.post = dict(id=339, state='pending', body=OLD, body_format='html',
                         preview_id=100, ai_preview_id=101, ai_candidate_body=OLD,
                         ai_rejected_preview=OLD, next_chunk=0, selected_variant='',
                         edit_sync_variant='', edit_prompt_id=None, edit_prompt_user=None,
                         edit_ai_prompt_id=None, edit_ai_prompt_user=None,
                         media_json='[{"relay_id":44,"kind":"photo"}]')
        self.post.update(changes)
        self.changes = []

    def get(self, pid):
        return dict(self.post) if pid == self.post['id'] else None

    def by_preview(self, mid):
        return dict(self.post) if mid in (self.post['preview_id'], self.post['ai_preview_id']) else None

    def by_edit_prompt(self, mid):
        return dict(self.post) if mid in (self.post.get('edit_prompt_id'), self.post.get('edit_ai_prompt_id')) else None

    def change(self, pid, **kwargs):
        self.changes.append(dict(kwargs))
        self.post.update(kwargs)


class Event:
    def __init__(self, text='متن تازه', mid=100, sender=7, chat=77, data=b'edit:339', reply_sender=8):
        self.sender_id, self.chat_id = sender, chat
        self.raw_text, self.message_id, self.data = text, mid, data
        self.is_reply = True
        self.message = SimpleNamespace(entities=None)
        self.replied = SimpleNamespace(id=mid, sender_id=reply_sender)
        self.answers, self.replies = [], []

    async def answer(self, *args, **kwargs):
        self.answers.append((args, kwargs))

    async def reply(self, *args, **kwargs):
        self.replies.append((args, kwargs))
        return SimpleNamespace(id=200)

    async def get_reply_message(self):
        return self.replied


class Bot:
    def __init__(self):
        self.edits, self.sent = [], []

    async def edit_message(self, *args, **kwargs):
        self.edits.append((args, kwargs))

    async def send_message(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return SimpleNamespace(id=200)


class NotModified(Exception):
    pass


class ReviewButtons(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store, self.bot = Store(), Bot()
        self.env = {
            'review_id': 77, 'review_peer': 77, 'approvers': {7}, 'store': self.store,
            'decision_lock': asyncio.Lock(), 'bot_me': SimpleNamespace(id=8, username='HissBot'), 'bot': self.bot,
            'rules': RULES, 'ai_review_text': ai_review_text,
            'preview_text': preview_text,
            'clean_post_preview': clean_post_preview,
            'render_preserving_edit': render_preserving_edit,
            'buttons': lambda pid, variant='original': [('publish', pid, variant), ('edit', pid), ('reject', pid)],
            'log': SimpleNamespace(exception=lambda *args: None, info=lambda *args: None),
            'MessageNotModifiedError': NotModified,
            'html_to_text': html_to_text, 'utf16_length': utf16_length, 'html_escape': html.escape,
            'PROMPT_FIELDS': PROMPT_FIELDS, 'full_variant_html': full_variant_html,
            'edit_prompt_text': edit_prompt_text, 'prompt_variant': prompt_variant,
            'render_review_edit': render_review_edit, 'replace_command': replace_command,
            'Button': SimpleNamespace(force_reply=lambda **kwargs: ('force_reply', kwargs)),
        }

    async def test_unauthorized_callback_has_no_draft_side_effect(self):
        event = Event(sender=99)
        await nested('on_action', self.env)(event)
        self.assertTrue(event.answers)
        self.assertEqual(self.store.changes, [])
        self.assertEqual(self.bot.sent, [])

    async def test_wrong_chat_callback_has_no_draft_side_effect(self):
        event = Event(chat=88)
        await nested('on_action', self.env)(event)
        self.assertEqual(self.store.changes, [])
        self.assertEqual(self.bot.sent, [])

    async def test_stale_preview_callback_cannot_edit_other_draft(self):
        event = Event(mid=102)
        await nested('on_action', self.env)(event)
        self.assertTrue(event.answers)
        self.assertEqual(self.store.changes, [])
        self.assertEqual(self.bot.sent, [])

    async def test_unauthorized_reply_cannot_replace_draft(self):
        await nested('on_edit_reply', self.env)(Event(sender=99))
        self.assertEqual(self.store.changes, [])
        self.assertEqual(self.bot.edits, [])

    async def test_wrong_chat_reply_cannot_replace_draft(self):
        await nested('on_edit_reply', self.env)(Event(chat=88))
        self.assertEqual(self.store.changes, [])
        self.assertEqual(self.bot.edits, [])

    async def test_reply_to_non_bot_message_does_not_replace_draft(self):
        await nested('on_edit_reply', self.env)(Event(reply_sender=99))
        self.assertEqual(self.store.changes, [])
        self.assertEqual(self.bot.edits, [])

    async def test_full_replacement_both_variants_preserves_media_and_visible_text(self):
        for variant, mid, field in [('original', 100, 'body'), ('ai', 101, 'ai_candidate_body')]:
            with self.subTest(variant=variant):
                self.setUp()
                replacement = html_to_text(OLD).replace('اتفاق امروز', 'رویداد امروز')
                original_media = self.store.post['media_json']
                await nested('on_edit_reply', self.env)(Event(text=replacement, mid=mid))
                self.assertEqual(_styled(self.store.post[field])[0], replacement)
                self.assertIn('<b>', self.store.post[field])
                self.assertIn('<blockquote>', self.store.post[field])
                self.assertIn('<a href=', self.store.post[field])
                self.assertEqual(self.store.post['media_json'], original_media)
                self.assertEqual(self.store.post['state'], 'pending')

    async def test_partial_publication_cannot_accept_a_new_replacement(self):
        self.store.post.update(next_chunk=1, selected_variant='original')
        previous = self.store.post['body']
        await nested('on_edit_reply', self.env)(Event(text='این متن نباید جایگزین شود'))
        self.assertEqual(self.store.post['body'], previous)
        self.assertEqual(self.bot.edits, [])

    async def test_edit_button_opens_targeted_force_reply_for_each_variant(self):
        for variant, mid in [('original', 100), ('ai', 101)]:
            with self.subTest(variant=variant):
                self.setUp()
                action = 'edit_ai' if variant == 'ai' else 'edit'
                await nested('on_action', self.env)(Event(mid=mid, data=(action + ':339').encode()))
                self.assertEqual(len(self.bot.sent), 1)
                args, kwargs = self.bot.sent[0]
                self.assertEqual(kwargs['reply_to'], mid)
                self.assertEqual(kwargs['buttons'][0], 'force_reply')
                self.assertIn('tg://user?id=7', args[1])
                id_field, user_field = PROMPT_FIELDS[variant]
                self.assertEqual(self.store.post[id_field], 200)
                self.assertEqual(self.store.post[user_field], 7)

    async def test_prompt_reply_resolves_variant_and_rejects_another_editor(self):
        for variant, id_field, user_field, body_field in [
            ('original', 'edit_prompt_id', 'edit_prompt_user', 'body'),
            ('ai', 'edit_ai_prompt_id', 'edit_ai_prompt_user', 'ai_candidate_body')]:
            with self.subTest(variant=variant):
                self.setUp()
                self.env['approvers'] = {7, 9}
                self.store.post.update({id_field: 200, user_field: 7})
                fn = nested('on_edit_reply', self.env)
                await fn(Event(mid=200, sender=9, text='این ویرایش مجاز نیست'))
                self.assertEqual(self.store.changes, [])
                await fn(Event(mid=200, sender=7, text='متن کامل ویرایش‌شده'))
                self.assertEqual(_styled(self.store.post[body_field])[0], 'متن کامل ویرایش‌شده')
                self.assertIsNone(self.store.post[id_field])

    async def test_stale_prompt_reply_cannot_replace_draft(self):
        self.store.post.update(edit_prompt_id=201, edit_prompt_user=7)
        await nested('on_edit_reply', self.env)(Event(mid=200))
        self.assertEqual(self.store.changes, [])

    async def test_partial_ai_requires_full_replacement_before_publishable(self):
        self.store.post.update(ai_candidate_body='', ai_rejected_preview='<b>نسخه ناقص</b>')
        fn = nested('on_edit_reply', self.env)
        await fn(Event(mid=101, text='/replace\nنسخه\nمتن'))
        self.assertEqual(self.store.changes, [])
        await fn(Event(mid=101, text='نسخه کامل جایگزین برای بررسی'))
        self.assertEqual(_styled(self.store.post['ai_candidate_body'])[0], 'نسخه کامل جایگزین برای بررسی')

    async def test_wrong_bot_replace_command_cannot_become_full_replacement(self):
        await nested('on_edit_reply', self.env)(Event(text='/replace@OtherBot\nخبر\nگزارش'))
        self.assertEqual(self.store.changes, [])

    async def test_long_full_replacements_keep_complete_body_with_bounded_previews(self):
        long_text = 'تیتر خبر\n\n' + 'جمله بلند برای آزمایش متن کامل. ' * 160
        for mid, field in [(100, 'body'), (101, 'ai_candidate_body')]:
            with self.subTest(mid=mid):
                self.setUp()
                await nested('on_edit_reply', self.env)(Event(mid=mid, text=long_text))
                self.assertEqual(_styled(self.store.post[field])[0], long_text)
                display = self.bot.edits[0][0][2]
                self.assertIn('[پیش‌نمایش کوتاه‌شده است]', display)
                self.assertLessEqual(utf16_length(html_to_text(display)), 3800)

    async def test_failed_telegram_edit_keeps_dirty_flag_and_publish_only_resyncs(self):
        async def fail_edit(*args, **kwargs):
            raise OSError('simulated Telegram failure')
        self.bot.edit_message = fail_edit
        await nested('on_edit_reply', self.env)(Event(text='متن کامل جدید'))
        self.assertEqual(self.store.post['edit_sync_variant'], 'original')
        self.assertEqual(_styled(self.store.post['body'])[0], 'متن کامل جدید')
        self.assertEqual(self.store.post['state'], 'pending')
        # A failed recovery also must not clear the marker or publish.
        fn = nested('on_action', self.env)
        await fn(Event(data=b'publish:339'))
        self.assertEqual(self.store.post['edit_sync_variant'], 'original')
        self.assertEqual(self.bot.sent, [])
        # Restore Telegram: first Publish synchronizes only; another explicit
        # click would be needed before publication.
        self.bot.edit_message = Bot.edit_message.__get__(self.bot)
        await fn(Event(data=b'publish:339'))
        self.assertEqual(self.store.post['edit_sync_variant'], '')
        self.assertEqual(self.store.post['state'], 'pending')
        self.assertEqual(self.bot.sent, [])
        self.assertEqual(len(self.bot.edits), 1)


class QuickReplace(unittest.TestCase):
    def test_unique_replacement_keeps_title_quote_link_and_visible_text(self):
        edited = render_review_edit('/replace\nاتفاق امروز\nرویداد امروز', OLD)
        self.assertEqual(_styled(edited)[0], html_to_text(OLD).replace('اتفاق امروز', 'رویداد امروز'))
        self.assertIn('<b>#خبر | خبر تازه از تبریز</b>', edited)
        self.assertIn('<blockquote>یه جمله درباره رویداد امروز.</blockquote>', edited)
        self.assertIn('<a href="https://t.me/HissAZone">@HissAZone</a>', edited)

    def test_missing_duplicate_and_overlapping_matches_are_rejected(self):
        for text, old in [('سلام', 'نیست'), ('سلام سلام', 'سلام'), ('aaaa', 'aaa')]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    render_review_edit('/replace\n' + old + '\nجایگزین', text)

    def test_replacement_characters_are_literal_not_html_or_markdown(self):
        text = '<b>مقدار قبلی</b>\n\nمتن باقی‌مانده'
        new = '**آزمایشی** <b>خام</b> [عنوان](https://example.com) & 🎃'
        edited = render_review_edit('/replace\nمقدار قبلی\n' + new, text)
        self.assertEqual(_styled(edited)[0], new + '\n\nمتن باقی‌مانده')
        self.assertNotIn('<a href=', edited)
        self.assertIn('&lt;b&gt;خام&lt;/b&gt;', edited)

    def test_long_stored_text_tail_survives_quick_replace(self):
        old = '<b>تیتر نمونه</b>\n\n' + 'قسمت طولانی خبر. ' * 350 + '\n\n<blockquote>پایان منحصربه‌فرد</blockquote>'
        edited = render_review_edit('/replace\nتیتر نمونه\nعنوان تازه', old)
        self.assertEqual(_styled(edited)[0], _styled(old)[0].replace('تیتر نمونه', 'عنوان تازه'))
        self.assertIn('<blockquote>پایان منحصربه‌فرد</blockquote>', edited)
        self.assertIn('<b>عنوان تازه</b>', edited)

    def test_incomplete_command_and_truncated_preview_are_rejected(self):
        for command in ['/replace', '/replace\nسلام', '/replace\nسلام\n', '/replace\nسلام\nتازه\nاضافی']:
            with self.subTest(command=command):
                with self.assertRaises(ValueError):
                    render_review_edit(command, 'سلام')
        with self.assertRaises(ValueError):
            render_review_edit('تیتر\n[پیش‌نمایش کوتاه‌شده است]', OLD)

    def test_bot_qualified_commands_match_only_this_bot(self):
        self.assertEqual(replace_command('/replace@HissBot\nold\nnew', 'hissbot'), ('old', 'new'))
        self.assertIsNone(replace_command('/replace@OtherBot\nold\nnew', 'hissbot'))


class PromptBinding(unittest.TestCase):
    def test_newest_prompt_is_bound_to_user_and_variant(self):
        post = dict(edit_prompt_id=200, edit_prompt_user=7, edit_ai_prompt_id=201, edit_ai_prompt_user=9)
        self.assertEqual(prompt_variant(post, 200, 7), 'original')
        self.assertEqual(prompt_variant(post, 201, 9), 'ai')
        self.assertIsNone(prompt_variant(post, 200, 9))
        post['edit_prompt_id'] = 202
        self.assertIsNone(prompt_variant(post, 200, 7))
        self.assertEqual(prompt_variant(post, 202, 7), 'original')

    def test_instruction_mentions_user_full_replacement_and_media(self):
        prompt = edit_prompt_text(339, 7)
        self.assertIn('tg://user?id=7', prompt)
        self.assertIn('جایگزین کل متن', prompt)
        self.assertIn('رسانه‌ها', prompt)
        self.assertIn('/replace', prompt)

    def test_full_source_is_used_for_each_variant_not_preview(self):
        store = Store(body='متن عادی <تازه>', body_format='text', ai_candidate_body='<b>متن هوش مصنوعی</b>')
        self.assertEqual(full_variant_html(store.post, 'original'), 'متن عادی &lt;تازه&gt;')
        self.assertEqual(full_variant_html(store.post, 'ai'), '<b>متن هوش مصنوعی</b>')


if __name__ == '__main__':
    unittest.main()
