'''PostgreSQL storage for HissAZone V32.5 on Hostless.

Only host-provided DATABASE_URL is used; no local SQLite file or user data.
One connection, autocommit for original Store.commit behaviour.
Explicit transactions preserve the atomic checkpoint initialization.
'''
import json
import os
import time
import psycopg
from psycopg.rows import dict_row


class Store:
    def __init__(self, path=None):
        url = os.environ.get('DATABASE_URL')
        if not url:
            raise RuntimeError('Missing DATABASE_URL (Hostless PostgreSQL connection string)')
        # PgBouncer can use transaction pooling; disable prepared statements.
        self.db = psycopg.connect(url, autocommit=True, row_factory=dict_row,
                                  prepare_threshold=None, connect_timeout=15)
        self.db.execute('''CREATE TABLE IF NOT EXISTS checkpoints (
            source_id BIGINT PRIMARY KEY, last_id BIGINT NOT NULL)''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS poll_markers (
            source_id BIGINT PRIMARY KEY, last_id BIGINT NOT NULL)''')
        # Store Groq cooldown across worker restarts to avoid quota hammering.
        self.db.execute('''CREATE TABLE IF NOT EXISTS runtime_settings (
            key TEXT PRIMARY KEY, value DOUBLE PRECISION NOT NULL)''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS posts (
            id BIGSERIAL PRIMARY KEY,
            source_id BIGINT NOT NULL, message_id BIGINT NOT NULL,
            source_name TEXT NOT NULL, source_url TEXT NOT NULL,
            body TEXT NOT NULL, body_format TEXT NOT NULL DEFAULT 'plain',
            state TEXT NOT NULL DEFAULT 'queued', preview_id BIGINT,
            next_chunk BIGINT NOT NULL DEFAULT 0,
            UNIQUE(source_id, message_id))''')
        columns = {
            'body_format': "TEXT NOT NULL DEFAULT 'plain'",
            'media_ids_json': "TEXT NOT NULL DEFAULT '[]'",
            'media_json': "TEXT NOT NULL DEFAULT '[]'",
            'preview_media_next': 'BIGINT NOT NULL DEFAULT 0',
            'next_retry_at': 'DOUBLE PRECISION NOT NULL DEFAULT 0',
            'source_credit': "TEXT NOT NULL DEFAULT ''",
            'album_caption_target_id': 'BIGINT',
            'ai_attempts': 'BIGINT NOT NULL DEFAULT 0',
            'ai_review_fallback': 'BIGINT NOT NULL DEFAULT 0',
            'ai_rejected_preview': "TEXT NOT NULL DEFAULT ''",
            'ai_rejected_sent': 'BIGINT NOT NULL DEFAULT 0',
            'ai_preview_id': 'BIGINT',
            'ai_intro_id': 'BIGINT',
            'original_intro_id': 'BIGINT',
            'review_cleaned_v328': 'BIGINT NOT NULL DEFAULT 0',
            'ai_candidate_body': "TEXT NOT NULL DEFAULT ''",
            'selected_variant': "TEXT NOT NULL DEFAULT ''",
        }
        for name, declaration in columns.items():
            # Names from hard-coded constants only; safe to interpolate.
            self.db.execute(f'ALTER TABLE posts ADD COLUMN IF NOT EXISTS {name} {declaration}')

    def legacy_review_posts(self, limit=100):
        """Recent existing Telegram previews that need a one-time format repair."""
        return self.db.execute('''SELECT * FROM posts
            WHERE review_cleaned_v328=0
              AND state IN ('queued', 'pending', 'published', 'rejected')
              AND (ai_preview_id IS NOT NULL OR preview_id IS NOT NULL
                   OR ai_intro_id IS NOT NULL OR original_intro_id IS NOT NULL)
            ORDER BY id DESC LIMIT %s''', (int(limit),)).fetchall()

    def ai_pause_until(self):
        row = self.db.execute('SELECT value FROM runtime_settings WHERE key=%s',
                              ('groq_pause_until',)).fetchone()
        return float(row['value']) if row else 0.0

    def set_ai_pause_until(self, when):
        self.db.execute('''INSERT INTO runtime_settings (key,value) VALUES (%s,%s)
            ON CONFLICT (key) DO UPDATE SET value=GREATEST(runtime_settings.value, EXCLUDED.value)''',
            ('groq_pause_until', float(when)))

    def checkpoint(self, source_id):
        row = self.db.execute('SELECT last_id FROM checkpoints WHERE source_id=%s',
                              (source_id,)).fetchone()
        return row['last_id'] if row else None

    def poll_marker(self, source_id):
        row = self.db.execute('SELECT last_id FROM poll_markers WHERE source_id=%s',
                              (source_id,)).fetchone()
        return row['last_id'] if row else None

    def mark_polled(self, source_id, message_id):
        self.db.execute('''INSERT INTO poll_markers(source_id,last_id) VALUES (%s,%s)
            ON CONFLICT(source_id) DO UPDATE SET last_id=GREATEST(poll_markers.last_id,excluded.last_id)''',
            (source_id, message_id))

    def advance(self, source_id, message_id):
        self.db.execute('''INSERT INTO checkpoints(source_id,last_id) VALUES (%s,%s)
            ON CONFLICT(source_id) DO UPDATE SET last_id=GREATEST(checkpoints.last_id,excluded.last_id)''',
            (source_id, message_id))

    def reset_to_current(self, source_id, latest_id):
        with self.db.transaction():
            self.db.execute('''INSERT INTO checkpoints(source_id,last_id) VALUES (%s,%s)
                ON CONFLICT(source_id) DO UPDATE SET last_id=GREATEST(checkpoints.last_id,excluded.last_id)''',
                (source_id, latest_id))
            self.db.execute('''INSERT INTO poll_markers(source_id,last_id) VALUES (%s,%s)
                ON CONFLICT(source_id) DO UPDATE SET last_id=GREATEST(poll_markers.last_id,excluded.last_id)''',
                (source_id, latest_id))
        return max(self.checkpoint(source_id), self.poll_marker(source_id))

    def skip_unprocessed_on_start(self):
        result = self.db.execute('''UPDATE posts SET state='skipped_on_start', next_retry_at=0
            WHERE state IN ('await_media','await_ai','queued')
            AND NOT (state='queued' AND (ai_preview_id IS NOT NULL OR preview_id IS NOT NULL
                     OR ai_intro_id IS NOT NULL OR original_intro_id IS NOT NULL))''')
        return result.rowcount

    def enqueue(self, source_id, message_id, name, url, text, *, state, media_ids=None):
        result = self.db.execute('''INSERT INTO posts
            (source_id,message_id,source_name,source_url,body,body_format,state,media_ids_json)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(source_id,message_id) DO NOTHING''',
            (source_id, message_id, name, url, text, 'raw', state, json.dumps(media_ids or [])))
        return bool(result.rowcount)

    def get(self, post_id):
        return self.db.execute('SELECT * FROM posts WHERE id=%s', (post_id,)).fetchone()

    def by_preview(self, message_id):
        return self.db.execute('SELECT * FROM posts WHERE preview_id=%s OR ai_preview_id=%s',
                               (message_id, message_id)).fetchone()

    def waiting(self, state):
        return self.db.execute('''SELECT id FROM posts WHERE state=%s AND next_retry_at <= %s
                                  ORDER BY id LIMIT 10''', (state, time.time())).fetchall()

    def change(self, post_id, **fields):
        allowed = {'state', 'preview_id', 'body', 'body_format', 'next_chunk',
                   'media_json', 'preview_media_next', 'next_retry_at', 'source_credit',
                   'album_caption_target_id', 'ai_attempts', 'ai_review_fallback',
                   'ai_rejected_preview', 'ai_rejected_sent', 'ai_preview_id',
                   'ai_candidate_body', 'selected_variant',
                   'ai_intro_id', 'original_intro_id', 'review_cleaned_v328'}
        if not fields or set(fields) - allowed:
            raise ValueError('Unexpected database update fields')
        keys = list(fields)
        statement = 'UPDATE posts SET ' + ', '.join(k+'=%s' for k in keys) + ' WHERE id=%s'
        self.db.execute(statement, [fields[k] for k in keys] + [post_id])

    def close(self):
        self.db.close()
