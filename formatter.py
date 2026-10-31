"""Deterministic Telegram HTML formatting for channel drafts.

First nonempty line = headline; following lines = body. An explicit empty
source credit means NO source block. Only `shin` has an automatic fallback.
"""
from short_news_dedupe import remove_redundant_short_body
from source_body_dedupe import remove_redundant_source_tail

from news_cleanup import scrub_news_text # V19 EDITORIAL_CLEANUP_AFTER_RULES

import html
import re
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
import json
from urllib.parse import urlparse

from source_credit_policy import unattributed_credit
from news_outlet_registry import bilingual_credit, validate_bilingual_registry
from headline_emoji import normalize_emoji


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []

    def handle_data(self, data):
        self.items.append(data)


def html_to_text(content: str) -> str:
    parser = _PlainText()
    parser.feed(content)
    parser.close()
    return ''.join(parser.items)


def utf16_length(value: str) -> int:
    return len(value.encode('utf-16-le')) // 2


def split_text(value: str, limit: int = 3800) -> list[str]:
    """Split text on good boundaries without splitting surrogate pairs."""
    chunks = []
    rest = value.strip()
    while utf16_length(rest) > limit:
        budget = 0
        end = 0
        for ix, ch in enumerate(rest):
            needed = 2 if ord(ch) > 0xFFFF else 1
            if budget + needed > limit:
                break
            end = ix + 1
            budget += needed
        pos = rest.rfind('\n', 0, end)
        if pos < end // 3:
            pos = rest.rfind(' ', 0, end)
        if pos < end // 3:
            pos = end
        chunks.append(rest[:pos].strip())
        rest = rest[pos:].strip()
    if rest:
        chunks.append(rest)
    return chunks


def delivery_parts(body: str, body_format: str) -> list[tuple[str, str]]:
    """One rich Telegram message if short enough; safe plain fallback if long."""
    if body_format == 'html':
        rendered = html_to_text(body)
        if utf16_length(rendered) <= 3800:
            return [(body, 'html')]
        return [(chunk, 'plain') for chunk in split_text(rendered)]
    return [(chunk, 'plain') for chunk in split_text(body)]


def load_rules(path: Path) -> dict:
    rules = json.loads(path.read_text(encoding='utf-8'))
    # Fail clearly at startup if Persian names are missing/incomplete.
    validate_bilingual_registry()
    if not rules.get('headline_tag'):
        raise ValueError('Missing headline_tag in rules.json')
    if not isinstance(rules.get('source_labels', {}), dict):
        raise ValueError('source_labels must be a JSON object')
    url = rules.get('footer_link_url', '')
    parsed = urlparse(url)
    if parsed.scheme not in ('https',) or not parsed.netloc:
        raise ValueError('footer_link_url must use https')
    return rules


def _signature_comparison(line: str) -> str:
    """Simplify invisible characters only when matching tail signatures.

    Do NOT change Persian zero-width joining marks inside the real news copy.
    """
    return (line.replace('\u00a0', ' ')
                .replace('\u202f', ' ')
                .replace('\u200e', '')
                .replace('\u200f', '')
                .replace('\u200b', '')
                .replace('\ufe0f', '')
                .strip())


def remove_trailing_signatures(lines: list[str], rules: dict) -> list[str]:
    """Remove only matching signature lines AT THE VERY END of a post.

    This is intentionally not content-wide filtering. A news sentence that
    mentions a username or journalist is not removed. Review the source
    channel's permissions and retain whatever credit is required.
    """
    if not rules.get('remove_trailing_signatures', True):
        return lines
    patterns = [re.compile(p, re.IGNORECASE | re.UNICODE)
                for p in rules.get('tail_signature_patterns', [])]
    if not patterns:
        return lines
    result = lines[:]
    while result and not result[-1].strip():
        result.pop()
    removed = 0
    limit = int(rules.get('max_footer_lines', 4))
    # Don't search earlier than the last N nonempty lines. Only a consecutive
    # trailer is considered; once genuine text is found, stop immediately.
    while result and removed < limit:
        final_line = _signature_comparison(result[-1])
        if not any(pattern.fullmatch(final_line) for pattern in patterns):
            break
        result.pop()
        removed += 1
        while result and not result[-1].strip():
            result.pop()
    return result


