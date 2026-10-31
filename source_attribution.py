"""Grounded attribution for Persian/English news posts.

The original implementation required the AI to supply *both* a name and a
verbatim evidence fragment. Many Qwen replies leave those optional fields
empty, and the bot then credited the Telegram channel even when a news agency
is explicitly named in the text.

This version first detects explicit report/quote attributions in the news text,
then validates optional AI suggestions against that same original text. It
never assumes a famous outlet is the source merely because it was mentioned.
The actual forwarding channel is still saved by the application separately.
"""
from __future__ import annotations

import re
import unicodedata

# Alias -> display name. Used only when the alias occurs with explicit
# attribution, NOT when the outlet is just the topic of the article.
_MEDIA_ALIASES = {
    'Axios': ('axios', 'آکسیوس', 'اکسیوس', 'اکسیوس'),
    'وال استریت ژورنال': ('وال استریت ژورنال', 'وال‌استریت ژورنال',
                          'wall street journal', 'wsj'),
    'رویترز': ('رویترز', 'reuters'),
    'آسوشیتدپرس': ('آسوشیتد پرس', 'آسوشیتدپرس', 'associated press', 'ap news'),
    'بلومبرگ': ('بلومبرگ', 'bloomberg'),
    'بی‌بی‌سی': ('بی بی سی', 'بی‌بی‌سی', 'bbc'),
    'سی‌ان‌ان': ('سی ان ان', 'سی‌ان‌ان', 'cnn'),
    'فاکس نیوز': ('فاکس نیوز', 'fox news'),
    'ان‌بی‌سی': ('ان بی سی', 'ان‌بی‌سی', 'nbc', 'nbc news'),
    'ای‌بی‌سی': ('ای بی سی', 'ای‌بی‌سی', 'abc news'),
    'سی‌بی‌اس': ('سی بی اس', 'سی‌بی‌اس', 'cbs news'),
    'ایندیپندنت فارسی': ('ایندیپندنت فارسی', 'independent persian'),
    'نیویورک تایمز': ('نیویورک تایمز', 'نیویورک‌تایمز', 'new york times'),
    'واشنگتن پست': ('واشنگتن پست', 'واشینگتن پست', 'washington post'),
    'فایننشال تایمز': ('فایننشال تایمز', 'financial times'),
    'گاردین': ('گاردین', 'the guardian', 'guardian'),
    'الجزیره': ('الجزیره', 'al jazeera'),
    'العربیه': ('العربیه', 'al arabiya'),
    'پولیتیکو': ('پولیتیکو', 'politico'),
    'هاآرتص': ('هاآرتص', 'هاآرتس', 'haaretz'),
    'تایمز اسرائیل': ('تایمز اسرائیل', 'times of israel'),
    'اسکای نیوز': ('اسکای نیوز', 'sky news'),
    'ایرنا': ('ایرنا', 'irna'),
    'ایسنا': ('ایسنا', 'isna'),
    'تسنیم': ('تسنیم', 'tasnim'),
    'فارس': ('فارس', 'fars news'),
    'مهر': ('خبرگزاری مهر', 'مهر', 'mehr news'),
    'فرانس پرس': ('فرانس پرس', 'فرانس‌پرس', 'afp', 'agence france presse'),
}

