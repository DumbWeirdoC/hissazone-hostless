"""Remove a redundant source CREDIT line from the END of an AI-created news body.

Only strips lines that match the already-selected explicit credit. This module
never attempts to guess a news source, alters facts, or touches manual edits.
"""
from __future__ import annotations

import html
import re
import unicodedata

from news_outlet_registry import canonical_name

_MD_LINK = re.compile(r'\[([^\]\n]+)\]\(https?://[^\s)]+\)', re.I)
_PREFIX = re.compile(r'^(?:منبع(?:\s+خبر)?|source|credit)\s*[:：|\-–—]\s*', re.I)


def _clean_label(value: str) -> str:
    value = html.unescape(str(value or ''))
    value = _MD_LINK.sub(r'\1', value)
    value = re.sub(r'<[^>]*>', '', value)
    value = unicodedata.normalize('NFKC', value)
    value = value.replace('ي', 'ی').replace('ك', 'ک')
    value = value.replace('\u200c', ' ').replace('\u200d', ' ')
    value = re.sub(r'[\u200b\u200e\u200f\ufeff]', '', value)
    value = re.sub(r'[*_`]', '', value)
    value = value.lstrip(' \t>«\"“”\'')
    value = _PREFIX.sub('', value.strip())
    # Keep the comparison conservative: do not remove a statement that merely
    # mentions an outlet, e.g. 'کانال ۱۴ اسرائیل اعلام کرد ...'.
    return ' '.join(value.strip(' \t:：،,؛;.!؟|\'\"«»“”—–-').casefold().split())


def _source_matches(line: str, chosen_credit: str) -> bool:
    candidate = _clean_label(line)
    if not candidate or not chosen_credit:
        return False
    parts = [_clean_label(x) for x in chosen_credit.split('|') if _clean_label(x)]
    if not parts:
        return False
    if candidate in parts:
        return True
    # Persian alternative names refer to the SAME recognised outlet.
    outlet_candidates = {canonical_name(part) for part in parts}
    outlet_candidates.discard(None)
    return bool(outlet_candidates and canonical_name(candidate) in outlet_candidates)


def remove_redundant_source_tail(body: str, chosen_credit: str) -> str:
    """Drop *trailing standalone credit lines* repeated in the source block.

    Empty source => no removal (never guess). Only the last nonblank line(s)
    can be removed; ordinary reporting mentions in paragraphs remain.
    """
    text = str(body or '').strip()
    if not text or not chosen_credit:
        return text
    lines = text.splitlines()
    # Stop at first substantive line that is not a source-only caption.
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
        elif _source_matches(last, chosen_credit):
            lines.pop()
        else:
            break
    return '\n'.join(lines).strip()
