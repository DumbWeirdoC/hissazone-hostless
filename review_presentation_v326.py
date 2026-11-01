"""Review-only headings and legacy footer markers never belong in news posts."""
from __future__ import annotations
import re

# For historical, already-queued AI preview messages from older versions.
_OLD_AI_HEADING = re.compile(r'^\s*🤖\s*<b>نسخه AI[^<]*</b>\s*', re.I)
_OLD_ORIGINAL_HEADING = re.compile(r'^\s*📝\s*<b>نسخه اصلی[^<]*</b>\s*', re.I)
_OLD_REASON_TAIL = re.compile(r'\s*<i>علت رد:[^<]*</i>\s*$', re.I)
_OLD_STATUS_TAIL = re.compile(r'\s*(?:✅\s*PUBLISHED(?:\s*\([^\n]*\))?|❌\s*REJECTED)\s*$', re.I)


def intro_label(variant: str, post_id: int) -> str:
    if variant == 'ai':
        return f'🤖 نسخه AI | پیش‌نویس #{int(post_id)}'
    if variant == 'original':
        return f'📝 نسخه اصلی | پیش‌نویس #{int(post_id)}'
    raise ValueError('Unknown review variant')


def clean_post_preview(text: str) -> str:
    """Remove only known OLD review chrome, never the news or channel footer."""
    value = str(text or '')
    value = _OLD_AI_HEADING.sub('', value, count=1)
    value = _OLD_ORIGINAL_HEADING.sub('', value, count=1)
    value = _OLD_REASON_TAIL.sub('', value, count=1)
    value = _OLD_STATUS_TAIL.sub('', value, count=1)
    return value.strip()
