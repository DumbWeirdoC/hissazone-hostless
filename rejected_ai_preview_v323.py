"""Show an AI response as a normal publishable-format post, without review labels.

This module formats text only. The approval handler separately decides whether
an incomplete AI response must be edited before it may be published.
"""
from __future__ import annotations
import json
from formatter import format_post


def format_rejected_preview(candidate, reason=None, *, source=None, rules=None, credit=''):
    """Return a normal channel post, never intro text or a rejection reason.

    Returns empty when no meaningful AI text was actually produced. JSON
    fragments are not presented as a made-up news headline.
    """
    if not isinstance(candidate, dict):
        return ''
    headline = candidate.get('headline')
    body = candidate.get('body')
    headline = headline.strip() if isinstance(headline, str) else ''
    body = body.strip() if isinstance(body, str) else ''
    if headline or body:
        text = '\n\n'.join(part for part in (headline, body) if part)
    else:
        raw = candidate.get('raw')
        if not isinstance(raw, str):
            return ''
        text = raw.strip()
        # An invalid JSON payload is not a news article.
        if not text or text[:1] in '{[<' or text.startswith('```'):
            return ''
    # Only the deployed formatted-preview path passes rules; keep the helper
    # convenient to import in offline diagnostics without runtime dependencies.
    if rules is None or source is None:
        from html import escape
        return escape(text)
    return format_post(text, source, rules,
                       source_credit=credit, headline_emoji='') or ''
