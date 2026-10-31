"""Preserve an approver's COMPLETE Telegram message as an exact manual replacement.

No headline rebuilding, source attribution, signature, note, or proofreading runs
on manual edits. The content is HTML-escaped and Telegram formatting is kept.
"""
from __future__ import annotations

from html import escape
import re

# Telegram clients can send formatted entities. For users who type raw Markdown
# into a reply, also accept simple Telethon-compatible bold and text links.
_MARKDOWN = re.compile(r'\*\*[^\n*]+\*\*|\[[^\]\n]+\]\(https?://[^\s)]+\)')


def render_complete_edit(text: str, entities=None) -> str:
    """Return safely encoded HTML representing the entire user's replacement.

    If a user removes a title, quote, 📌 line or channel link, it stays removed.
    Telegram-format entities (bold, blockquote, links) take precedence over
    literal Markdown markup. Non-formatted input is preserved as literal text.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Replacement text must not be empty')

    if entities:
        from telethon.extensions import html as telegram_html
        return telegram_html.unparse(text, entities)

    if _MARKDOWN.search(text):
        from telethon.extensions import html as telegram_html
        from telethon.extensions import markdown as telegram_markdown
        parsed, parsed_entities = telegram_markdown.parse(text)
        return telegram_html.unparse(parsed, parsed_entities)

    return escape(text)
