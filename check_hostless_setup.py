'''Static config check, never exposes environment secrets.'''
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent
for f in ['main.py', 'pg_store.py', 'requirements.txt','rules.json']:
    assert (ROOT/f).is_file(), f'Missing file: {f}'
needed = ['API_ID','API_HASH','BOT_TOKEN','GROQ_API_KEY','GEMINI_API_KEY','DATABASE_URL',
          'SOURCE_CHANNELS','REVIEW_CHAT_ID','TARGET_CHANNEL','APPROVER_IDS','READER_SESSION']
missing=[n for n in needed if not os.getenv(n)]
if missing:
    print('Missing environment variables: '+', '.join(missing))
    raise SystemExit(2)
print('Hostless configuration contains the required keys. Values were not displayed.')
