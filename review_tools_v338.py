"""Small, on-demand review helpers. No AI requests or background work."""
from __future__ import annotations

import math


def original_preview(post, *, message_id):
    """Only an active draft's own preview may reveal its preserved original."""
    if (not post or post.get('state') != 'pending' or message_id not in
            (post.get('preview_id'), post.get('ai_preview_id'))):
        return None
    original = post.get('original_body')
    if original is None:
        return 'متن اصلی این پیش‌نویس قدیمی ذخیره نشده.'
    header = f'متن اصلی خبر #{post["id"]}:\n\n'
    if not original:
        return header + 'این پیام فقط رسانه داشته و متن نداشته.'
    return header + original


def original_parts(text):
    """Losslessly split plain original text into safe Telegram-sized messages."""
    parts, current, units = [], [], 0
    for character in text:
        width = 2 if ord(character) > 0xFFFF else 1
        if units + width > 3800:
            parts.append(''.join(current))
            current, units = [], 0
        current.append(character)
        units += width
    if current:
        parts.append(''.join(current))
    return parts


def status_text(snapshot, *, day, limit, now, gemini_configured, groq_configured):
    values = snapshot['settings']
    def state(label, configured):
        if not configured:
            return 'کلید تنظیم نشده'
        seconds = max(0, values.get(label + '_pause_until', 0) - now)
        return f'در حال استراحت؛ حدود {math.ceil(seconds / 60)} دقیقه' if seconds else 'بدون توقف ثبت‌شده'
    counts = snapshot['counts']
    reserved = int(values.get('gemini_requests:' + day, 0))
    gemini_state = state('gemini', gemini_configured)
    if gemini_configured and reserved >= max(0, limit):
        gemini_state = ('سقف روزانه تنظیم‌شده پر شده؛ Groq در صورت دسترسی جایگزین است'
                        if limit > 0 else 'با سقف روزانه صفر غیرفعال شده')
    lines = ['وضعیت ربات HissAZone',
             f'درخواست‌های رزروشده Gemini امروز ({day}، وقت اقیانوس آرام): {reserved}/{limit}',
             'Gemini: ' + gemini_state,
             'Groq: ' + state('groq', groq_configured)]
    labels = (('await_media', 'منتظر رسانه'), ('await_ai', 'منتظر هوش مصنوعی'),
              ('queued', 'آماده ارسال برای بررسی'), ('pending', 'منتظر تأیید'),
              ('publishing', 'در حال انتشار'))
    lines.extend(f'{label}: {counts.get(key, 0)}' for key, label in labels)
    lines.append('این وضعیت اتصال زنده را آزمایش نمی‌کند.')
    return '\n'.join(lines)
