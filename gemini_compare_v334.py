"""Temporary review-only Gemini comparison; never a publishable draft."""
import html
import json

from formatter import html_to_text, split_text, utf16_length


def _string(value):
    return value if isinstance(value, str) else ''


def _raw_html(raw):
    """Display model-selected fields, *without* the editorial decoder.

    Gemini returns JSON, not Telegram HTML. This is a literal presentation of
    those fields: no corrected hashtags, people, attribution, emoji, pins,
    deduplication, source lookup or quote reclassification.
    """
    e = html.escape
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return e(raw)
    if not isinstance(data, dict):
        return e(raw)
    kind = _string(data.get('source_type'))
    headline = _string(data.get('headline'))
    tag, emoji = (_string(data.get(k)) for k in ('tag', 'emoji'))
    person, role = (_string(data.get(k)) for k in ('person_name', 'speaker_role'))
    title = headline
    if kind == 'person' and person:
        lead = person + ('، ' + role if role else '')
        title = lead + ':' + (' ' + headline if headline else '')
    parts = ['<b>' + e(f'{tag} | {emoji} {title}') + '</b>']
    blocks = data.get('blocks')
    if isinstance(blocks, list):
        for b in blocks:
            if not isinstance(b, dict):
                parts.append(e(json.dumps(b, ensure_ascii=False)))
                continue
            text = e(_string(b.get('text')))
            if b.get('kind') == 'quote_point':
                text = '🔹️ ' + text
            if b.get('kind') in ('quote', 'quote_point'):
                text = '<blockquote>' + text + '</blockquote>'
            parts.append(text)
    elif isinstance(data.get('body'), str):
        parts.append(e(data['body']))
    else:
        # Invalid structure remains visible rather than disappearing.
        return e(raw)
    source = ' | '.join(_string(data.get(k)) for k in ('source_fa', 'source_en') if _string(data.get(k)))
    if not source:
        source = _string(data.get('media_name'))
    if source:
        parts.append('<blockquote>' + e(source) + '</blockquote>')
    if _string(data.get('pin')):
        parts.append('📌 ' + e(data['pin']))
    # Show raw classification irrespective of the final outcome; no local
    # inference here. Evidence is useful for debugging a rejected attribution.
    meta = [f'source_type={kind}', f'person_name={person}', f'headline={headline}']
    if isinstance(blocks, list):
        meta.append('blocks=' + ', '.join(f'{b.get("kind", "?")}:{b.get("speaker", "")}' for b in blocks if isinstance(b, dict)))
    if _string(data.get('evidence')):
        meta.append('evidence=' + data['evidence'])
    parts.append('<code>' + e('\n'.join(meta)) + '</code>')
    return '\n\n'.join(parts)


def comparison_preview(post):
    """Exactly one diagnostic message; final draft follows separately."""
    if not post.get('compare_outcome'):
        return ''
    try:
        snapshot = json.loads(post.get('compare_snapshot') or '{}')
    except (TypeError, ValueError):
        snapshot = {}
    if not isinstance(snapshot, dict):
        snapshot = {}
    raw = _string(snapshot.get('raw'))
    status = _string(snapshot.get('status')) or 'not_recorded'
    outcome = _string(post.get('compare_outcome'))
    reason = ' | '.join(dict.fromkeys(x for x in (
        _string(snapshot.get('reason')), _string(post.get('compare_reason'))) if x))
    labels = {'gemini': 'تأیید شده؛ پیام بعدی خروجی نهایی Gemini است',
              'groq': 'پیام بعدی خروجی Groq است',
              'fallback': 'رد شده یا بدون پاسخ؛ پیام بعدی نسخهٔ اصلی در قالب fallback است'}
    head = '<b>🧪 Gemini — قبل از بررسی | #' + html.escape(str(post['id'])) + '</b>\n'
    head += html.escape(f'وضعیت: {status} | {labels.get(outcome, outcome)}')
    if reason:
        head += '\n' + html.escape('علت: ' + reason[:500])
    content = _raw_html(raw) if raw else 'هیچ خروجی متنی از Gemini دریافت یا ثبت نشد.'
    rendered = head + '\n\n' + content
    if utf16_length(html_to_text(rendered)) <= 3800:
        return rendered
    # For unusually long responses preserve valid HTML and do not introduce a
    # third message. Entire original JSON remains saved in PostgreSQL.
    return html.escape(split_text(html_to_text(rendered), 3650)[0]) + '\n\n[پیش‌نمایش آزمایشی کوتاه شده؛ پاسخ کامل در دیتابیس محفوظ است]'


async def send_comparison(bot, review_peer, store, post):
    """Dedicated message ID (never recognized as an editable/publishable draft)."""
    if not post.get('compare_outcome') or post.get('compare_preview_id'):
        return
    msg = await bot.send_message(review_peer, comparison_preview(post),
                                 parse_mode='html', link_preview=False)
    store.change(post['id'], compare_preview_id=msg.id)
