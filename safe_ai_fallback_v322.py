"""V32.2: zero-network, conservative review fallback after ANY AI failure.

Never reuse failed AI output. This module only formats the original news for
HUMAN approval; it never authorizes automatic publication.
"""
from __future__ import annotations

import re

from editorial_pipeline_v31 import (scrub_news_text, find_attributed_outlet,
                                   forced_credit, _local_emoji)
from short_news_budget_v32 import local_person_credit

_FOOTER = re.compile(r'^\s*(?:📝\s*[A-Za-z0-9_]{3,40}|👑\s*@[-A-Za-z0-9_]{3,50})\s*$')
_LETTER = re.compile(r'[آ-یA-Za-z]')
_SENTENCE_END = re.compile(r'(?<=[.!؟?])\s+(?=[^\s])')


def _clean_original(text: str) -> str:
    value = scrub_news_text(text)
    lines = value.splitlines()
    while lines and (not lines[-1].strip() or _FOOTER.fullmatch(lines[-1])):
        lines.pop()
    return '\n'.join(lines).strip()


def make_review_fallback(text: str, *, channel_name: str,
                         channel_username: str | None = None,
                         original_source_text: str | None = None):
    """Return (title, body, credit, kind, emoji), without any AI calls.

    Preserve ALL original news text. Do not accept rewritten quotations,
    hallucinated sources, or invented facts from a failed AI response.
    """
    cleaned = _clean_original(text)
    if not cleaned or not _LETTER.search(cleaned):
        raise ValueError('No usable original news text for manual review')
    original = original_source_text if original_source_text is not None else text
    forced = forced_credit(channel_name, channel_username, original)
    outlet = find_attributed_outlet(cleaned)
    person = local_person_credit(cleaned) if not forced and not outlet else ''
    # A reporter-associated outlet needs review, not a guessed media attribution.
    if forced:
        credit, kind = forced, 'channel'
    elif outlet and not outlet[1]:
        credit, kind = outlet[0], 'media'
    elif person:
        credit, kind = person, 'person'
    else:
        credit, kind = '', 'none'

    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    # Never cut a direct quote in the middle of a sentence or paragraph.
    # On long quotations the exact untouched quote stays together in body.
    contains_quote = any(q in cleaned for q in ('«', '»', '“', '”', '"'))
    if contains_quote and len(cleaned) > 120:
        title = ('اظهارات ' + credit) if kind == 'person' else 'نقل‌قول برای بررسی'
        body = cleaned
    elif len(lines) > 1 and 8 <= len(lines[0]) <= 120:
        title = lines[0]
        body = '\n'.join(lines[1:]).strip()
    else:
        # If the original starts with a short complete sentence, use that as
        # the title and preserve the remaining sentences in the body.
        pieces = _SENTENCE_END.split(cleaned, maxsplit=1)
        if len(pieces) == 2 and 8 <= len(pieces[0]) <= 120:
            title, body = pieces[0].strip(), pieces[1].strip()
        elif len(cleaned) <= 120:
            title, body = cleaned, ''
        else:
            # An excerpt headline is not a claim about facts. The full source
            # remains unmodified in body so no words/quotes/numbers are lost.
            prefix = cleaned[:108].rsplit(' ', 1)[0].strip() or cleaned[:108]
            title, body = prefix + '…', cleaned
    return title, body, credit, kind, _local_emoji(title)
