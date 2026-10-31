"""Safe non-actionable Telegram preview of model output rejected by validation.

The displayed candidate is NEVER the approved/published payload.  It is
HTML-escaped and bounded to a single Telegram message for side-by-side review.
"""
from html import escape
import re


def rejection_label(reason):
    """Short informational label, not an instruction to accept rejected content."""
    message = str(reason or '').lower()
    if 'direct quotations' in message:
        return 'نقل‌قول مستقیم تغییر کرده است'
    if 'protected numbers' in message:
        return 'اعداد خبر تغییر کرده یا حذف شده‌اند'
    if 'protected latin names' in message:
        return 'نام‌های لاتین تغییر کرده یا حذف شده‌اند'
    if 'protected urls' in message or 'protected handles' in message:
        return 'لینک یا شناسه تغییر کرده است'
    if 'empty headline' in message or 'empty article body' in message:
        return 'تیتر یا متن خروجی ناقص است'
    if 'token limit' in message:
        return 'پاسخ مدل نیمه‌تمام مانده است'
    if 'json' in message:
        return 'قالب خروجی مدل نامعتبر است'
    if 'grammar' in message:
        return 'اشکال نگارشی در تیتر تشخیص داده شد'
    if 'too long' in message or 'too aggressively' in message or 'excessively' in message:
        return 'طول خروجی از حدود اعتبارسنجی خارج شده است'
    return 'خروجی با یکی از قواعد اعتبارسنجی سازگار نبود'


def format_rejected_preview(candidate, reason):
    """Produce one escaped informational message or '' when AI gave no text.

    Candidate is a dict with title/body or raw text. Never interpret as HTML.
    """
    if not isinstance(candidate, dict):
        return ''
    title = candidate.get('headline')
    body = candidate.get('body')
    raw = candidate.get('raw')
    if isinstance(title, str) or isinstance(body, str):
        blocks = []
        if isinstance(title, str) and title.strip():
            blocks.append(title.strip())
        if isinstance(body, str) and body.strip():
            blocks.append(body.strip())
        text = '\n\n'.join(blocks)
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        return ''
    if not text:
        return ''
    # Keep within Telegram 4096-char message (UTF-16). Conservative cap.
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
    units = len(text.encode('utf-16-le')) // 2
    if units > 3200:
        out, used = [], 0
        for char in text:
            size = len(char.encode('utf-16-le')) // 2
            if used + size > 3200:
                break
            out.append(char)
            used += size
        text = ''.join(out) + '\n…'
    return ('🤖 <b>نسخه AI (ردشده)</b>\n\n'
            + escape(text, quote=False)
            + '\n\n<i>علت رد: ' + escape(rejection_label(reason)) + '</i>')
