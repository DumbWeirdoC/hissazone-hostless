"""Zero-API shortcuts for narrowly attributable short Persian news.

Preserves V25's copy-as-headline behavior. A multi-sentence quotation
from a clearly labelled speaker is a *single attributed quotation*, not
necessarily a long multi-story report. This module never fabricates names
and never attributes the reposting Telegram channel as a source.
"""
from __future__ import annotations

import re
from news_cleanup import scrub_news_text

_DISALLOWED_LABELS = frozenset({
    'فرانسه', 'آمریکا', 'ایران', 'اسرائیل', 'روسیه', 'چین', 'مصر', 'ترکیه', 'اوکراین',
    'لبنان', 'سوریه', 'عراق', 'کشور', 'خبر', 'فوری', 'منبع', 'جهان', 'اروپا',
    'اقتصاد', 'سیاست', 'فوتبال', 'ارتش', 'دولت', 'ریاست', 'وزیر', 'رئیس',
    'رییس', 'شهر', 'استان', 'شهرستان', 'انفجار', 'گزارش', 'تحلیل',
})
_SINGLE_SPEAKERS = frozenset({
    'ترامپ', 'لیبرمن', 'نتانیاهو', 'پوتین', 'اردوغان', 'ماکرون', 'زلنسکی',
})
_BAD_START = frozenset({
    'وزیر', 'رئیس', 'رییس', 'مقام', 'خبرنگار', 'گزارشگر', 'فرمانده',
    'دولت', 'کانال', 'شبکه', 'رسانه', 'سخنگو', 'خبرگزاری', 'معترضان',
    'شهر', 'استان', 'فرانسه', 'ارتش',
})
_HEADER_RE = re.compile(r'^\s*([^\n:：]{2,85}?)\s*[:：]\s*(.*)$', re.S)
_PERSIAN_NAME = re.compile(r'^[\u0622-\u06cc\u200c\s]+$')
_URL_HANDLE = re.compile(r'https?://|@\w+|\bt\.me/', re.I)


def local_person_credit(text: str) -> str:
    """Return explicitly labelled PERSON only for conservative name patterns.

    Single-word speaker names are allowed only for well-known labelled names
    or when the following text is entirely a direct quotation. Other labels
    such as a country, headline category or a role are not a person.
    """
    lines = [line.strip() for line in str(text or '').splitlines() if line.strip()]
    if not lines:
        return ''
    match = _HEADER_RE.match(lines[0])
    if not match:
        return ''
    label, following = match.group(1).strip(), match.group(2).strip()
    label = re.split(r'\s+درباره\s+', label, maxsplit=1)[0].strip()
    label = re.sub(r'^[^\w\u0622-\u06cc]+', '', label).strip()
    if not _PERSIAN_NAME.fullmatch(label) or _URL_HANDLE.search(label):
        return ''
    words = label.split()
    if not words or len(words) > 3 or words[0] in _BAD_START:
        return ''
    if label in _DISALLOWED_LABELS or any(w in _DISALLOWED_LABELS for w in words):
        return ''
    if len(words) == 1:
        has_quote = bool(re.match(r'^[«"“]', following)) and following.rstrip().endswith(('»', '"', '”'))
        if not has_quote and label not in _SINGLE_SPEAKERS:
            return ''
    return label


def generic_context_header(text: str) -> bool:
    """Country/topic labelled stories are NOT speaker-attribution prompts."""
    first = next((s.strip() for s in str(text or '').splitlines() if s.strip()), '')
    m = _HEADER_RE.match(first)
    if not m:
        return False
    label = m.group(1).strip()
    return label in _DISALLOWED_LABELS


def original_short_quote(text: str, credit: str = '') -> str | None:
    """Preserve a short, fully quoted statement as a headline, with no API.

    Only the narrow form 'speaker: «...».', with no appended unrelated
    paragraph, qualifies. Factual body details are never discarded.
    """
    cleaned = scrub_news_text(text)
    lines = [s.strip() for s in cleaned.splitlines() if s.strip()]
    if len(lines) != 1:
        return None
    line = lines[0]
    if len(line) > 300 or len(line.split()) > 55 or _URL_HANDLE.search(line):
        return None
    m = _HEADER_RE.match(line)
    if not m:
        return None
    speaker = local_person_credit(line)
    if not speaker:
        return None
    statement = m.group(2).strip()
    if not statement:
        return None
    if (statement.startswith('«') and statement.endswith('»')) or (
        statement.startswith('"') and statement.endswith('"')
    ) or (statement.startswith('“') and statement.endswith('”')):
        return line
    return None


def original_short_context_news(text: str) -> str | None:
    """Keep a concise two-sentence single-line location/topic bulletin intact.

    This is deliberately narrow: e.g. 'فرانسه: معترضان ... . این عروسک ... .'
    Both sentences remain in the headline. Other two-claim news remains in
    the full editor; we never discard reported details merely to save tokens.
    """
    cleaned = scrub_news_text(text)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if len(lines) != 1:
        return None
    line = lines[0]
    if not generic_context_header(line) or _URL_HANDLE.search(line):
        return None
    if '«' in line or '»' in line or '"' in line:
        return None
    if len(line) > 220 or len(line.split()) > 39:
        return None
    # Only TWO sentences max, both preserve the exact original wording.
    sentences = [x for x in re.split(r'[.!؟?]+\s+', line) if x.strip()]
    if not 1 <= len(sentences) <= 2:
        return None
    return line
