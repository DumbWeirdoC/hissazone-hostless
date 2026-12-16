'''PostgreSQL storage for HissAZone V32.5 on Hostless.

Only host-provided DATABASE_URL is used; no local SQLite file or user data.
One connection, autocommit for original Store.commit behaviour.
Explicit transactions preserve the atomic checkpoint initialization.
'''
import json
import os
import time
import logging
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row


LOG = logging.getLogger('channel_reviewer')


class DatabaseUnavailableError(RuntimeError):
    """Database unreachable; the service should pause, NOT spam errors or restart Telegram."""


class ResilientConnection:
    """A long-lived psycopg connection with bounded reconnection on disconnect.

    HissAZone Store operations are single-statement SELECT, idempotent UPDATE,
    UPSERT, or DDL. After a network disconnect a single statement can safely be
    retried once. The multi-statement transaction is retried as a whole by Store.
    """

    def __init__(self, url, *, reconnect_seconds=10.0):
        self.url = url
        self.reconnect_seconds = float(reconnect_seconds)
        self._conn = None
        self._next_attempt = 0.0
        self._shutdown = False
        self._inside_transaction = False
        self._connect(initial=True)

    @property
    def closed(self):
        return self._shutdown or self._conn is None or self._conn.closed

    @property
    def broken(self):
        return self._conn is None or self._conn.broken

    def _connect(self, *, initial=False):
        if self._shutdown:
            raise DatabaseUnavailableError('PostgreSQL connection was explicitly closed')
        now = time.monotonic()
        if now < self._next_attempt:
            raise DatabaseUnavailableError('PostgreSQL disconnected; reconnect backoff active')
        old = self._conn
        self._conn = None
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        try:
            self._conn = psycopg.connect(
                self.url, autocommit=True, row_factory=dict_row,
                prepare_threshold=None, connect_timeout=15,
            )
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            # Configuration/authentication failures are NOT transient outages.
            sqlstate = getattr(exc, 'sqlstate', None)
            if sqlstate and not (sqlstate.startswith('08') or sqlstate in
                                 ('57P01', '57P02', '57P03', '53300')):
                raise
            self._next_attempt = time.monotonic() + self.reconnect_seconds
            raise DatabaseUnavailableError('PostgreSQL is not available for reconnection') from exc
        self._next_attempt = 0.0
        if not initial:
            LOG.info('HISSAZONE V33.1: PostgreSQL connection restored')

    @staticmethod
    def _is_disconnect(exc, conn):
        # An OperationalError can also be a query cancel or a server-side SQL
        # error. Only reconnect for errors indicating a LOST connection.
        sqlstate = getattr(exc, 'sqlstate', None)
        return (conn is None or conn.closed or conn.broken or
                (sqlstate is not None and
                 (sqlstate.startswith('08') or sqlstate in ('57P01', '57P02', '57P03')))
                or (sqlstate is None and isinstance(exc, psycopg.OperationalError)))

    def execute(self, statement, params=None):
        if self.closed:
            self._connect()
        try:
            if params is None:
                return self._conn.execute(statement)
            return self._conn.execute(statement, params)
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            if self._inside_transaction or not self._is_disconnect(exc, self._conn):
                raise
            # Exactly ONE retry; never spin on a failed database.
            LOG.warning('PostgreSQL connection dropped; attempting one reconnect')
            self._connect()
            if params is None:
                return self._conn.execute(statement)
            return self._conn.execute(statement, params)

    @contextmanager
    def transaction(self):
        if self.closed:
            self._connect()
        self._inside_transaction = True
        try:
            with self._conn.transaction():
                yield
        finally:
            self._inside_transaction = False

    def recover_transaction(self, exc):
        if not self._is_disconnect(exc, self._conn):
            return False
        self._connect()
        return True

    def close(self):
        self._shutdown = True
        if self._conn is not None:
            self._conn.close()


