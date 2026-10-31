"""Visible source-credit policy for original Telegram posts.

@shin_persian is a *verified source-channel exception* chosen by the operator:
its credit is ALWAYS the exact string `شین|shin`, regardless of mentions,
reporters, other sources or LLM output inside the message.

Other reposting channels must never be used as an automatic source credit.
This visible credit policy does not waive source attribution/copyright duties.
"""
import re
import unicodedata


SHIN_CHANNEL_USERNAME = 'shin_persian'
SHIN_VISIBLE_CREDIT = 'شین|shin'


def _normalize_username(value: str | None) -> str:
    """Normalize a Telegram username, not a human-readable channel title."""
    candidate = unicodedata.normalize('NFKC', str(value or '')).strip()
    if candidate.startswith('@'):
        candidate = candidate[1:]
    return candidate.casefold()


def is_shin_channel(channel_title: str, channel_username: str | None = None) -> bool:
    """Match ONLY @shin_persian; never trust a mutable display title.

    channel_title is intentionally ignored, retained for compatible callers.
    """
    return _normalize_username(channel_username) == SHIN_CHANNEL_USERNAME


# The exact Shin username in an attribution/credit footer is a deliberate
# operator override.  Do not match arbitrary mentions in the body of news.
_SHIN_REFERENCE = re.compile(
    r"(?<![\w])(?:@shin_persian\b|(?:https?://)?t\.me/shin_persian\b)",
    re.IGNORECASE,
)


def contains_shin_footer(original_text: str | None) -> bool:
    """Find @shin_persian in a footer, including `𝕏 · @shin_persian`.

    Keep this separate from the AI-cleaned news: the cleaner may remove
    forwarding signatures, but the source preference must use the RAW post.
    Plain Telegram message text and Markdown-exported links both work.
    """
    if not original_text:
        return False
    lines = [line.strip() for line in original_text.splitlines() if line.strip()]
    for line in lines[-3:]:
        normalized = unicodedata.normalize('NFKC', line)
        hit = _SHIN_REFERENCE.search(normalized)
        if not hit:
            continue
        before = normalized[:hit.start()].strip()
        after = normalized[hit.end():].strip()
        # Username as a standalone last line, possibly with Markdown link.
        if not before or re.fullmatch(r'[\W_]*', before, re.UNICODE):
            if not after or after.startswith('](') or re.fullmatch(r'[\W_]*', after):
                return True
        # Attribution footer with a separator, social media marker or join label.
        if any(marker in before for marker in ('·', '|', '𝕏', 'X.com', 'Join Us', 'JOIN US')):
            if len(before) < 120:
                return True
    return False


def forced_credit(channel_title: str, channel_username: str | None = None,
                  original_text: str | None = None) -> str:
    """Force Shin credit for its real channel OR an explicit Shin footer."""
    if is_shin_channel(channel_title, channel_username) or contains_shin_footer(original_text):
        return SHIN_VISIBLE_CREDIT
    return ''


def unattributed_credit(channel_title: str, channel_username: str | None = None,
                        original_text: str | None = None) -> str:
    """No fallback for other reposting channels when no source can be verified."""
    return forced_credit(channel_title, channel_username, original_text)
