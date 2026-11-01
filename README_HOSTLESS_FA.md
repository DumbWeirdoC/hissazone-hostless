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

## 8. تاریخچه V32.6 — چیدمان قدیمی پیش‌نویس‌ها (جایگزین‌شده در V32.7)

این نسخه برای **همان Hostless + PostgreSQL + StringSession** نوشته شده است و نیازی به ساخت دیتابیس جدید یا انتقال دوبارهٔ تاریخچه ندارد. جداول/ستون‌های تازه در اولین اجرا به‌صورت افزایشی اضافه می‌شوند.

### رفتار پیش‌نویس‌های دوگانه

اگر از Groq متن قابل‌نمایش ولی ردشده برگشته باشد، ترتیب ارسال به گروه تأیید:

1. پیام مستقل `🤖 نسخه AI | پیش‌نویس #ID` (فقط عنوان مقایسه)
2. پیام عادی خبر AI با قالب استاندارد `#خبر | ...`، متن، منبع و امضای HissAZone و دکمه‌های مستقل Publish/Edit/Reject
3. پیام مستقل `📝 نسخه اصلی | پیش‌نویس #ID` (فقط عنوان مقایسه)
4. پیام عادی خبر اصلیِ پاک‌سازی‌شده با قالب استاندارد و دکمه‌های مستقل

**هیچ‌کدام از عنوان‌ها یا علت رد به داخل متن خبری/کپشن انتشار اضافه نمی‌شود.** هنگام Publish یا Reject دکمه‌ها از دو پیش‌نمایش برداشته می‌شوند و نتیجه در یک پیام مستقل در گروه اعلام می‌شود. در صورت ویرایش، خود متن ویرایش‌شده به‌تنهایی جایگزین متن قبلی می‌شود. اگر AI اصلاً متنی ارائه نکرده باشد، فقط خبر اصلی ارسال می‌شود. اگر خروجی ناقص باشد، Publish نسخه AI قبل از ویرایش دستی اجازه ندارد.

دکمه‌های هر دو نسخه همچنان همان عکس/ویدیوی ذخیره‌شده در `media_json` را استفاده می‌کنند؛ هر بار تنها یک نسخه قابل انتشار است.

### سهمیه و کلید Groq

طبق سیاست رسمی Groq، چرخش میان حساب‌های رایگان مختلف برای عبور از سقف مصرف ممنوع است. در این نسخه **هیچ کلیدی به‌صورت خودکار جایگزین کلید دیگری نمی‌شود**. تنها `GROQ_API_KEY` معتبر خودت را در Secrets Hostless نگه دار. در پاسخ 429، Worker تا زمان `Retry-After` (در صورت ارائه) و حداقل زمان configured pause، تماس تازه با AI را متوقف می‌کند؛ زمان توقف در PostgreSQL ذخیره می‌شود و پس از Restart از دست نمی‌رود. خبرهای جدید تا زمان رفع محدودیت با متن اصلی در گروه بررسی نمایش داده می‌شوند.

برای افزایش سقف قانونی مصرف، از حساب Groq خود درخواست افزایش quota یا پلن مناسب بده؛ یا از ارائه‌دهنده مجاز دیگری در چارچوب سهمیه‌اش استفاده کن.

### مراحل به‌روزرسانی Hostless فعال

1. از دیتابیس PostgreSQL بکاپ تهیه کن و مطمئن شو Worker فقط یک Replica دارد.
2. تمام محتوای همین ZIP را روی Repository **خصوصی** `hissazone-hostless` جایگزین و GitHub Commit/Push کن. هیچ `.env`، کلید API، یا Session تلگرام را در GitHub قرار نده.
3. در Hostless > Workers > `hissazone-worker` یک Redeploy از شاخه `main` انجام بده. Command همچنان `python main.py` است.
4. متغیرهای Environment و DATABASE_URL قبلی را حفظ کن. افزودن چهار کلید Groq لازم نیست. `GROQ_FAILURE_PAUSE_SECONDS=300` و `GROQ_QUOTA_RETRY_SECONDS=300` اختیاری‌اند.
5. بعد از `Ready. Review=...` یک خبر آزمایشی و چنددقیقه بعد Restart را تست کن. تصویر/ویدیو و هر دو گزینه انتشار را **جداگانه** آزمایش کن.
6. برای تست آفلاین: `python -m unittest test_v326_review_layout -v`.

**نکته:** ۹ تست آفلاین این نسخه موفق شدند، ولی اجرای واقعی روی Hostless، Groq و Telegram در این محیط انجام نشده. پیش‌نمایش‌های *قبلاً ارسال‌شده* در تلگرام ممکن است تا زمان ویرایش/تغییر وضعیت همچنان متن قبلی خود را نمایش دهند؛ این اصلاح برای خبرهای جدید است.


## 9. به‌روزرسانی V32.7 — هیچ برچسب نسخه‌ای در گروه بررسی

در نسخه V32.7 پیام‌های معرفی `🤖 نسخه AI` و `📝 نسخه اصلی` **اصلاً ارسال نمی‌شوند**.
اگر دو متن موجود باشد، فقط دو پیام خبری کامل با `#خبر | ...`، منبع و امضای کانال ارسال می‌شوند؛
اول پیام AI، بعد پیام متن اصلی. هر کدام دکمه‌های مستقل Publish/Edit/Reject دارد.
در صورت نبود AI، فقط یک پیش‌نویس فرستاده می‌شود.
متن‌های قدیمی‌ای که در دیتابیس با عنوان نسخه ذخیره شده بودند هنگام نمایش/انتشار پاک‌سازی می‌شوند.
این تغییر محتوای پیام‌های قبلاً ارسال‌شده در تلگرام را از راه دور پاک نمی‌کند.

برای استقرار، فایل‌های این بسته را به جای نسخه قبلی در GitHub خصوصی آپلود و Worker را Redeploy کنید.
محیط، PostgreSQL، Session و کلیدهای API بدون تغییر باقی می‌مانند.
تست: `python -m unittest test_v326_review_layout -v`.


## V32.8 — پاک‌سازی پیام‌های قدیمی تلگرام

در V32.8 فقط پیام خبری بدون برچسب نسخه یا دلیل رد به گروه بررسی ارسال می‌شود.
هنگام شروع Worker، حداکثر ۱۰۰ پیش‌نویس ثبت‌شده در PostgreSQL که شناسه پیام قبلی
در تلگرام دارند، در **همان پیام** ویرایش می‌شوند. پیام معرفی جداگانه V32.6،
اگر شناسه‌اش ذخیره شده باشد، حذف می‌شود. هر پیش‌نویس فقط یک‌بار اصلاح می‌شود.
برای تغییر تعداد می‌توان `REVIEW_REPAIR_LIMIT=100` تنظیم کرد (حداکثر ۲۵۰).
اگر شناسه پیام قدیمی در دیتابیس نباشد، امکان پیدا کردن و ویرایش خودکار آن وجود ندارد.

در Hostless پس از Commit، Logs باید عبارت زیر را نشان بدهد:
`HISSAZONE V32.8 CLEAN_PREVIEWS active`
اگر چنین عبارتی نیست، Deploy جدید اجرا نشده یا Branch/Repository/Start Command اشتباه است.
**فقط فایل‌های عمومی را به GitHub بفرست؛ .env و Sessionها و فایل DB را آپلود نکن.**
