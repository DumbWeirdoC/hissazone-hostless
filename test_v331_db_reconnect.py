"""Offline tests for PostgreSQL reconnect without an actual DB or credentials."""
import importlib.util
from pathlib import Path
import sys
import time
import types
import unittest
from contextlib import contextmanager
from unittest.mock import patch

class OperationalError(Exception):
    def __init__(self, msg, sqlstate=None):
        super().__init__(msg)
        self.sqlstate = sqlstate

class InterfaceError(Exception):
    pass

class FakeResult:
    def __init__(self, rows=None, rowcount=1):
        self.rows = rows or []
        self.rowcount = rowcount
    def fetchone(self):
        return self.rows[0] if self.rows else None
    def fetchall(self):
        return self.rows

class FakeConnection:
    def __init__(self):
        self.closed = False
        self.broken = False
        self.commands = []
        self.fail_next = None
        self.fail_in_transaction = 0
        self.transaction_active = False
    def execute(self, sql, args=None):
        if self.closed:
            raise OperationalError('the connection is closed')
        if self.fail_next:
            exc = self.fail_next
            self.fail_next = None
            if exc.sqlstate is None or (exc.sqlstate and exc.sqlstate.startswith('08')):
                self.closed = True
                self.broken = True
            raise exc
        if self.transaction_active and self.fail_in_transaction:
            self.fail_in_transaction -= 1
            if not self.fail_in_transaction:
                self.closed = True
                self.broken = True
                raise OperationalError('connection is closed')
        self.commands.append((sql, args))
        if 'SELECT last_id FROM poll_markers' in sql:
            return FakeResult([{'last_id': 42}])
        if 'SELECT last_id FROM checkpoints' in sql:
            return FakeResult([{'last_id': 20}])
        if 'SELECT value FROM runtime_settings' in sql:
            return FakeResult([{'value': 12.5}])
        if 'SELECT count(*)' in sql:
            return FakeResult([{'n': 0}])
        return FakeResult()
    @contextmanager
    def transaction(self):
        self.transaction_active = True
        try:
            yield
        finally:
            self.transaction_active = False
    def close(self):
        self.closed = True

class FakePsycopg:
    OperationalError = OperationalError
    InterfaceError = InterfaceError
    def __init__(self):
        self.connections = []
        self.reject_connect = False
    def connect(self, *_args, **_kwargs):
        if self.reject_connect:
            raise OperationalError('server unavailable')
        conn = FakeConnection()
        self.connections.append(conn)
        return conn

class PgReconnectTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakePsycopg()
        dummy = types.ModuleType('psycopg')
        dummy.connect = self.fake.connect
        dummy.OperationalError = OperationalError
        dummy.InterfaceError = InterfaceError
        rows = types.ModuleType('psycopg.rows')
        rows.dict_row = object()
        self.modules = patch.dict(sys.modules, {'psycopg':dummy, 'psycopg.rows':rows})
        self.modules.start()
        spec = importlib.util.spec_from_file_location('test_pg_store_331', Path(__file__).with_name('pg_store.py'))
        self.pg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.pg)
        self.url = patch.dict('os.environ', {'DATABASE_URL':'postgresql://fake@localhost/test', 'DB_RECONNECT_SECONDS':'0.1'})
        self.url.start()
    def tearDown(self):
        self.url.stop()
        self.modules.stop()
    def new_store(self):
        return self.pg.Store()
    def test_reconnect_from_closed_socket(self):
        s = self.new_store()
        old = self.fake.connections[-1]
        old.closed = True
        self.assertEqual(s.poll_marker(123),42)
        self.assertEqual(len(self.fake.connections),2)
        self.assertIsNot(self.fake.connections[-1],old)
    def test_reconnect_during_query(self):
        s=self.new_store()
        self.fake.connections[-1].fail_next=OperationalError('network reset', sqlstate='08006')
        self.assertEqual(s.poll_marker(2),42)
        self.assertEqual(len(self.fake.connections),2)
    def test_direct_db_execute(self):
        s=self.new_store()
        self.fake.connections[-1].closed=True
        row=s.db.execute("SELECT count(*) AS n FROM posts WHERE state='publishing'").fetchone()
        self.assertEqual(row['n'],0)
    def test_non_disconnect_db_error_not_retried(self):
        s=self.new_store()
        self.fake.connections[-1].fail_next=OperationalError('query canceled',sqlstate='57014')
        with self.assertRaises(OperationalError): s.poll_marker(2)
        self.assertEqual(len(self.fake.connections),1)
    def test_backoff_when_server_unavailable(self):
        s=self.new_store()
        self.fake.connections[-1].closed=True
        self.fake.reject_connect=True
        with self.assertRaises(self.pg.DatabaseUnavailableError): s.poll_marker(2)
        self.assertEqual(len(self.fake.connections),1)
        with self.assertRaises(self.pg.DatabaseUnavailableError): s.poll_marker(2)
        self.assertEqual(len(self.fake.connections),1)
        time.sleep(.12)
        self.fake.reject_connect=False
        self.assertEqual(s.poll_marker(2),42)
        self.assertEqual(len(self.fake.connections),2)
    def test_idempotent_write_replayed_once(self):
        s=self.new_store()
        self.fake.connections[-1].fail_next=OperationalError('connection lost',sqlstate='08006')
        s.mark_polled(4,7)
        self.assertEqual(len(self.fake.connections),2)
        self.assertIn('ON CONFLICT',self.fake.connections[-1].commands[-1][0])
    def test_reset_to_current_entire_transaction_restarts(self):
        s=self.new_store()
        self.fake.connections[-1].fail_in_transaction=2
        self.assertEqual(s.reset_to_current(4,42),42)
        self.assertEqual(len(self.fake.connections),2)
        self.assertEqual(sum('INSERT INTO checkpoints' in sql for sql,args in self.fake.connections[-1].commands),1)
        self.assertEqual(sum('INSERT INTO poll_markers' in sql for sql,args in self.fake.connections[-1].commands),1)
    def test_invalid_credentials_are_not_treated_as_transient_outage(self):
        def reject_auth(*_args, **_kwargs):
            raise OperationalError('invalid password', sqlstate='28P01')
        self.fake.connect = reject_auth
        self.pg.psycopg.connect = reject_auth
        with self.assertRaises(OperationalError):
            self.pg.Store()

    def test_hostless_startup_waits_before_telegram_connects(self):
        main = Path(__file__).with_name('main.py').read_text('utf-8')
        self.assertLess(main.index('store = Store()'), main.index('await reader.start()'))
        self.assertIn('PostgreSQL unavailable at startup; trying again', main)

    def test_close_disables_reconnect(self):
        s=self.new_store()
        s.close()
        with self.assertRaises(self.pg.DatabaseUnavailableError): s.poll_marker(1)
        self.assertEqual(len(self.fake.connections),1)
    def test_does_not_reconnect_when_live(self):
        s=self.new_store()
        for _ in range(10): s.poll_marker(1)
        self.assertEqual(len(self.fake.connections),1)
    def test_code_uses_pause_and_log_throttle(self):
        main=Path(__file__).with_name('main.py').read_text('utf-8')
        self.assertIn('except DatabaseUnavailableError as exc:',main)
        self.assertIn('HISSAZONE V33.1',Path(__file__).with_name('pg_store.py').read_text('utf-8'))
        self.assertIn('break  # One outage should not log once per source channel.',main)

if __name__ == '__main__': unittest.main()