class Store:
    def __init__(self, path=None):
        url = os.environ.get('DATABASE_URL')
        if not url:
            raise RuntimeError('Missing DATABASE_URL (Hostless PostgreSQL connection string)')
        # PgBouncer can use transaction pooling; disable prepared statements.
        self.db = ResilientConnection(url, reconnect_seconds=float(os.getenv('DB_RECONNECT_SECONDS', '10')))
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
            # NULL means this older draft predates raw-text preservation.
            'original_body': 'TEXT',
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
            'edit_prompt_id': 'BIGINT',
            'edit_prompt_user': 'BIGINT',
            'edit_ai_prompt_id': 'BIGINT',
            'edit_ai_prompt_user': 'BIGINT',
            'edit_sync_variant': "TEXT NOT NULL DEFAULT ''",
        }
        for name, declaration in columns.items():
            # Names from hard-coded constants only; safe to interpolate.
            self.db.execute(f'ALTER TABLE posts ADD COLUMN IF NOT EXISTS {name} {declaration}')
        self.db.execute('''CREATE INDEX IF NOT EXISTS posts_active_state_v338
            ON posts (state) WHERE state IN
            ('await_media','await_ai','queued','pending','publishing')''')

    def review_status(self, day):
        """On-demand local counters only; never contact an AI or Telegram source."""
        counts = self.db.execute('''SELECT state, count(*) AS n FROM posts
            WHERE state IN ('await_media','await_ai','queued','pending','publishing')
            GROUP BY state''').fetchall()
        settings = self.db.execute('''SELECT key,value FROM runtime_settings
            WHERE key IN (%s,%s,%s)''',
            ('gemini_requests:' + day, 'gemini_pause_until', 'groq_pause_until')).fetchall()
        return {'counts': {r['state']: int(r['n']) for r in counts},
                'settings': {r['key']: float(r['value']) for r in settings}}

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

    def gemini_pause_until(self):
        row = self.db.execute('SELECT value FROM runtime_settings WHERE key=%s',
                              ('gemini_pause_until',)).fetchone()
        return float(row['value']) if row else 0.0

    def set_gemini_pause_until(self, when):
        self.db.execute('''INSERT INTO runtime_settings (key,value) VALUES (%s,%s)
            ON CONFLICT (key) DO UPDATE SET value=GREATEST(runtime_settings.value, EXCLUDED.value)''',
            ('gemini_pause_until', float(when)))

    def reserve_gemini_request(self, day, limit):
        """Atomic conservative reservation BEFORE a call; survives restarts."""
        if limit <= 0:
            return False
        row = self.db.execute('''INSERT INTO runtime_settings (key,value) VALUES (%s,1)
            ON CONFLICT (key) DO UPDATE SET value=runtime_settings.value+1
            WHERE runtime_settings.value < %s RETURNING value''',
            ('gemini_requests:' + day, int(limit))).fetchone()
        return row is not None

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
        # Retrying the WHOLE transaction avoids reconnecting in the middle of it.
        # Both writes are monotone UPSERTs, so repeating them is safe.
        for attempt in range(2):
            try:
                with self.db.transaction():
                    self.db.execute('''INSERT INTO checkpoints(source_id,last_id) VALUES (%s,%s)
                        ON CONFLICT(source_id) DO UPDATE SET last_id=GREATEST(checkpoints.last_id,excluded.last_id)''',
                        (source_id, latest_id))
                    self.db.execute('''INSERT INTO poll_markers(source_id,last_id) VALUES (%s,%s)
                        ON CONFLICT(source_id) DO UPDATE SET last_id=GREATEST(poll_markers.last_id,excluded.last_id)''',
                        (source_id, latest_id))
                break
            except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                if attempt or not self.db.recover_transaction(exc):
                    raise
        return max(self.checkpoint(source_id), self.poll_marker(source_id))

    def skip_unprocessed_on_start(self):
        result = self.db.execute('''UPDATE posts SET state='skipped_on_start', next_retry_at=0
            WHERE state IN ('await_media','await_ai','queued')
            AND NOT (state='queued' AND (ai_preview_id IS NOT NULL OR preview_id IS NOT NULL
                     OR ai_intro_id IS NOT NULL OR original_intro_id IS NOT NULL))''')
        return result.rowcount

    def enqueue(self, source_id, message_id, name, url, text, *, state, media_ids=None):
        result = self.db.execute('''INSERT INTO posts
            (source_id,message_id,source_name,source_url,body,body_format,state,media_ids_json,original_body)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(source_id,message_id) DO NOTHING''',
            (source_id, message_id, name, url, text, 'raw', state, json.dumps(media_ids or []), text))
        return bool(result.rowcount)

    def get(self, post_id):
        return self.db.execute('SELECT * FROM posts WHERE id=%s', (post_id,)).fetchone()

    def by_preview(self, message_id):
        return self.db.execute('SELECT * FROM posts WHERE preview_id=%s OR ai_preview_id=%s',
                               (message_id, message_id)).fetchone()

    def by_edit_prompt(self, message_id):
        return self.db.execute('''SELECT * FROM posts
            WHERE state='pending' AND (edit_prompt_id=%s OR edit_ai_prompt_id=%s)''',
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
                   'ai_intro_id', 'original_intro_id', 'review_cleaned_v328',
                   'edit_prompt_id', 'edit_prompt_user', 'edit_ai_prompt_id',
                   'edit_ai_prompt_user', 'edit_sync_variant'}
        if not fields or set(fields) - allowed:
            raise ValueError('Unexpected database update fields')
        keys = list(fields)
        statement = 'UPDATE posts SET ' + ', '.join(k+'=%s' for k in keys) + ' WHERE id=%s'
        self.db.execute(statement, [fields[k] for k in keys] + [post_id])

    def close(self):
        self.db.close()
