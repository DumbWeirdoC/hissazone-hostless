"""Conservative local check for single-sentence, already-covered news bodies.

No AI request is made. If anything looks like a new fact, keep the body.
Only called on AUTOMATIC AI drafts, never on human-edited captions.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter


_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
_UNCERTAIN = frozenset(('احتمال', 'احتمالا', 'شاید', 'ممکن', 'گمان', 'گمانه'))
_REJECT_NEW = frozenset((
    'فردا', 'امروز', 'دیروز', 'امشب', 'دیشب', 'ساعت', 'دقیقه', 'شنبه', 'یکشنبه',
    'دوشنبه', 'سه', 'شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه', 'ماه', 'سال',
    'همچنین', 'نیز', 'علاوه', 'اما', 'ولی', 'بااینحال', 'درحالی',
    'علت', 'دلیل', 'نخستین', 'اولین', 'دومین', 'رسمی',
    'تکذیب', 'رد', 'تایید', 'تأیید', 'تکذیبکرد', 'برخلاف',
))
_STOP = frozenset((
    'از', 'به', 'با', 'در', 'برای', 'را', 'که', 'و', 'یک', 'این', 'آن', 'بر',
    'علیه', 'هم', 'شد', 'شده', 'است', 'هست', 'هستند', 'می', 'کند', 'می‌کند',
    'کنند', 'کرد', 'خواهد', 'بود', 'گفته', 'گزارش', 'کرده', 'های', 'ها',
))


def _norm(s: str) -> str:
    s = unicodedata.normalize('NFKC', s or '').translate(_DIGITS)
    s = s.replace('ي', 'ی').replace('ك', 'ک').replace('\u200c', ' ')
    s = re.sub(r'[\u064b-\u065f\u0670]', '', s)
    return s.casefold()


def _tokens(s: str) -> list[str]:
    t = re.findall(r'[\w]+', _norm(s), flags=re.UNICODE)
    result = []
    for word in t:
        if word in ('احتمالا', 'احتمالی'):
            word = 'احتمال'
        result.append(word)
    return result


def _is_uncertain(words: list[str]) -> bool:
    return bool(set(words) & _UNCERTAIN)


def _remove_prefix_credit(body: str, credit: str) -> str:
    """Skip an outlet-only prefix only when it agrees with chosen attribution."""
    m = re.match(r'^\s*([^\n:：]{2,70})\s*[:：]\s*(.+)$', body, re.S)
    if not m or not credit:
        return body
    label, remaining = m.groups()
    # Use the existing outlet registry when available; otherwise the
    # conservative shared numeric/network-name comparison below.
    try:
        from source_body_dedupe import _source_matches
        if _source_matches(label, credit):
            return remaining.strip()
    except ImportError:
        pass
    # 'کانال ۱۴ اسرائیل' and 'شبکه ۱۴ اسرائیل | Channel 14' are
    # aliases: only remove an obviously corresponding source label.
    left = _tokens(label)
    right = _tokens(credit)
    left_numbers = {x for x in left if x.isdigit()}
    right_numbers = {x for x in right if x.isdigit()}
    if (left_numbers and left_numbers <= right_numbers and
            ('اسرائیل' in left and 'اسرائیل' in right) and
            ('کانال' in left or 'شبکه' in left)):
        return remaining.strip()
    return body


def is_duplicate_short_news(headline: str, body: str, credit: str = '') -> bool:
    """Body must be a short single claim sharing almost all headline facts.

    Prefer false negatives to dropping new information. V22 already catches
    exact duplicates; this helper covers concise headings vs one-sentence
    paraphrases, e.g. 'احتمال استفاده...' vs 'احتمالا ... استفاده می‌کند'.
    """
    headline, body = (headline or '').strip(), (body or '').strip()
    if not headline or not body or len(body) > 240 or '\n' in body:
        return False
    stripped = _remove_prefix_credit(body, credit)
    # A named speaker/source that is NOT represented by the approved credit
    # is itself an important attribution; never throw it away.
    if stripped == body and re.match(r'^\s*[^\n:：]{2,70}\s*[:：]', body):
        return False
    body = stripped
    if not body or len(body) > 210 or '\n' in body:
        return False
    if re.search(r'[\n؛;!?؟،,]|(?<!\d)\.(?=\s+\S)', body):
        return False
    if re.search(r'https?://|@\w+|[«»“”"]', body):
        return False
    if any(phrase in _norm(body) for phrase in ('به گفته', 'به نقل از', 'در مصاحبه', 'مدعی شد', 'ادعا کرد')):
        return False
    h, b = _tokens(headline), _tokens(body)
    if len(h) < 4 or len(b) < 4 or len(b) > 34:
        return False
    if _is_uncertain(h) != _is_uncertain(b):
        return False
    # Never drop a sentence with explicit different numbers or a new dated fact.
    if not {w for w in b if w.isdigit()} <= {w for w in h if w.isdigit()}:
        return False
    if (set(b) & _REJECT_NEW) - set(h):
        return False
    # A second coordinated clause usually adds a second event. Keep it.
    # A short adjective pair (e.g. 'سریع و کوبنده') is not a second event.
    for i, word in enumerate(b):
        if word == 'و' and 'و' not in h:
            trailing = [x for x in b[i + 1:] if x not in _STOP]
            if len(trailing) >= 3:
                return False
    if any(w in b and w not in h for w in ('نیست', 'نبود', 'نمی', 'هرگز', 'بدون')):
        return False
    # Every meaningful headline word must be represented in the body.
    important = [x for x in h if x not in _STOP]
    if len(important) < 3:
        return False
    matches = Counter(b)
    found = 0
    for token in important:
        if matches[token]:
            found += 1
            matches[token] -= 1
    return found / len(important) >= .80


def remove_semantic_short_repeat(headline: str, body: str, credit: str = '') -> str:
    raw = (body or '').strip()
    if is_duplicate_short_news(headline, raw, credit):
        return ''
    # An already-credited outlet prefix should not appear twice.
    if raw and '\n' not in raw and len(raw) <= 280:
        return _remove_prefix_credit(raw, credit)
    return raw
