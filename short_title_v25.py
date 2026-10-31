"""V25: keep an already-short, single-claim Telegram news post as the headline.

No AI calls. The source attribution decision is already made by existing code.
Only source-matched credit lines and *leading decorative labels* are removed;
never remove a real second fact to force a headline-only post.
"""
from __future__ import annotations

import html
import re
import unicodedata

from news_cleanup import scrub_news_text

MAX_SHORT_CHARS = 230
MAX_SHORT_WORDS = 39

# A decorative bullet is not part of the report. Preserve actual content words
# and digits exactly as written by the source; the formatter adds #خبر itself.
_DECORATION = re.compile(r'^(?:(?:🔺|🔴|🟠|🟡|🟢|🔹|▪️|▫️|◾|◽|📣|📢|🚨|✅|📌)\s*)+')
_MD_EMOJI = re.compile(r'^\[([^\]\n]+)\]\(https?://[^\s)]+\)\s*')
_HEADER = re.compile(r'^\s*(?:\*\*)?\s*#(?:خبر|فوری)\s*(?:[|｜:：—–-]\s*)?', re.I)
_SOURCE_PREFIX = re.compile(r'^([^\n:：]{2,75})\s*[:：]\s*(.+)$', re.S)
_TAIL_MARK = re.compile(r'[.!؟?]\s*\S', re.UNICODE)
_LINK = re.compile(r'https?://|t\.me/|@\w+', re.I)
_LOC_DETAILS = re.compile(r'^(?:استان|شهر|شهرستان|منطقه|محل|موقعیت|ساعت|تاریخ|زمان|جزئیات|منبع)\b')


def _plain_label(raw: str) -> str:
    value = html.unescape(raw or '').replace('ي', 'ی').replace('ك', 'ک')
    value = unicodedata.normalize('NFKC', value).replace('\u200c', ' ')
    value = re.sub(r'^\s*(?:منبع(?:\s+خبر)?|source)\s*[:：]\s*', '', value, flags=re.I)
    value = value.strip().strip(' |:：.،؛-—–*')
    return re.sub(r'\s+', ' ', value.casefold())


def _same_credit(line: str, credit: str) -> bool:
    if not credit or not line:
        return False
    try:
        from source_body_dedupe import _source_matches
        if _source_matches(line, credit):
            return True
    except ImportError:
        pass
    label = _plain_label(line)
    parts = [_plain_label(p) for p in credit.split('|')]
    if label and label in parts:
        return True
    # Network 14 aliases: 'کانال ۱۴ اسرائیل' vs 'شبکه ۱۴ اسرائیل'.
    def digits(value: str) -> set[str]:
        value = value.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))
        return set(re.findall(r'\d+', value))
    combined = _plain_label(credit)
    return bool(digits(label) and digits(label) <= digits(combined)
                and 'اسرائیل' in label and 'اسرائیل' in combined
                and re.search(r'^(?:کانال|شبکه)\s+', label))


def _strip_decorative_prefix(line: str) -> str:
    line = html.unescape(line or '').replace('\u00a0', ' ').strip()
    # Markdown bold may wrap the entire first line.
    if line.startswith('**') and line.endswith('**') and len(line) > 4:
        line = line[2:-2].strip()
    line = _HEADER.sub('', line, count=1)
    for _ in range(4):
        old = line
        match = _MD_EMOJI.match(line)
        if match and _DECORATION.fullmatch(match.group(1).strip()):
            line = line[match.end():].lstrip()
        line = _DECORATION.sub('', line).lstrip()
        if line == old:
            break
    return line.strip()


def short_original_headline(cleaned_input: str, credit: str = '') -> str | None:
    """Preserve the substantive wording iff input is exactly ONE short claim.

    Return None for longer/multifactual inputs so the normal AI rewrite and
    proofreading pipeline remains responsible for them. Never truncate.
    """
    if not isinstance(cleaned_input, str) or not cleaned_input.strip():
        return None
    # Already present in the V19 pipeline; use again for safe idempotence.
    cleaned = scrub_news_text(cleaned_input)
    lines = [x.strip() for x in cleaned.splitlines() if x.strip()]
    if not lines or len(lines) > 4:
        return None

    # Remove *only* source-only credit lines matching the independently
    # detected credit. Never guess the original poster from @handles.
    while len(lines) > 1 and _same_credit(lines[-1], credit):
        lines.pop()
    while len(lines) > 1 and _same_credit(lines[0], credit):
        lines.pop(0)
    if not 1 <= len(lines) <= 3:
        return None

    lines[0] = _strip_decorative_prefix(lines[0])
    if not lines[0]:
        return None
    # Remove a leading outlet label ONLY when that outlet is the chosen credit.
    m = _SOURCE_PREFIX.fullmatch(lines[0])
    if m and _same_credit(m.group(1), credit):
        lines[0] = m.group(2).strip()
    # A second independent paragraph, location label or sentence is content,
    # not a duplicate; send it to the normal editor instead of discarding it.
    if len(lines) > 1:
        if re.search(r'[.!؟?]\s*$', lines[0]) or any(_LOC_DETAILS.match(x) for x in lines[1:]):
            return None
    headline = ' '.join(lines).strip()
    if not headline or len(headline) > MAX_SHORT_CHARS or len(headline.split()) > MAX_SHORT_WORDS:
        return None
    if _TAIL_MARK.search(headline) or '\n' in headline or ';' in headline or '؛' in headline:
        return None
    if _LINK.search(headline) or re.search(r'[«»“”"]', headline):
        # Quoted statements and references are safer under the full AI path.
        return None
    if len(re.findall(r'[آ-ی]', headline)) < 10:
        return None
    if re.match(r'^(?:کانال|شبکه)\s+\S+\s+(?:اسرائیل|ایران)\s*$', headline):
        return None
    return headline
