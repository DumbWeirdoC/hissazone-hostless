"""Review-only headings and legacy footer markers never belong in news posts."""
from __future__ import annotations
import re

# For historical, already-queued AI preview messages from older versions.
_OLD_AI_HEADING = re.compile(r'^\s*🤖?\s*(?:<b>|<strong>|\*\*)?\s*نسخه\s*AI\b[^\n<*]*(?:</b>|</strong>|\*\*)?\s*', re.I)
_OLD_ORIGINAL_HEADING = re.compile(r'^\s*📝?\s*(?:<b>|<strong>|\*\*)?\s*نسخه\s*اصلی\b[^\n<*]*(?:</b>|</strong>|\*\*)?\s*', re.I)
_OLD_REASON_TAIL = re.compile(r'\s*(?:<i>|<em>|\*)?\s*علت رد\s*[:：][^\n<]*(?:</i>|</em>|\*)?\s*$', re.I)
_OLD_STATUS_TAIL = re.compile(r'\s*(?:✅\s*PUBLISHED(?:\s*\([^\n]*\))?|❌\s*REJECTED)\s*$', re.I)


def clean_post_preview(text: str) -> str:
    """Remove only known OLD review chrome, never the news or channel footer."""
    value = str(text or '')
    value = _OLD_AI_HEADING.sub('', value, count=1)
    value = _OLD_ORIGINAL_HEADING.sub('', value, count=1)
    # Older versions put a status AFTER the validation reason. Strip from
    # the outside in so both markers disappear, not just the last one.
    value = _OLD_STATUS_TAIL.sub('', value, count=1)
    value = _OLD_REASON_TAIL.sub('', value, count=1)
    value = _OLD_STATUS_TAIL.sub('', value, count=1)
    return value.strip()


def ai_review_text(post, rules):
    """Make legacy stored rejected-AI text a clean channel-formatted preview.

    A complete or manually edited AI candidate is the canonical text and is
    never re-formatted. A partial legacy AI preview may be displayed for an Edit,
    but publishing still requires a nonempty ai_candidate_body.
    """
    record = dict(post)
    if not str(record.get('ai_rejected_preview') or '').strip():
        return ''
    edited_or_complete = str(record.get('ai_candidate_body') or '').strip()
    if edited_or_complete:
        return clean_post_preview(edited_or_complete)
    raw = clean_post_preview(record.get('ai_rejected_preview') or '')
    if not raw:
        return ''
    # Already a complete channel layout; don't duplicate attribution or footer.
    if raw.startswith('<b>#خبر |') and '@HissAZone' in raw:
        return raw
    # Old deployments stored only an AI sentence with review headings/reason;
    # wrap it in the expected channel format WITHOUT making it publishable.
    from formatter import format_post, html_to_text
    return format_post(html_to_text(raw), record.get('source_name') or '', rules,
                       source_credit=record.get('source_credit') or '',
                       headline_emoji='') or ''