_MEDIA_TYPES = (
    r'خبرگزاری|روزنامه|نشریه|رسانه|شبکه(?:\s+خبری|\s+تلویزیونی)?|'
    r'وبسایت|وب\s*سایت|سایت\s+خبری|پایگاه\s+خبری|'
    r'آژانس\s+خبری|خبرنگاری|خبرنگار(?:ان)?\s+خبرگزاری|'
    r'news\s+agency|newspaper|broadcaster|outlet'
)
_ATTR_PREFIX = (
    r'به\s+گزارش|طبق\s+گزارش|بر\s+اساس\s+گزارش|براساس\s+گزارش|'
    r'بنابر\s+گزارش|بنا\s+بر\s+گزارش|به\s+نقل\s+از|'
    r'به\s+استناد\s+گزارش|according\s+to|as\s+reported\s+by'
)
_REPORT_VERB = (
    r'گزارش\s+(?:داد|داده(?:\s+است)?|کرد|کرده(?:\s+است)?|می\s*دهد|می\s*کند)|'
    r'اعلام\s+(?:کرد|کرده(?:\s+است)?|می\s*کند)|'
    r'نوشت|نوشته(?:\s+است)?|می\s*نویسد|'
    r'منتشر\s+(?:کرد|کرده(?:\s+است)?)|'
    r'خبر\s+داد|مدعی\s+(?:شد|است)|می\s*گوید|گفت|'
    r'reports?|reported|wrote|writes|states?|said'
)
_SPEECH_VERB = (
    r'گفت|گفته(?:\s+است)?|می\s*گوید|گفته\s+بود|'
    r'اعلام\s+(?:کرد|کرده(?:\s+است)?)|'
    r'اظهار\s+(?:کرد|کرده(?:\s+است)?)|'
    r'تاکید\s+کرد|تأکید\s+کرد|'
    r'افزود|توضیح\s+داد|عنوان\s+کرد|بیان\s+کرد|'
    r'خبر\s+داد|ادعا\s+کرد|هشدار\s+داد|'
    r'said|stated|told|announced'
)

