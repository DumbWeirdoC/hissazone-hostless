"""Offline regression checks for Telegram Edit preserving rich formatting."""
import unittest
from unittest.mock import patch
from pathlib import Path
from manual_edit import render_preserving_edit, _styled


ORIGINAL = (
    '<b>#خبر | خبر امروز سنندج</b>\n\n'
    'یه خبر کوتاه از شهر سنندج منتشر شد.\n\n'
    '<blockquote>شین|shin</blockquote>\n\n'
    '🎃 یه زون برای همه‌چی! | <a href="https://t.me/HissAZone">@HissAZone</a>'
)


class PreserveFormatTests(unittest.TestCase):
    def visible(self, result):
        return _styled(result)[0]

    def test_unformatted_copy_exactly_preserves_all_tags(self):
        raw, _ = _styled(ORIGINAL)
        self.assertEqual(render_preserving_edit(raw, ORIGINAL), ORIGINAL)

    def test_body_edit_keeps_headline_quote_signature_and_link(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('یه خبر کوتاه', 'یه گزارش تازه')
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertIn('<b>#خبر | خبر امروز سنندج</b>', output)
        self.assertIn('<blockquote>شین|shin</blockquote>', output)
        self.assertIn('<a href="https://t.me/HissAZone">@HissAZone</a>', output)

    def test_headline_edit_stays_bold(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('خبر امروز سنندج', 'گزارش جدید سنندج')
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertIn('<b>#خبر | ', output)
        self.assertIn('گزارش جدید سنندج</b>', output)

    def test_edited_blockquote_remains_quote(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('شین|shin', 'شین | shin')
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertIn('<blockquote>شین | shin</blockquote>', output)

    def test_dont_restore_removed_signature_or_source(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.split('\n\n')[0] + '\n\nمتن تغییر کرد'
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertNotIn('@HissAZone', output)
        self.assertNotIn('شین|shin', output)
        self.assertNotIn('<a href=', output)

    def test_link_text_changed_cannot_reuse_wrong_url(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('@HissAZone', '@NewChannel')
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertNotIn('<a href=', output)

    def test_added_text_around_existing_link_doesnt_extend_link(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw + ' – خبر جدید'
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertIn('<a href="https://t.me/HissAZone">@HissAZone</a> – خبر جدید', output)

    def test_escape_literal_html_in_pasted_text(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('یه خبر کوتاه', 'امروز <فوری> & یه خبر')
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertIn('&lt;فوری&gt; &amp;', output)

    def test_non_bmp_emoji_keeps_output_and_tags(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('خبر امروز', '🚨 خبر جدید')
        output = render_preserving_edit(newer, ORIGINAL)
        self.assertEqual(self.visible(output), newer)
        self.assertIn('<blockquote>', output)
        self.assertIn('<a href=', output)

    def test_explicit_new_telegram_formatting_remains_and_old_tags_survive(self):
        raw, _ = _styled(ORIGINAL)
        newer = raw.replace('یه خبر کوتاه', 'یه گزارش تازه')
        explicit = newer.replace('گزارش تازه', '<i>گزارش تازه</i>')
        with patch('manual_edit.render_complete_edit', return_value=explicit):
            output = render_preserving_edit(newer, ORIGINAL, entities=['fake'])
        self.assertEqual(self.visible(output), newer)
        self.assertIn('<i>گزارش تازه</i>', output)
        self.assertIn('<b>#خبر |', output)
        self.assertIn('<blockquote>شین|shin</blockquote>', output)

    def test_plain_clipboard_unchanged_does_not_add_ai_calls(self):
        # Source-level: the new Edit-only transformer is synchronous and has no
        # Groq imports, network requests or API keys.
        source = Path(__file__).with_name('manual_edit.py').read_text('utf-8')
        self.assertNotIn('groq_transport', source)
        self.assertNotIn('GROQ_API_KEY', source)
        self.assertNotIn('requests.post(', source)

    def test_main_integrates_both_ai_and_original_replies(self):
        main = Path(__file__).with_name('main.py').read_text('utf-8')
        self.assertIn('old_display = (ai_review_text(post, rules) if is_ai else preview_text(post))', main)
        self.assertIn('edited = render_preserving_edit(', main)
        self.assertIn('store.change(post[\'id\'], ai_candidate_body=edited', main)
        self.assertIn('store.change(post[\'id\'], body=edited', main)


if __name__ == '__main__':
    unittest.main()
