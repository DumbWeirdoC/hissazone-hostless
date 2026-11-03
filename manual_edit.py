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


# V330: Preserve formatting when Telegram clients copy a rich preview as plain text.
# Diff the old and replacement *visible* text. Never reconstruct deleted words,
# restore signatures, call AI, or append any template during a manual edit.
from difflib import SequenceMatcher
from html.parser import HTMLParser
from urllib.parse import urlsplit

_STYLES = {'b', 'i', 'u', 's', 'code', 'pre', 'blockquote', 'spoiler'}
_STYLE_ORDER = {'blockquote': 0, 'pre': 1, 'code': 2, 'b': 3,
                'i': 4, 'u': 5, 's': 6, 'spoiler': 7, 'a': 8}


def _normal_tag(tag, attrs):
    tag = tag.lower()
    if tag in ('strong',):
        tag = 'b'
    elif tag in ('em',):
        tag = 'i'
    elif tag in ('strike', 'del'):
        tag = 's'
    elif tag == 'span' and 'tg-spoiler' in dict(attrs).get('class', '').split():
        tag = 'spoiler'
    if tag in _STYLES:
        return (tag, '')
    if tag == 'a':
        url = dict(attrs).get('href', '')
        if urlsplit(url).scheme.lower() in ('http', 'https', 'tg'):
            return ('a', url)
    return None


class _StyledText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chars = []
        self.styles = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        self.stack.append((tag, _normal_tag(tag, attrs)))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        tags = frozenset(style for _, style in self.stack if style is not None)
        self.chars.extend(data)
        self.styles.extend([tags] * len(data))


def _styled(html):
    parser = _StyledText()
    parser.feed(html)
    parser.close()
    return ''.join(parser.chars), parser.styles


def _link_runs(styles):
    """Yield complete link spans; partial original links must never be reused."""
    i = 0
    while i < len(styles):
        links = [style for style in styles[i] if style[0] == 'a']
        if not links:
            i += 1
            continue
        link = links[0]
        end = i + 1
        while end < len(styles) and link in styles[end]:
            end += 1
        yield i, end, link
        i = end


def _open_style(item):
    tag, url = item
    if tag == 'a':
        return '<a href="' + escape(url, quote=True) + '">'
    if tag == 'spoiler':
        return '<span class="tg-spoiler">'
    return '<' + tag + '>'


def _close_style(item):
    return '</span>' if item[0] == 'spoiler' else '</' + item[0] + '>'


def _serialize_styled(text, styles):
    chunks, active = [], []
    for char, tagset in zip(text, styles):
        wanted = sorted(tagset, key=lambda item: (_STYLE_ORDER[item[0]], item[1]))
        common = 0
        while common < min(len(active), len(wanted)) and active[common] == wanted[common]:
            common += 1
        chunks.extend(_close_style(item) for item in reversed(active[common:]))
        chunks.extend(_open_style(item) for item in wanted[common:])
        chunks.append(escape(char))
        active = wanted
    chunks.extend(_close_style(item) for item in reversed(active))
    return ''.join(chunks)


def render_preserving_edit(text: str, old_html: str, entities=None) -> str:
    """Preserve original Telegram formatting on unchanged text after copy/paste.

    New text remains the EXACT replacement (no old words may be restored).
    New Telegram formatting wins for links, while original bold/quotes/links on
    unchanged text survive a plain clipboard copy. Edited runs inherit common
    non-link styling. Invalidated links are dropped rather than misapplied.
    """
    supplied_html = render_complete_edit(text, entities)
    new_plain, supplied_styles = _styled(supplied_html)
    old_plain, old_styles = _styled(old_html or '')
    if not old_plain or len(new_plain) > 6000 or len(old_plain) > 6000:
        return supplied_html
    if old_plain == new_plain and not any(supplied_styles):
        return old_html

    inherited = [set() for _ in new_plain]
    old_to_new = {}
    matcher = SequenceMatcher(None, old_plain, new_plain, autojunk=False)
    for operation, i1, i2, j1, j2 in matcher.get_opcodes():
        if operation == 'equal':
            for i, j in zip(range(i1, i2), range(j1, j2)):
                inherited[j].update(old_styles[i])
                old_to_new[i] = j
        elif j1 < j2:
            if i1 < i2:  # Replacing a formatted word keeps its shared styling.
                common = set(old_styles[i1])
                for old_style in old_styles[i1+1:i2]:
                    common.intersection_update(old_style)
            elif 0 < i1 < len(old_styles):  # Insertion INSIDE a styled span.
                common = set(old_styles[i1-1]) & set(old_styles[i1])
            else:
                common = set()
            common = {tag for tag in common if tag[0] != 'a'}
            for j in range(j1, j2):
                inherited[j].update(common)

    allowed_old_links = set()
    for start, end, link in _link_runs(old_styles):
        mapped = [old_to_new.get(i) for i in range(start, end)]
        if all(j is not None for j in mapped) and mapped == list(range(mapped[0], mapped[0]+len(mapped))):
            allowed_old_links.update((j, link) for j in mapped)

    final_styles = []
    for j, explicit in enumerate(supplied_styles):
        kept = {item for item in inherited[j]
                if item[0] != 'a' or (j, item) in allowed_old_links}
        # An explicitly provided new link should override an inherited one.
        if any(item[0] == 'a' for item in explicit):
            kept = {item for item in kept if item[0] != 'a'}
        final_styles.append(kept | set(explicit))
    return _serialize_styled(new_plain, final_styles)
