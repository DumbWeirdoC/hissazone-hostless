"""Remove redundant short bodies only, without losing extra news facts."""
from __future__ import annotations
from collections import Counter
from difflib import SequenceMatcher
import re
import unicodedata

SHORT_BODY_MAX = 260
# A short caption can be the headline with only a different present-tense
# copula ("است" vs "هستند"). Those endings do not add a new fact.
_PRESENT_COPULAS = {"است", "هست", "هستند", "میباشد", "میباشند"}
GRAMMAR_WORDS = frozenset({
    'به', 'از', 'در', 'با', 'را', 'و', 'که', 'این', 'آن', 'یک', 'است',
    'بود', 'شد', 'شده', 'می', 'شود', 'شدند', 'اند', 'هم', 'نیز',
    'برای', 'بر', 'روی', 'طبق', 'گزارش', 'کرد', 'داده',
})


def normalized(value: str) -> str:
    value = unicodedata.normalize('NFKC', value or '')
    value = value.replace('ي', 'ی').replace('ك', 'ک')
    value = value.replace('\u200c', ' ').replace('\u200d', ' ')
    value = re.sub(r'[\u064b-\u065f\u0670]', '', value)
    value = value.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))
    value = re.sub(r'^\s*#(?:خبر|فوری)\s*(?:[|｜:：—–-]\s*)?', '', value)
    tokens = re.findall(r'[\w]+', value.casefold(), re.UNICODE)
    # Only standardize the *last* auxiliary. Never normalize content words,
    # changed numbers, negatives ("نیست"), or past vs present tense.
    if tokens and tokens[-1] in _PRESENT_COPULAS:
        tokens[-1] = 'است'
    elif len(tokens) >= 2 and tokens[-2] == 'می' and tokens[-1] in {'باشد', 'باشند'}:
        tokens[-2:] = ['است']
    return ' '.join(tokens).strip()


def is_redundant_short_body(headline: str, body: str) -> bool:
    """Drop an obviously repeated one-line body; keep any ambiguous extra facts."""
    body = (body or '').strip()
    headline = (headline or '').strip()
    if not headline or not body or len(body) > SHORT_BODY_MAX:
        return False
    if len([line for line in body.splitlines() if line.strip()]) != 1:
        return False
    h = normalized(headline)
    b = normalized(body)
    if not h or not b:
        return False
    if h == b:
        return True
    ht, bt = h.split(), b.split()
    if Counter(w for w in bt if w not in GRAMMAR_WORDS) != Counter(w for w in ht if w not in GRAMMAR_WORDS):
        return False
    return SequenceMatcher(None, h, b).ratio() >= 0.78


def remove_redundant_short_body(headline: str, body: str) -> str:
    return '' if is_redundant_short_body(headline, body) else (body or '').strip()