def clean_source_text(raw: str, rules: dict) -> str:
    """Clean configured promotional trailers BEFORE asking AI to rewrite the news.

    Keep the separate source channel name for review and source attribution.
    """
    text = raw.replace('\r\n', '\n').replace('\r', '\n').strip()
    for entry in rules.get('replacements', []):
        old = entry.get('old', '')
        if old:
            text = text.replace(old, entry.get('new', ''))
    filters = [re.compile(p) for p in rules.get('drop_line_patterns', [])]
    lines = [line.rstrip() for line in text.splitlines()
             if not any(pattern.search(line) for pattern in filters)]
    while lines and not lines[0].strip():
        lines.pop(0)
    lines = remove_trailing_signatures(lines, rules)
    while lines and not lines[-1].strip():
        lines.pop()
    cleaned = '\n'.join(lines)
    if rules.get('collapse_blank_lines', True):
        cleaned = re.sub(r'\n\s*\n(?:\s*\n)*', '\n\n', cleaned)
    return scrub_news_text(cleaned.strip())


def format_post(raw: str, source: str, rules: dict, *, news_note: str | None = None,
                source_credit: str | None = None, headline_emoji: str | None = None) -> str:
    text = clean_source_text(raw, rules)
    if not text:
        return ''
    lines = text.splitlines()

    # The outgoing channel tag is #خبر. Incoming posts and manual edits may
    # still contain the old #فوری tag: remove either marker before formatting.
    headline_tag = '#خبر'
    first_line = lines[0].strip()
    marker = re.match(r'^#(?:فوری|خبر)(?=\s|[|｜:：—–-]|$)\s*', first_line)
    if marker:
        title = first_line[marker.end():].lstrip(' |｜:：—–-').strip()
        content_lines = lines[1:]
    else:
        title = first_line
        content_lines = lines[1:]

    message = '\n'.join(content_lines).strip()
    if rules.get('collapse_blank_lines', True):
        message = re.sub(r'\n\s*\n(?:\s*\n)*', '\n\n', message)

    # An explicit empty string is intentional: omit the whole credit line.
    # Never infer attribution from a reposting Telegram channel.
    actual_source = (source_credit if source_credit is not None
                     else unattributed_credit(source))
    selected_emoji = normalize_emoji(headline_emoji)
    if selected_emoji and title and not title.startswith(selected_emoji):
        title = selected_emoji + ' ' + title
    header = (f'<b>{html.escape(headline_tag)} | {html.escape(title)}</b>'
              if title else f'<b>{html.escape(headline_tag)}</b>')
    blocks = [header]
    message = remove_redundant_source_tail(message, actual_source)  # V21 DEDUPE_SOURCE_BEFORE_BODY
    message = remove_redundant_short_body(title, message)  # V20 SHORT_HEADLINE_DEDUP
    if message:
        blocks.append(html.escape(message))
    # This channel credit is SEPARATE from the original post's removable
    # signature: it should never be silently confused with the news agency.
    if actual_source:
        # Presentation only: never change the source decision or manual Edit.
        # Known media become 'فارسی | English'; people and Shin stay intact.
        blocks.append(f'<blockquote>{html.escape(bilingual_credit(actual_source))}</blockquote>')
    link_label = rules.get('footer_link_label', '@HissaZone')
    link_url = rules['footer_link_url']
    signature_link = f'<a href="{html.escape(link_url, quote=True)}">{html.escape(link_label)}</a>'
    signature_link = html.escape(rules.get('footer_prefix', '')) + signature_link  # V23 CHANNEL_FOOTER_PREFIX
    blocks.append(signature_link)  # NO_PIN_V18_FORMATTER
    return '\n\n'.join(blocks)
