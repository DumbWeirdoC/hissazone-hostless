# راهنمای انتقال HissAZone V32.5 به Hostless (PostgreSQL + StringSession)

این بسته بر اساس فایل Gemini-V31.rar آماده شده و شامل داده/کلید/Session خصوصی نیست.

## 1. بکاپ و توقف

1. ربات ویندوزی را متوقف کنید.
2. از `posts.sqlite3` و `reader.session` و `publisher.session` و `.env` کپی خصوصی و امن تهیه کنید.
3. **بسته کامل RAR پروژه را در GitHub آپلود نکنید؛ چون شامل فایل‌های شخصی است.**

## 2. ساخت GitHub خصوصی

1. وارد github.com شوید و New repository بسازید.
2. نام پیشنهادی `hissazone-hostless` و حالت **Private**.
3. محتوای ZIP آماده Hostless را در ریشه ریپازیتوری قرار دهید (نه خود ZIP).
4. مطمئن شوید `.env`, فایل‌های `*.session` و `posts.sqlite3` در GitHub نیستند.

## 3. ثبت‌نام Hostless و دیتابیس

1. در hostless.cloud با GitHub/Google حساب بسازید و پروژه جدید ایجاد کنید.
2. Databases > Create Database > PostgreSQL 17.
3. برای ماندن در سهمیه رایگان، نمونه: 0.2 vCPU، 256 MiB RAM و 256 MiB Storage.
4. قبل از تایید، Billing را ببینید؛ اگر مبلغ غیر صفر یا ارتقای Unleashed درخواست شد تایید نکنید.
5. بعد از RUNNING شدن دیتابیس، Connection String را در محیط خصوصی خودتان نگه دارید.

## 4. تبدیل سشن قدیمی محلی

فایل `export_hostless_sessions.py` را در CMD با مسیر **پوشه قدیمی** اجرا کنید:

```
py export_hostless_sessions.py "C:\Users\Ario_A\Downloads\Tel-Bot\Gemini-V31"
```

خروجی `hostless_sessions.env` در **پوشه قدیمی** است. مقدارهای `READER_SESSION` و `PUBLISHER_SESSION` را فقط داخل Environment/Secrets هاست وارد کنید. فایل را در GitHub یا پیام‌رسان ارسال نکنید.

## 5. انتقال SQLite قدیمی (اختیاری اما برای حفظ پیش‌نویس‌ها لازم)

برای اجرای ابزار، روی کامپیوتر خودتان:

```
py -m pip install -r requirements.txt
```

در PowerShell:

```
$env:DATABASE_URL = 'postgresql://...from-hostless...?sslmode=require'
py migrate_sqlite_to_hostless.py "C:\Users\Ario_A\Downloads\Tel-Bot\Gemini-V31\posts.sqlite3"
Remove-Item Env:DATABASE_URL
```

پروژه قدیمی در طول انتقال باید خاموش بماند. دیتابیس مقصد باید در این مرحله هنوز مورد استفاده Worker نباشد.

## 6. Worker

Hostless > Project > Workers > Create worker > Standalone:

- Repository: `hissazone-hostless`
- Branch: `main`
- Build System: Detect automatically / Railpack
- Build Command: `pip install -r requirements.txt` (اگر لازم بود)
- Start Command: `python main.py`
- 1 Replica; CPU 0.2, RAM 256 MiB به‌عنوان نقطه شروع، داخل سهمیه حساب
- Storage: `No volume` (فایل‌های پایدار را PostgreSQL نگه می‌دارد)

Environment variables لازم:

```
API_ID
API_HASH
BOT_TOKEN
GROQ_API_KEY
DATABASE_URL
SOURCE_CHANNELS
REVIEW_CHAT_ID
TARGET_CHANNEL
APPROVER_IDS
READER_SESSION
PUBLISHER_SESSION
MEDIA_TRANSFER_MODE=telegram_copy
STARTUP_MODE=new_only
GROQ_MODEL=openai/gpt-oss-120b
```

**مقادیر حساس را هرگز در GitHub وارد نکنید.**

## 7. آزمایش و نگهداری

در Logs به دنبال `Watching`, `Startup mode=new_only`, `Ready` بگردید.
یک پیام آزمایشی از یکی از منابع بفرستید و مسیر گروه تایید و رسانه را بررسی کنید.
پس از Restart Worker، بررسی کنید وضعیت pending و شناسه‌های خبر حفظ شده‌اند.
ربات ویندوزی را دیگر همزمان اجرا نکنید.

محدودیت: این بسته از نظر ساختار و Syntax به‌صورت آفلاین بررسی شده؛ اتصال واقعی به Hostless، Telegram و Groq در این محیط اجرا نشده است.
