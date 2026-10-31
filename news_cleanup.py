"""Conservative cleanup of Telegram promotional *text* and publication metadata.

Keeps the reported facts. Never modifies media pixels/files. Original raw post
remains in SQLite; explicit source attribution is handled separately from raw.
"""
from __future__ import annotations

import html
import re
import unicodedata

_LINK = re.compile(r'\[([^\]\n]+)\]\(https?://[^\s)]+\)', re.I)
_STANDALONE_HANDLE = re.compile(r'^@(?:[A-Za-z][A-Za-z0-9_]{3,31})$')
_STANDALONE_TG_URL = re.compile(r'^(?:https?://)?(?:www\.)?t\.me/(?:[A-Za-z][A-Za-z0-9_]{3,31})/?$', re.I)
_FROMIRAN_INCIDENT = re.compile(r'^(?:https?://)?fromiran\.sh1n\.org/incidents/[^\s]+$', re.I)
_MD_BOLD = re.compile(r'^(?:\*\*|__)(.*?)(?:\*\*|__)$')
_PROMO = re.compile(
    r'^(?:(?:✅|📣|📢|👑|📌|🔔|🔗)\s*)?'
    r'(?:join\s*us|follow\s*us|subscribe|عضو\s+(?:کانال|شو|شید)|'
    r'با\s+ما\b|ما\s+را\s+دنبال\s+کنید|برای\s+اخبار\s+بیشتر|'
    r'به\s+کانال\s+ما\b|جهت\s+دریافت\s+اخبار|\bjoin\s*our\b)', re.I)
_DELAY = re.compile(
    r'^(?:\[?\s*)?(?:پست\s+(?:با\s+)?تأخیر(?:ی)?\b|'
    r'پست\s+(?:با\s+)?تاخیر(?:ی)?\b|Delayed\s+Post\s+via\s+FromIran\b)', re.I)
_X_CREDIT = re.compile(r'^(?:𝕏|X|Twitter|X\.com)\s*[·|•-]\s*@?[A-Za-z0-9_]{4,32}$', re.I)
_BRAND_FOOT = re.compile(r'^(?:Shin\s*✓\s*@\w+|[@#]?[\w]+\s*\|\s*𝓛𝓔𝓘𝓛𝓘)$', re.I)

# V32 SOURCE_SIGNATURE: trailing repost author tag is not news.
_SIGNATURE_FOOT_V32 = re.compile(r'^\s*📝\s*[A-Za-z0-9_]{3,40}\s*$')


def _display(line: str) -> str:
    # Only for classification: preserve the original actual line when keeping.
    line = html.unescape(line).replace('\u00a0', ' ')
    line = _LINK.sub(r'\1', line)
    line = re.sub(r'</?[^>\n]+>', '', line)
    line = line.strip()
    for _ in range(2):
        match = _MD_BOLD.fullmatch(line)
        if match:
            line = match.group(1).strip()
    return line


def _test(line: str) -> str:
    text = unicodedata.normalize('NFKC', _display(line))
    text = text.replace('\u200b', '').replace('\u200e', '').replace('\u200f', '')
    return text.strip().strip('"“”\'')


def _is_footer(line: str) -> bool:
    text = _test(line)
    if not text:
        return True
    if _SIGNATURE_FOOT_V32.fullmatch(text):
        return True
    if _STANDALONE_HANDLE.fullmatch(text) or _STANDALONE_TG_URL.fullmatch(text):
        return True
    if _FROMIRAN_INCIDENT.fullmatch(text) or _DELAY.match(text):
        return True
    if _PROMO.match(text) or _X_CREDIT.fullmatch(text) or _BRAND_FOOT.fullmatch(text):
        return True
    # A short channel-branded end card ('👑 @channel | signature').
    if re.match(r'^\s*(?:👑|📣|📢)\s*@\w+(?:\s*\|.*)?$', text):
        return True
    return False


def _is_certain_nonnews_line(line: str) -> bool:
    """Recognizable distribution metadata even when LLM moves it above a paragraph.

    Do not strip bare @handles here: they can be factual in the news body.
    """
    text = _test(line)
    return bool(_DELAY.match(text) or _FROMIRAN_INCIDENT.fullmatch(text)
                or _PROMO.match(text) or _X_CREDIT.fullmatch(text))


def _is_header_metadata(line: str) -> bool:
    text = _test(line)
    return bool(re.fullmatch(r'Shin\s*✓\s*@\w+', text, re.I))


def scrub_news_text(raw: str) -> str:
    """Trim only identifiable Telegram promo/footer metadata.

    The cleaner is idempotent; it never removes usernames within factual
    sentences, ordinary news links, attributed quotes, or named journalists.
    The source detector MUST receive the original unmodified text separately.
    """
    if not isinstance(raw, str) or not raw.strip():
        return ''
    raw = raw.replace('\r\n', '\n').replace('\r', '\n').strip()
    lines = raw.split('\n')
    while lines and not lines[0].strip():
        lines.pop(0)
    # Branding sometimes precedes the actual post as a one-line masthead.
    if lines and _is_header_metadata(lines[0]):
        lines.pop(0)
    while lines and not lines[0].strip():
        lines.pop(0)

    # Consider only the trailing block; an @handle in the middle of a quote
    # is news content and must never disappear.
    while lines and not lines[-1].strip():
        lines.pop()
    removed = 0
    while lines and removed < 12:
        if not _is_footer(lines[-1]):
            break
        lines.pop()
        removed += 1
        while lines and not lines[-1].strip():
            lines.pop()
    # Some press posts have an incident link placed just above the trailing
    # signature; all such footer lines were removed in the preceding pass.
    lines = [line for line in lines if not _is_certain_nonnews_line(line)]
    text = '\n'.join(line.rstrip() for line in lines).strip()
    return re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+', '\n\n', text)
