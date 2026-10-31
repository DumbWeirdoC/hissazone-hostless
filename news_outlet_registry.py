"""Curated outlet-name matching for ORIGINAL Telegram news text.

The JSON list is editable. This is a high-confidence complement to semantic AI,
not a replacement for checking the relationship of an outlet to the news.
Names appearing in links/advertisements are not source evidence.
"""
import html
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

_DATA = Path(__file__).with_name('news_outlets.json')
_ATTR_BEFORE = re.compile(
    r'(?:به\s+گزارش|طبق\s+گزارش|بنابر\s+گزارش|بر\s+اساس\s+گزارش|'
    r'براساس\s+گزارش|به\s+نقل\s+از|طبق\s+اعلام|گزارش\s+(?:روزنامه|خبرگزاری|رسانه|شبکه)|'
    r'خبرگزاری|روزنامه|هفته\s*نامه|شبکه\s+(?:خبری|تلویزیونی)?|رسانه|نشریه|'
    r'reported\s+by|according\s+to|source\s*[:：])\s*[:：،-]?\s*$', re.I)
_ATTR_AFTER = re.compile(
    r'^\s*(?:گزارش\s+(?:داد|می\s*دهد|می‌دهد|کرد)|'
    r'اعلام\s+(?:کرد|می\s*کند|می‌کند)|خبر\s+(?:داد|می\s*دهد|می‌دهد)|'
    r'نوشت|نوشته|مدعی\s+(?:شد|است)|به\s+نقل\s+از|'
    r'reported|reports|says|said|wrote)\b', re.I)
_REPORTER_HINT = re.compile(r'(?:خبرنگار|گزارشگر|مجری|نویسنده|سردبیر|خبرنگاران|خبرنگاری)\s*$', re.I)
_SKIP_SIGNATURE = re.compile(r'(?:\bt\.me/|https?://|@\w+|join\s*us|عضویت\s+در|ما\s+را\s+دنبال)', re.I)
_MARKDOWN_LINK = re.compile(r'\[([^\]]+)\]\(https?://[^\s)]+\)')


def normalize(text):
    text = unicodedata.normalize('NFKC', str(text or ''))
    text = text.translate(str.maketrans({'ي': 'ی', 'ك': 'ک', 'ة': 'ه', 'ـ': ''}))
    text = re.sub(r'[\u064b-\u065f\u0670\u200b-\u200f\u202a-\u202e]', '', text)
    text = text.replace('’', "'").replace('‘', "'").replace('‐', '-').replace('–', '-').replace('—', '-')
    text = re.sub(r'\s+', ' ', text)
    return text.strip().casefold()


def _text_lines(text):
    for raw in str(text or '').splitlines():
        raw = html.unescape(raw)
        line = _MARKDOWN_LINK.sub(lambda m: m.group(1), raw)
        line = line.replace('**', '').replace('__', '').replace('`', '')
        line = normalize(line)
        if not line or _SKIP_SIGNATURE.search(line):
            continue
        yield line


@lru_cache(maxsize=1)
def _aliases():
    entries = json.loads(_DATA.read_text(encoding='utf-8'))
    aliases = []
    direct = {}
    for row in entries:
        name = row['name']
        for alias in [name, *row.get('aliases', [])]:
            key = normalize(alias)
            if len(key) < 2:
                continue
            # Multiple common sources may share an acronym or translated name.
            # Prefer the first canonical assignment; require context at matching time.
            direct.setdefault(key, name)
            aliases.append((key, name))
    aliases.sort(key=lambda x: (-len(x[0]), x[0]))
    return aliases, direct


def canonical_name(value):
    """Translate *exact* alternate outlet names to a canonical name."""
    _, lookup = _aliases()
    return lookup.get(normalize(value))


def quote_names_outlet(quote, claimed_media):
    """Validate a differently written/translated LLM media name against quote."""
    claimed = canonical_name(claimed_media)
    if not claimed:
        return False
    key = normalize(quote)
    for alias, name in _aliases()[0]:
        if name == claimed and _find_whole_alias(key, alias):
            return True
    return False


def _find_whole_alias(line, alias):
    return re.search(r'(?<![\w])' + re.escape(alias) + r'(?![\w])', line)


