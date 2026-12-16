# HissAZone Hostless V33.1 — PostgreSQL connection recovery

این نسخه روی V33.0 ساخته شده و فقط مشکل بسته‌شدن اتصال PostgreSQL را برطرف می‌کند.

## نصب روی GitHub / Hostless

۱. قبل از هر کاری در Hostless وارد Databases شوید و مطمئن شوید دیتابیس `Running` و `Healthy` است. اگر نیست، مشکل دیتابیس را از پنل حل کنید.
۲. از دیتابیس بکاپ بگیرید.
۳. به‌خاطر سابقه‌ی AuthKeyDuplicatedError، Worker قدیمی را کاملاً Stop/Pause کنید و منتظر بمانید هیچ Instance فعالی از آن باقی نماند. Pause باید واقعاً پروسه را متوقف کند، نه فقط Auto Deploy را.
۴. دو فایل `pg_store.py` و `main.py` را از ZIP کوچک در ریشه‌ی ریپازیتوری خصوصی GitHub آپلود و Replace کنید. یک فایل `test_v331_db_reconnect.py` برای آزمایش اختیاری نیز همراه آن است.
۵. Commit کنید و پس از اطمینان از توقف Instance قبلی، یک Deploy/Start جدید انجام دهید. هم‌زمان چند Instance با یک `READER_SESSION` اجرا نکنید.
۶. در Logs دنبال این عبارت بگردید:
   `HISSAZONE V33.1 DB_RECONNECT ready; PostgreSQL connected`
۷. اگر دیتابیس حین کار قطع و سپس وصل شود:
   `PostgreSQL connection dropped; attempting one reconnect`
   `HISSAZONE V33.1: PostgreSQL connection restored`

## تنظیمات

هیچ تغییری در `DATABASE_URL`، `READER_SESSION`، `PUBLISHER_SESSION` و Groq لازم نیست.
متغیر اختیاری: `DB_RECONNECT_SECONDS=10` (پیش‌فرض ۱۰ ثانیه؛ لازم نیست اضافه کنید).

## منطق

- در قطع اتصال، یک بار اتصال جدید ساخته می‌شود و عملیات تک‌عبارتی امن Store تکرار می‌شود.
- تراکنش `reset_to_current` به جای قطع‌کردن تراکنش وسط کار، کاملاً از ابتدا تکرار می‌شود.
- در زمان قطعی کامل دیتابیس، هر دو حلقه Polling و Worker با فاصله‌ی حداقل ۱۰ ثانیه صبر می‌کنند و خطا در لاگ حداکثر تقریباً هر دقیقه ثبت می‌شود.
- در شروع، اگر دیتابیس موقتاً در دسترس نباشد، قبل از ورود به تلگرام هر ۱۵ ثانیه دوباره تلاش می‌شود.
- اگر دیتابیس خاموش، بدون فضای کافی، یا ناسالم باشد، این تغییر آن را تعمیر نمی‌کند؛ باید وضعیت Hostless و منابع دیتابیس بررسی شود.
- اگر قطع اتصال دقیقاً هنگام انتشار چندبخشی در تلگرام رخ دهد، پیش از تکرار Publish کانال مقصد را بررسی کنید تا ارسال دوباره اتفاق نیفتد.

## آزمون محلی

`py -m unittest -v test_v331_db_reconnect`

۵۰ تست آفلاین شامل ۳۸ تست قدیمی و ۱۲ تست جدید پاس شده‌اند (عدد نهایی را از خروجی تست بخوانید). تست واقعی روی Hostless و PostgreSQL انجام نشده است.