# Formatting normalisation for finding substrings, not for changing the post.
def _normalize(value: str) -> str:
    text = unicodedata.normalize('NFKC', str(value or ''))
    text = text.translate(str.maketrans({'ي':'ی', 'ك':'ک', 'ة':'ه', 'ـ':'', 'أ':'ا', 'إ':'ا'}))
    text = re.sub(r'[\u064b-\u065f\u0670\u200c\u200e\u200f\u202a-\u202e]', ' ', text)
    text = re.sub(r'[_\-–—]+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip().casefold()


def _name_boundary_regex(name: str) -> str:
    # Name must not be a substring of a longer word or a channel username.
    n = re.escape(_normalize(name)).replace(r'\ ', r'\s+')
    return r'(?<![\w@])' + n + r'(?![\w])'


def _known_media(name: str) -> str | None:
    normalized = _normalize(name)
    for display, variants in _MEDIA_ALIASES.items():
        if normalized == _normalize(display) or any(normalized == _normalize(v) for v in variants):
            return display
    return None


def _strip_type(s: str) -> str:
    s = re.sub(r'^(?:' + _MEDIA_TYPES + r')\s+', '', s.strip(), flags=re.I)
    s = re.sub(r'^(?:آمریکایی|انگلیسی|بریتانیایی|اسرائیلی|فرانسوی|دولتی|بین\s*المللی|معروف)\s+', '', s)
    return s.strip(' :：،,؛.\"«»()')


def _plausible_name(value: str, *, person: bool = False) -> bool:
    value = value.strip()
    if not (2 <= len(value) <= 75) or '\n' in value:
        return False
    if re.search(r'[@#]|https?://|t\.me/|\d{4,}', value, flags=re.I):
        return False
    if not re.search(r'[A-Za-zآ-ی]', value):
        return False
    tokens = _normalize(value).split()
    if len(tokens) > (5 if person else 7):
        return False
    generic = {'منابع', 'منبع', 'منابع آگاه', 'مقام', 'مقامات', 'منابع نزدیک',
               'یک مقام', 'کارشناسان', 'کارشناس', 'خبرنگار ما', 'خبرنگار', 'یک منبع آگاه', 'یک منبع مطلع',
               'یک منبع نزدیک', 'منبع آگاه', 'منبع مطلع', 'منابع مطلع',
               'منابع خبری', 'یک منبع خبری', 'یک رسانه خارجی',
               'یک خبرگزاری', 'یک رسانه', 'یک نشریه', 'برخی منابع',
               'رسانه ها', 'این رسانه', 'این خبرگزاری', 'این شخص', 'او',
               'وی', 'آنها', 'ما', 'یک رسانه', 'یک خبرگزاری', 'اطلاعیه'}
    if _normalize(value) in generic:
        return False
    if person and (not tokens or tokens[0] in ('خبرگزاری', 'روزنامه', 'شبکه', 'رسانه')):
        return False
    return True


def _candidates(text: str, pattern: str) -> list[tuple[int, str]]:
    return [(m.start(), (m.group('name') or '').strip())
            for m in re.finditer(pattern, text, flags=re.I | re.UNICODE)]


def _known_media_spans(text: str) -> list[tuple[int, int, str]]:
    results = []
    for display, variants in _MEDIA_ALIASES.items():
        for variant in variants:
            for m in re.finditer(_name_boundary_regex(variant), text, flags=re.I):
                results.append((m.start(), m.end(), display))
    return results


def _reporting_relation(text: str, start: int, end: int) -> bool:
    before = text[max(0, start-55):start]
    after = text[end:end+50]
    # "ترامپ در گفت‌وگو با فاکس نیوز گفت" attributes the statement to
    # Trump, not Fox News. Do not use the interview platform as a reporter.
    if re.search(r'(?:در\s+)?گفت\s*و\s*گو\s+با\s*$', before):
        return False
    # Quotation marks are common around outlets: «وال استریت ژورنال».
    before_clean = before.rstrip(' \"«(')
    after_clean = after.lstrip(' \"»)،')
    # Direct reporting cue immediately before a source.
    if re.search(r'(?:' + _ATTR_PREFIX + r'|'+ _MEDIA_TYPES +r')\s*$', before_clean, re.I):
        return True
    # Outlet explicitly does the reporting: 'Axios گزارش داد' / 'رویترز نوشت'.
    if re.match(r'\s*(?:،\s*)?(?:' + _REPORT_VERB + r')\b', after_clean, re.I):
        return True
    # "وال استریت ژورنال در گزارشی نوشت ..."
    if re.match(r'(?:در\s+گزارش(?:ی|\s+خود)?\s+)(?:' + _REPORT_VERB + r')\b', after_clean, re.I):
        return True
    # 'وال استریت ژورنال به نقل از منابع آگاه نوشت ...'.
    if re.match(r'(?:به\s+نقل\s+از|با\s+استناد\s+به)\s+.{2,55}?\s+'
                r'(?:' + _REPORT_VERB + r')\b', after_clean, re.I):
        return True
    # Explicit 'منبع: ...' tags, but never Telegram handle.
    if re.search(r'(?:منبع(?:\s+خبر)?|source)\s*[:：]\s*$', before_clean, re.I):
        return True
    return False


def _media_candidates(text: str) -> list[tuple[int, int, str]]:
    """Return (confidence, location, name); explicit sources only."""
    norm = _normalize(text)
    found = []
    # Well-known outlets cited as reporters; do not rely on the model filling fields.
    for start, end, display in _known_media_spans(norm):
        if _reporting_relation(norm, start, end):
            found.append((92, start, display))

    # Generic outlets immediately following identifying type, for unknown media.
    # Stop at punctuation and a reporting verb, not at the end of an entire sentence.
    type_pattern = (
        r'(?<!\w)(?:' + _MEDIA_TYPES + r')\s+'
        r'(?P<name>[A-Za-zآ-ی][\wآ-ی\s\u200c\-]{1,65}?)'
        r'(?=\s*(?:،|,|:|：|؛|\.|\n|$|(?:' + _REPORT_VERB + r')\b))'
    )
    for offset, name in _candidates(norm, type_pattern):
        clean = _strip_type(name)
        if not _plausible_name(clean):
            continue
        canonical = _known_media(clean) or clean
        found.append((86, offset, canonical))

    # Any outlet after a clear report attribution, including unfamiliar outlets.
    prefix_pattern = (
        r'(?:' + _ATTR_PREFIX + r')\s+[«\"(]?'
        r'(?P<name>(?:' + _MEDIA_TYPES + r'\s+)?[A-Za-zآ-ی][\wآ-ی\s\u200c\-]{1,65}?)'
        r'(?=\s*(?:،|,|:|：|؛|\.|\n|$|(?:' + _REPORT_VERB + r')\b|'
        r'\s+(?:که|در\s+گزارشی|درباره|در\s+بیانیه)))'
    )
    for offset, name in _candidates(norm, prefix_pattern):
        clean = _strip_type(name)
        if not _plausible_name(clean):
            continue
        known = _known_media(clean)
        # 'به نقل از علی رضایی' refers to a person; don't classify as media
        # unless the source is a known outlet or carries an explicit media type.
        had_media_type = bool(re.match(r'(?:'+_MEDIA_TYPES+r')\s+', name, re.I))
        if known or had_media_type or re.search(r'به\s+گزارش|طبق\s+گزارش|according\s+to|based\s+on', norm[offset:offset+40]):
            found.append((90, offset, known or clean))

    # Standalone source line: 'منبع: وال استریت ژورنال' or 'source: Reuters'.
    for m in re.finditer(r'(?:^|\n)\s*(?:منبع(?:\s+خبر)?|source)\s*[:：]\s*([^\n]{2,70})',
                         text, re.I):
        val = _strip_type(_normalize(m.group(1)))
        if _plausible_name(val):
            found.append((98, m.start(), _known_media(val) or val))

    # Source attribution at the beginning of a paragraph, e.g.
    # 'Axios: ...'. Do not treat a casual mid-sentence mention as a report.
    for m in re.finditer(r'(?m)^\s*(?:#فوری\s*[|｜]\s*)?'
                         r'(?P<outlet>[^\n:：]{2,50})\s*[:：]', text):
        label = _known_media(m.group('outlet').strip())
        if label:
            found.append((85, m.start(), label))

    # Prefer strongest explicit attribution, then whichever occurred first.
    return sorted(set(found), key=lambda row: (-row[0], row[1]))


# Telegram feeds frequently introduce a person's statement with a heading:
# "🔴🇺🇸 اسکات بسنت، وزیر خزانه‌داری آمریکا، درباره ایران:"
# The attribution is explicit even without "گفت"/"اعلام کرد".
_ROLE_HEADER = re.compile(
    r'^(?:وزیر|رئیس|رییس|معاون|سخنگوی|فرمانده|مدیر|مشاور|'
    r'سناتور|نماینده|استاندار|شهردار|سفیر|دادستان|'
    r'نخست\s+وزیر|عضو\s+(?:کنگره|مجلس|دولت)|مقام\s+)', re.I)
_TOPIC_HEADER = re.compile(
    r'^(?:درباره|در\s+مورد|در\s+خصوص|درخصوص|'
    r'پیرامون|راجع\s+به|در\s+رابطه\s+با|'
    r'در\s+واکنش\s+به|خطاب\s+به)\b', re.I)
_UNLIKELY_PERSON_WORDS = {
    'فوری', 'خبر', 'خبری', 'اخبار', 'عنوان', 'موضوع', 'گزارش',
    'ایران', 'آمریکا', 'اسرائیل', 'اقتصاد', 'بازار', 'دلار',
    'نرخ', 'قیمت', 'آخرین', 'جدید', 'بحران', 'تحولات',
    'نظامی', 'مذاکرات', 'بررسی', 'واکنش', 'اظهارات', 'منبع',
    'وزارت', 'سخنگوی', 'وزیر', 'رئیس', 'رییس', 'مدیر',
    'دولت', 'کاخ', 'سفید', 'مجلس', 'کشور', 'رسانه', 'خبرگزاری',
    'روزنامه', 'شبکه', 'پلیس', 'ارتش', 'شرکت', 'با', 'در',
    'به', 'از', 'برای', 'درباره', 'یک', 'دو', 'سه', 'و',
}
_SINGLE_NAME_SPEAKERS = {'ترامپ', 'نتانیاهو', 'عراقچی', 'پزشکیان', 'زلنسکی'}


def _header_name(value: str) -> str | None:
    """Select a likely person's name, never a generic topic or job title."""
    value = _normalize(value).strip('«»"“”()[] :：-—')
    if not _plausible_name(value, person=True) or _known_media(value):
        return None
    words = value.split()
    if not words or len(words) > 4:
        return None
    if len(words) == 1 and value not in _SINGLE_NAME_SPEAKERS:
        return None
    if any(w in _UNLIKELY_PERSON_WORDS for w in words):
        return None
    return value


def _header_person_candidates(text: str) -> list[tuple[int, int, str]]:
    """Find a speaker in a colon-ended heading at the start of the post.

    Require contextual attribution (role or topic of person's remarks),
    or an explicit quotation after a standalone name. Only the leading
    lines are scanned, so mention of a person inside the article is not
    mistaken for its source.
    """
    lines = (text or '').splitlines()
    found = []
    for index, original in enumerate(lines[:6]):
        line = _normalize(original)
        # Remove emoji/flags/ornaments from the start of the heading.
        line = re.sub(r'^[^a-zآ-ی]+', '', line, flags=re.I)
        line = re.sub(r'^(?:خبر\s+)?فوری\s*[|｜]\s*', '', line)
        if not line or line in {'فوری', 'خبر فوری'}:
            continue
        if ':' not in line and '：' not in line:
            continue
        before, after = re.split(r'[:：]', line, maxsplit=1)
        if len(before) > 135:
            continue
        if not (after.strip() or any(item.strip() for item in lines[index+1:])):
            continue
        segments = [v.strip() for v in re.split(r'[،,؛]', before) if v.strip()]
        if not segments:
            continue
        role_first = len(segments) >= 2 and bool(_ROLE_HEADER.match(segments[0]))
        if role_first:
            # 'سخنگوی کاخ سفید، کارولین لویت، درباره ایران:'
            person = _header_name(segments[1])
        else:
            # 'اسکات بسنت، وزیر خزانه داری آمریکا، درباره ایران:'
            person = _header_name(segments[0])
        if not person:
            continue
        if len(segments) == 1:
            # 'اسکات بسنت: «...».': a direct quotation is required.
            follows_as_quote = re.match(r'^\s*[«"“]', after) or re.search(
                r'(?m)^\s*[«"“]', '\n'.join(lines[index+1:index+3]))
            if not follows_as_quote:
                continue
        elif not (role_first or any(_ROLE_HEADER.match(v) or _TOPIC_HEADER.match(v)
                                    for v in segments[1:])):
            continue
        found.append((96, index, person))
    return found


def _person_candidates(text: str) -> list[tuple[int, int, str]]:
    norm = _normalize(text)
    result = _header_person_candidates(text)
    # 'به گفته علی رضایی، ...' / 'به نقل از عباس عراقچی، ...'.
    direct = (
        r'(?:به\s+گفته|به\s+اظهار|به\s+عقیده|به\s+نقل\s+از|به\s+ادعای)\s+'
        r'(?P<name>[A-Za-zآ-ی][\wآ-ی\s\u200c\-]{1,60}?)'
        r'(?=\s*(?:،|,|:|：|؛|\n|$|(?:که\b)))'
    )
    for offset, name in _candidates(norm, direct):
        candidate = name.strip()
        if (_plausible_name(candidate, person=True) and not _known_media(candidate)
                and not any(_known_media(token) for token in candidate.split())
                and not any(word in {'وزارت', 'دولت', 'سازمان', 'خبرگزاری',
                    'روزنامه', 'شبکه', 'رسانه', 'منبع', 'منابع'} for word in candidate.split())):
            result.append((88, offset, candidate))

    # "ترامپ در گفت‌وگو با فاکس نیوز گفت ..." -> person, not broadcaster.
    interview = re.compile(
        r'(?P<name>[a-zآ-ی][\wآ-ی]*(?:\s+[a-zآ-ی][\wآ-ی]*){0,2})'
        r'\s+در\s+گفت\s*و\s*گو\s+با\s+.{2,60}?'
        r'(?:' + _SPEECH_VERB + r')\b', re.I)
    for match in interview.finditer(norm):
        name = match.group('name').strip()
        if _plausible_name(name, person=True) and not _known_media(name):
            result.append((84, match.start(), name))

    # 'علی رضایی گفت' / 'ترامپ اعلام کرد'. Last few names before a speech verb.
    said = re.compile(r'(?:' + _SPEECH_VERB + r')\b', re.I)
    for match in said.finditer(norm):
        before = norm[max(0, match.start()-90):match.start()]
        parts = re.split(r'[،,؛:؟.!\n]', before)
        # "دونالد ترامپ، رئیس جمهور آمریکا، اعلام کرد": the person is
        # before the descriptive apposition between two commas. Or
        # "سخنگوی کاخ سفید، کارولین لویت، گفت": it is after that role.
        if len(parts) >= 3:
            first_part = ' '.join(parts[-3].strip().split()[-2:])
            second_part = ' '.join(parts[-2].strip().split()[-3:])
            role_tokens = {'رئیس', 'رئیس‌جمهور', 'وزیر', 'سخنگوی',
                           'فرمانده', 'سردار', 'معاون', 'دولت', 'کاخ',
                           'ارتش', 'رهبری', 'جمهور', 'آمریکا', 'ایران',
                           'اسرائیل', 'مجلس', 'کشور'}
            first_is_role = bool(set(first_part.split()) & role_tokens)
            second_is_role = bool(set(second_part.split()) & role_tokens)
            possible = (second_part if first_is_role and not second_is_role
                        else first_part)
            if (_plausible_name(possible, person=True)
                    and not _known_media(possible)
                    and not any(w in {'آمریکا','ایران','وزارت','دولت','سازمان',
                        'خارجه','کشور','ارتش','سخنگوی','رسانه'}
                        for w in possible.split())):
                result.append((68, match.start(), possible))

        # Take the end of the same clause, not a preceding full sentence.
        chunk = re.split(r'[،,؛:؟.!\n]', before)[-1]
        words = chunk.strip().split()
        if not words:
            continue
        # Prefer explicit named person after a title and avoid whole clauses.
        candidate = ' '.join(words[-2:]) if len(words) >= 2 else words[-1]
        # E.g. 'ترامپ امروز گفت' => last 2 words would be incorrect.
        noise = {'امروز', 'دیروز', 'همچنین', 'دوباره', 'اخیرا', 'اخیراً',
                 'سپس', 'پیشتر', 'تصریحا', 'بعدا', 'نیز', 'در', 'از', 'که'}
        while candidate.split() and candidate.split()[-1] in noise:
            candidate = ' '.join(candidate.split()[:-1])
        if not candidate:
            continue
        # Government bodies and geographic subjects are not named people.
        # A model-supported actual speaker can still be selected separately.
        nonperson_words = {'ایران', 'آمریکا', 'اسرائیل', 'وزارت', 'دولت',
            'خارجه', 'ارتش', 'سازمان', 'سخنگوی', 'کاخ', 'رسانه',
            'خبرگزاری', 'روزنامه', 'پارلمان', 'سپاه', 'منابع',
            'پلیس', 'اتحادیه', 'شرکت', 'ریاست', 'جمهوری', 'کشور'}
        if any(word in nonperson_words for word in candidate.split()):
            continue
        # Reject leading conjuncts/prepositions, pronouns, and generic roles.
        if any(candidate.startswith(v+' ') for v in ('که', 'در', 'از', 'با', 'به', 'برای', 'اگر')):
            continue
        if _known_media(candidate) or not _plausible_name(candidate, person=True):
            continue
        if candidate in ('آمریکا', 'ایران', 'اسرائیل', 'دولت', 'وزارت خارجه',
                         'این گزارش', 'یک مقام', 'مقام آمریکایی', 'مقام اسرائیلی'):
            continue
        # Need a credible 2-token name, or a single proper-looking name
        # (AI can still provide a different grounded candidate below).
        if len(candidate.split()) >= 2 or candidate in ('ترامپ', 'عراقچی', 'پزشکیان', 'نتانیاهو'):
            result.append((60, match.start(), candidate))
    # Opening a direct quotation with a named speaker also signals an
    # attributed statement: 'علی رضایی: «...».'.
    for m in re.finditer(r'(?m)^\s*(?P<speaker>[a-zآ-ی][^\n:：]{1,48})'
                         r'\s*[:：]\s*[«\"“]', text, re.I):
        candidate = _normalize(m.group('speaker'))
        if (_plausible_name(candidate, person=True)
                and not _known_media(candidate)
                and candidate not in {'خبر فوری', 'فوری', 'گزارش فوری', 'منبع خبر'}):
            result.append((74, m.start(), candidate))

    return sorted(set(result), key=lambda row: (-row[0], row[1]))


def _validate_ai_candidate(name: str, text: str, kind: str) -> bool:
    """Validate model-proposed source against original phrase-level evidence.

    Unlike the previous validator, we do NOT require the AI to quote a precise
    evidence substring. The model often paraphrases it or leaves it empty.
    However the proposed name must occur in a genuine reporting context.
    """
    if not isinstance(name, str) or not _plausible_name(name, person=(kind=='person')):
        return False
    norm = _normalize(text)
    alias_names = [name]
    if kind == 'media':
        standard = _known_media(name)
        if standard:
            alias_names += list(_MEDIA_ALIASES[standard])
    for value in alias_names:
        for m in re.finditer(_name_boundary_regex(value), norm, re.I):
            if kind == 'media':
                if _reporting_relation(norm, m.start(), m.end()):
                    return True
            else:
                after = norm[m.end():m.end()+45]
                before = norm[max(0, m.start()-25):m.start()]
                if (re.match(r'\s*(?:،\s*)?(?:' + _SPEECH_VERB + r')\b', after, re.I)
                        or re.search(r'(?:به\s+گفته|به\s+نقل\s+از|به\s+اظهار)\s*$', before, re.I)
                        or re.match(r'\s*[:：]\s*[«\"\']', after)):
                    return True
    return False


def select_credit(source_text: str, channel_name: str, *,
                  media_name: str = '', media_evidence: str = '',
                  person_name: str = '', person_evidence: str = '') -> tuple[str, str]:
    """Return (source label, 'media' | 'person' | 'channel').

    First extract attribution without depending on AI. The AI can propose
    additional names, but only if they are explicitly attributed in text.
    Source attribution is not fact checking; human approval still matters.
    """
    text = source_text or ''
    media = _media_candidates(text)
    people = _person_candidates(text)

    if _validate_ai_candidate(media_name, text, 'media'):
        # Prefer AI's full outlet name only when explicitly cited in the news.
        label = _known_media(media_name) or media_name.strip()
        if not media or all(_normalize(label) != _normalize(x[2]) for x in media):
            media.insert(0, (95, 0, label))
    if _validate_ai_candidate(person_name, text, 'person'):
        if not people or all(_normalize(person_name) != _normalize(x[2]) for x in people):
            people.insert(0, (95, 0, person_name.strip()))

    if media:
        return sorted(media, key=lambda x:(-x[0],x[1]))[0][2], 'media'
    if people:
        return sorted(people, key=lambda x:(-x[0],x[1]))[0][2], 'person'
    return (channel_name or '').strip(), 'channel'