def _score(line, start, end, alias):
    prefix = line[:start]
    suffix = line[end:]
    # Exclude prefixes such as 'CNN en Español' being misread as just 'CNN'.
    # The sorted list and score tiebreaker retain the longest known source.
    headline_prefix = re.sub(r'^[^\w#]+', '', prefix).strip()
    headline_prefix = re.sub(r'^(?:#(?:خبر|فوری)\s*[|:：-]?\s*)+', '', headline_prefix)
    headline_prefix = headline_prefix.strip(' |:：-')
    colon_after = bool(re.match(r'^\s*[:：]', suffix))
    if not headline_prefix and colon_after:
        return 110, False
    before = prefix[-95:]
    after = suffix[:75]
    reporter = bool(_REPORTER_HINT.search(before))
    # A reporter's affiliation is evidence, but let the AI add the reporter name.
    if reporter:
        return 105, True
    # 'درباره رسانه مهر' identifies a subject, not the outlet reporting.
    if re.search(r'(?:درباره|در\s+مورد)\s+(?:این\s+)?(?:رسانه|خبرگزاری|روزنامه)\s*$', before):
        return 0, False
    if _ATTR_BEFORE.search(before):
        # Bare 'رسانه CNN' can describe the subject of a story, not the
        # publishing source. Require a reporting verb or an explicit
        # 'according to / by report of' relationship for generic prefixes.
        if re.search(r'(?:رسانه|شبکه|خبرگزاری|روزنامه|نشریه)\s*$', before):
            if not _ATTR_AFTER.search(after) and not re.search(
                r'(?:به\s+گزارش|به\s+نقل\s+از|طبق\s+گزارش|'
                r'بر\s+اساس\s+گزارش|براساس\s+گزارش)\s+'
                r'(?:(?:رسانه|شبکه|خبرگزاری|روزنامه|نشریه)\s*)?$', before
            ):
                return 0, False
        return 100, reporter
    if _ATTR_AFTER.search(after):
        return 100, reporter
    # A short source name leading the headline, e.g. 'معاریو | ...'.
    if not headline_prefix and re.match(r'^\s*[|｜-]\s*\S', suffix):
        return 80, False
    # Not enough evidence: an outlet appearing in an article may be a subject.
    return 0, reporter


def find_attributed_outlet(original_text):
    """Return (canonical_name, reporter_context) for explicit outlet attribution.

    A bare mention of the outlet inside the body is intentionally insufficient.
    This avoids crediting an outlet the story is merely talking *about*.
    """
    result = None
    for idx, line in enumerate(_text_lines(original_text)):
        if idx >= 35:
            break
        for alias, canonical in _aliases()[0]:
            # Avoid widespread false positives from bare short names (RT, AP,
            # Fars, TIME, etc.) by requiring an attribution relationship.
            match = _find_whole_alias(line, alias)
            if not match:
                continue
            score, reporter = _score(line, match.start(), match.end(), alias)
            if score <= 0:
                continue
            value = (score - idx * 0.25, len(alias), canonical, reporter)
            if result is None or value[:2] > result[:2]:
                result = value
    if result:
        return (result[2], result[3])
    return None


_FA_DATA = Path(__file__).with_name('news_outlet_fa.json')


@lru_cache(maxsize=1)
def _preferred_fa_names():
    """Require complete Persian display mapping; NEVER silently publish English-only.

    Validate on startup as well as from bilingual_credit() for direct callers.
    """
    if not _FA_DATA.is_file():
        raise FileNotFoundError(
            'Missing news_outlet_fa.json next to news_outlet_registry.py. '
            'Install the V11 Persian names database before starting the bot.'
        )
    if not _DATA.is_file():
        raise FileNotFoundError('Missing news_outlets.json next to news_outlet_registry.py')
    data = json.loads(_FA_DATA.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('news_outlet_fa.json must be a JSON object')
    entries = json.loads(_DATA.read_text(encoding='utf-8'))
    canonical_names = {row['name'] for row in entries}
    labels = {name: value.strip() for name, value in data.items()
              if isinstance(value, str)}
    missing = sorted(name for name in canonical_names if not labels.get(name))
    if missing:
        raise ValueError('Missing Persian display names in news_outlet_fa.json: '
                         + ', '.join(missing[:10])
                         + ('...' if len(missing) > 10 else ''))
    invalid = sorted(name for name in canonical_names
                     if not any('\u0600' <= ch <= '\u06ff' for ch in labels[name]))
    if invalid:
        raise ValueError('Non-Persian display labels in news_outlet_fa.json: '
                         + ', '.join(invalid[:10]))
    return labels


def validate_bilingual_registry() -> int:
    """Raise at application startup if *any* known outlet lacks a Persian label."""
    return len(_preferred_fa_names())


def _display_canonical_name(value: str) -> str | None:
    """Find exact credited outlets, ignoring common quote/trailing punctuation."""
    key = html.unescape(str(value or '')).strip()
    candidate = canonical_name(key)
    if candidate:
        return candidate
    # Safe only at display stage, not when extracting attribution from news.
    # Do not trim the leading '+' (e.g. '+972 Magazine').
    key = key.strip(" \t\r\n\u200b\u200e\u200f\ufeff«»\"“”'.,،:：؛")
    return canonical_name(key)


def bilingual_credit(source_credit: str) -> str:
    """Display known outlets as Persian | English, preserving journalist and overrides.

    Only an outlet found in news_outlets.json is affected. Sources that are
    people, absent, or the specially forced Shin credit remain untouched.
    Formatting an already bilingual credit is idempotent.
    """
    original = str(source_credit or '').strip()
    # Even if input is unknown, an incomplete registry must not fail silently.
    _preferred_fa_names()
    if not original:
        return ''
    segments = [piece.strip() for piece in original.split('|')]
    media = segments[-1]
    canonical = _display_canonical_name(media)
    if not canonical:
        return original
    label = _preferred_fa_names().get(canonical)
    if not label:
        return original
    if len(segments) > 1 and normalize(segments[-2]) == normalize(label):
        return ' | '.join([*segments[:-1], canonical])
    return ' | '.join([*segments[:-1], label, canonical])
