"""Review-only editing helpers. No network, AI, or added background work."""
from __future__ import annotations

import re
from html import escape

from manual_edit import _styled, _serialize_styled, _link_runs, render_preserving_edit
from review_presentation_v326 import ai_review_text, clean_post_preview

PROMPT_FIELDS = {
    'original': ('edit_prompt_id', 'edit_prompt_user'),
    'ai': ('edit_ai_prompt_id', 'edit_ai_prompt_user'),
}


def full_variant_html(post, variant, rules=None):
    if variant == 'ai':
        if post.get('ai_candidate_body'):
            return clean_post_preview(post['ai_candidate_body'])
        return ai_review_text(post, rules) if rules else clean_post_preview(post.get('ai_rejected_preview') or '')
    return post['body'] if post.get('body_format') == 'html' else escape(post['body'])


def edit_prompt_text(post_id, user_id):
    return (f'<a href="tg://user?id={int(user_id)}">ویرایشگر</a>، '
            f'متن کامل نسخه نهایی خبر #{int(post_id)} رو در پاسخ به همین پیام بفرست. '
            'متن جدید جایگزین کل متن می‌شه؛ رسانه‌ها باقی می‌مونن.\n\n'
            'برای اصلاح کوتاه هم می‌تونی دقیقاً سه خط بفرستی:\n'
            '<code>/replace\nعبارت قبلی\nعبارت جدید</code>\n'
            'عبارت قبلی باید دقیقاً یک بار در همین نسخه وجود داشته باشه.')


def prompt_variant(post, message_id, sender_id):
    for variant, (id_field, user_field) in PROMPT_FIELDS.items():
        if post.get(id_field) == message_id and post.get(user_field) == sender_id:
            return variant
    return None


def replace_command(text, bot_username=''):
    """Return (old,new), None for ordinary text, or reject malformed commands."""
    first = text.split('\n', 1)[0].strip()
    if not first.lower().startswith('/replace'):
        return None
    if not re.fullmatch(r'/replace(?:@[A-Za-z0-9_]+)?', first, re.IGNORECASE):
        return None
    if '@' in first and first.split('@', 1)[1].lower() != bot_username.lower():
        return None
    lines = text.split('\n')
    if len(lines) != 3 or not lines[1].strip() or not lines[2].strip():
        raise ValueError('برای جایگزینی، سه خط بفرست: /replace، عبارت قبلی، عبارت جدید. هر دو عبارت باید متن داشته باشن.')
    return lines[1], lines[2]


def render_review_edit(text, old_html, *, entities=None, bot_username=''):
    command = replace_command(text, bot_username)
    if command is not None:
        old, new = command
        visible, old_styles = _styled(old_html)
        first = visible.find(old)
        if first < 0:
            raise ValueError('عبارت قبلی در این نسخه پیدا نشد؛ متن دقیق رو کپی کن.')
        if visible.find(old, first + 1) >= 0:
            raise ValueError('عبارت قبلی چند بار تکرار شده؛ عبارت مشخص‌تری انتخاب کن.')
        end = first + len(old)
        replacement = visible[:first] + new + visible[end:]
        # The unique exact range is known, so preserve styles by position rather
        # than diffing repeated text. Changing any part of a link drops that
        # entire old link run; its destination may no longer match the new text.
        styles = [set(items) for items in old_styles]
        for start, stop, link in _link_runs(old_styles):
            if start < end and stop > first:
                for index in range(start, stop):
                    styles[index].discard(link)
        common = set(styles[first])
        for items in styles[first + 1:end]:
            common.intersection_update(items)
        common = {item for item in common if item[0] != 'a'}
        changed = styles[:first] + [set(common) for _ in new] + styles[end:]
        return _serialize_styled(replacement, changed)
    if '[پیش‌نمایش کوتاه‌شده است]' in text:
        raise ValueError('این متن پیش‌نمایش کوتاه‌شده است. متن کامل رو بفرست یا با /replace فقط عبارت موردنظر رو اصلاح کن.')
    return render_preserving_edit(text, old_html, entities)
