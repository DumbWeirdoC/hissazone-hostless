'''Copy a stopped local SQLite bot DB to Hostless PostgreSQL, before launching the Worker.

Usage in PowerShell (DATABASE_URL set locally):
 py migrate_sqlite_to_hostless.py "PATH_TO_OLD_posts.sqlite3"
'''
import os
import sqlite3
import sys
from pathlib import Path
import psycopg
from psycopg.sql import SQL, Identifier, Placeholder
from pg_store import Store


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: py migrate_sqlite_to_hostless.py "PATH_TO_OLD_posts.sqlite3"')
    path = Path(sys.argv[1]).expanduser().resolve()
    if not path.is_file():
        raise SystemExit(f'File does not exist: {path}')
    if not os.environ.get('DATABASE_URL'):
        raise SystemExit('Set DATABASE_URL in your local terminal from Hostless first')
    src = sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True)
    src.row_factory = sqlite3.Row
    target = Store()
    try:
        # Make imported IDs stable and avoid clobbering anything already present.
        for table in ('checkpoints', 'poll_markers', 'posts'):
            rows = src.execute(f'SELECT * FROM {table}').fetchall()
            if not rows:
                print(f'{table}: empty')
                continue
            old_fields = list(rows[0].keys())
            new_fields = {r['column_name'] for r in target.db.execute(
                'SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s',
                (table,)).fetchall()}
            fields = [k for k in old_fields if k in new_fields]
            stmt = SQL('INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING').format(
                Identifier(table), SQL(',').join(map(Identifier, fields)),
                SQL(',').join(Placeholder() for _ in fields))
            with target.db.transaction():
                with target.db.cursor() as cur:
                    for row in rows:
                        cur.execute(stmt, tuple(row[k] for k in fields))
            print(f'{table}: copied {len(rows)} rows (duplicates, if any, skipped)')
        target.db.execute('''SELECT setval(pg_get_serial_sequence('posts','id'),
                     GREATEST(COALESCE((SELECT MAX(id) FROM posts), 1),1),
                     (SELECT COUNT(*)>0 FROM posts))''')
        print('Migration finished. Do NOT run the local bot while the Hostless worker is active.')
    finally:
        target.close()
        src.close()

if __name__ == '__main__':
    main()
