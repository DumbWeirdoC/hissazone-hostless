"""Offline migration and durable editing-state checks."""
import unittest

import test_v331_db_reconnect as pg_fakes


class ReviewStorage(unittest.TestCase):
    setUp = pg_fakes.PgReconnectTests.setUp
    tearDown = pg_fakes.PgReconnectTests.tearDown
    new_store = pg_fakes.PgReconnectTests.new_store

    def test_edit_schema_is_additive_and_has_no_history_table(self):
        self.new_store()
        sql = [command for command, _ in self.fake.connections[-1].commands]
        for field in ('edit_prompt_id', 'edit_prompt_user', 'edit_ai_prompt_id',
                      'edit_ai_prompt_user', 'edit_sync_variant'):
            self.assertTrue(any('ADD COLUMN IF NOT EXISTS ' + field + ' ' in command for command in sql))
        self.assertFalse(any('CREATE TABLE' in command and 'edit_' in command for command in sql))

    def test_new_text_and_sync_marker_are_atomic_single_statement(self):
        store = self.new_store()
        commands = self.fake.connections[-1].commands
        before = len(commands)
        store.change(8, body='<b>جدید</b>', body_format='html', edit_sync_variant='original',
                     edit_prompt_id=None, edit_prompt_user=None)
        self.assertEqual(len(commands), before + 1)
        sql, args = commands[-1]
        self.assertIn('UPDATE posts SET', sql)
        self.assertIn('edit_sync_variant=%s', sql)
        self.assertIn('body=%s', sql)
        self.assertEqual(args[-1], 8)

    def test_prompt_lookup_bound_to_pending_draft_and_both_variants(self):
        store = self.new_store()
        store.by_edit_prompt(991)
        sql, args = self.fake.connections[-1].commands[-1]
        self.assertIn("state='pending'", sql)
        self.assertIn('edit_prompt_id=%s OR edit_ai_prompt_id=%s', sql)
        self.assertEqual(args, (991, 991))
