"""Offline permissions, storage, and presentation tests for on-demand tools."""
import unittest

from review_tools_v338 import original_preview, original_parts, status_text
import test_v331_db_reconnect as pg_fakes


class OriginalPreview(unittest.TestCase):
    def setUp(self):
        self.post = dict(id=8, state='pending', preview_id=90, ai_preview_id=91,
                         original_body='<b>متن اصلی ۱۴۰۵</b>', body='rewritten')

    def test_only_current_pending_preview(self):
        self.assertIsNone(original_preview(self.post, message_id=12))
        self.post['state'] = 'published'
        self.assertIsNone(original_preview(self.post, message_id=90))

    def test_preserves_raw_text_and_not_formatted_output(self):
        text = original_preview(self.post, message_id=91)
        self.assertIn('<b>متن اصلی ۱۴۰۵</b>', text)
        self.assertNotIn('rewritten', text)

    def test_legacy_and_media_only_distinct(self):
        self.post['original_body'] = None
        self.assertIn('قدیمی', original_preview(self.post, message_id=90))
        self.post['original_body'] = ''
        self.assertIn('فقط رسانه', original_preview(self.post, message_id=90))

    def test_utf16_limit_and_lossless_long_original(self):
        self.post['original_body'] = '🎃' * 4000
        text = original_preview(self.post, message_id=90)
        parts = original_parts(text)
        self.assertEqual(''.join(parts), text)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p.encode('utf-16-le')) // 2 <= 3800 for p in parts))

    def test_status_distinguishes_reservations_from_health(self):
        text = status_text({'counts': {'pending': 2}, 'settings': {
            'gemini_requests:2026-11-16': 500, 'gemini_pause_until': 125}},
            day='2026-11-16', limit=500, now=100,
            gemini_configured=True, groq_configured=False)
        self.assertIn('500/500', text)
        self.assertIn('رزروشده', text)
        self.assertIn('سقف روزانه تنظیم‌شده پر شده', text)
        self.assertIn('کلید تنظیم نشده', text)
        self.assertIn('منتظر تأیید: 2', text)
        self.assertIn('اتصال زنده را آزمایش نمی‌کند', text)

    def test_cooldown_is_shown_before_quota_limit(self):
        text = status_text({'counts': {}, 'settings': {'gemini_pause_until': 125}},
            day='2026-11-16', limit=500, now=100,
            gemini_configured=True, groq_configured=True)
        self.assertIn('حدود 1 دقیقه', text)


class ReviewStore(unittest.TestCase):
    setUp = pg_fakes.PgReconnectTests.setUp
    tearDown = pg_fakes.PgReconnectTests.tearDown
    new_store = pg_fakes.PgReconnectTests.new_store
    def test_original_is_preserved_at_enqueue_and_not_overwritten(self):
        store = self.new_store()
        store.enqueue(1, 2, 'name', 'url', 'متن خام', state='await_ai')
        sql, args = self.fake.connections[-1].commands[-1]
        self.assertIn('original_body', sql)
        self.assertEqual(args[-1], 'متن خام')
        with self.assertRaises(ValueError):
            store.change(1, original_body='overwrite')

    def test_status_is_read_only_and_filters_active_rows(self):
        store = self.new_store()
        commands = self.fake.connections[-1].commands
        start = len(commands)
        snapshot = store.review_status('2026-11-16')
        self.assertEqual(snapshot, {'counts': {}, 'settings': {}})
        new = commands[start:]
        self.assertEqual(len(new), 2)
        self.assertTrue(all(sql.startswith('SELECT') for sql, args in new))
        self.assertIn('WHERE state IN', new[0][0])
