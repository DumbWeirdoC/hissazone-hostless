'''Run locally, AFTER stopping your Windows bot. Do not upload output or share it.'''
from pathlib import Path
import sys
from telethon.sessions import SQLiteSession, StringSession


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: py export_hostless_sessions.py "PATH_TO_OLD_BOT_FOLDER"')
    directory = Path(sys.argv[1]).expanduser().resolve()
    pairs = []
    for name in ('reader', 'publisher'):
        file = directory / f'{name}.session'
        if not file.is_file():
            raise SystemExit(f'Missing file: {file}. Stop your old bot first.')
        session = SQLiteSession(str(directory / name))
        try:
            if not session.auth_key:
                raise SystemExit(f'{name}.session has no authorization key')
            pairs.append((name.upper() + '_SESSION', StringSession.save(session)))
        finally:
            session.close()
    path = directory / 'hostless_sessions.env'
    if path.exists():
        raise SystemExit('Refusing to overwrite existing hostless_sessions.env')
    with path.open('x', encoding='utf-8') as output:
        for key, value in pairs:
            output.write(f'{key}={value}\n')
    print(f'Created {path.name} in your ORIGINAL bot folder. Keep private; never upload to GitHub or chat.')

if __name__ == '__main__':
    main()
