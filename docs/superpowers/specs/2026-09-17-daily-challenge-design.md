# طراحی چالش روزانه (Daily Challenge)

## هدف

یک چالش سه‌سؤالی روزانه به هر کاربر بدهیم که با تکمیل آن (صرف پاسخ دادن، نه درست بودن) ۴۰ امتیاز (XP) بگیرد. هدف محصولی: مرور سریع محتوای اخیر + بازگشت روزانه کاربر. این مرحله فقط بک‌اند را پوشش می‌دهد؛ فرانت خارج از محدوده است.

## مدل داده

جدول جدید `daily_challenges`، مستقل از جدول‌های سیستم XP موجود:

- `id` (uuid، کلید اصلی)
- `user_id` (FK به `users.id`)
- `challenge_date` (Date؛ روز محلی کاربر بر پایه `XP_TIMEZONE`، همان قرارداد `ProgressService`)
- `items` (JSON، آرایه‌ای دقیقاً به طول ۳): هر عضو `{roadmapId, nodeId, questionIndex, source}` که `source` یکی از `"recent"` یا `"weak_topic"` است
- `answers` (JSON، شیء با کلید موقعیت `"0"|"1"|"2"`): هر مقدار `{selectedIndex, correct, answeredAt}`؛ فقط برای سؤال‌هایی که پاسخ داده شده‌اند پر می‌شود
- `completed_at` (nullable datetime؛ زمانی که هر سه سؤال پاسخ داده شدند)
- `created_at`

`UniqueConstraint(user_id, challenge_date)` تضمین می‌کند اجرای دوباره‌ی job تولید، رکورد تکراری نسازد.

`correct_index` هرگز در `items` یا در پاسخ API ذخیره/برگردانده نمی‌شود؛ صحت پاسخ همیشه لحظه‌ی ثبت، سمت سرور از روی `RoadmapItemQuiz.questions` محاسبه می‌شود — همان الگوی امنیتی `LearningRewardService.submit_quiz_answer`.

## الگوریتم تولید (زمان اجرای job روزانه، نه lazy)

برای هر کاربر، به ترتیب:

1. **دو سؤال «اخیر»**: از میان رویدادهای `lesson_completed` کاربر در `xp_events` (نزولی بر اساس `created_at`)، دو نود متمایز که کوییز فعال (`RoadmapItemQuiz` با حداقل یک سؤال) دارند انتخاب می‌شوند. از هر نود یک سؤال، با seed تعیین‌پذیر (`user_id + challenge_date`) تا اجرای مجدد تولید برای همان روز، نتیجه‌ی یکسان بدهد.
2. **یک سؤال «هوشمند»**: از `quiz_answer_attempts`، آخرین رکورد `is_correct=False` که پس از آن هیچ پاسخ درستی برای همان `(node_id, question_index)` ثبت نشده باشد (یعنی هنوز اصلاح نشده). اگر چنین موردی نبود، جای این سؤال با یک نود سوم از همان استخر «اخیر» پر می‌شود (پس آن روز چالش کاربر می‌شود ۳ سؤال اخیر به‌جای ۲+۱).
3. اگر حتی با این جایگزینی هم به ۳ سؤال متمایز نرسیم (کاربر خیلی تازه‌کار)، هیچ رکوردی برای آن کاربر در آن روز ساخته نمی‌شود — نه خطا، فقط صرف‌نظر.

منطق «سؤال هوشمند» به شکل یک متد باریک و فقط-خواندنی به `ProgressRepository` اضافه می‌شود (چون همان‌جا صاحب جدول `quiz_answer_attempts` است)؛ ترکیب دو استخر (اخیر + هوشمند) در `DailyChallengeService` انجام می‌شود، نه در ریپازیتوری‌ها.

## پاداش و یکپارچگی با سیستم XP موجود

تکمیل چالش (هر سه سؤال پاسخ داده شده‌اند، فارغ از درست/غلط بودن) یک‌بار `ProgressService.award()` را با:

- `event_type="daily_challenge_completed"` (مقدار ۴۰ که از پیش در `xp_config.XP_VALUES` رزرو شده، بدون تغییر)
- `idempotency_key=f"daily_challenge:{challenge.id}:completed"`

صدا می‌زند. این یعنی سقف روزانه‌ی ۱۵۰ XP (`XP_DAILY_CAP`) و منطق streak به‌طور خودکار و بدون کد اضافه اعمال می‌شوند، چون از همان مسیر عبور می‌کند. هر پاسخِ تک‌سؤالی همچنین در `quiz_answer_attempts` ثبت می‌شود (با فراخوانی همان متد موجود `ProgressRepository.add_quiz_attempt`) تا آمار دقت، نشان‌ها، و انتخاب سؤال هوشمندِ روزهای بعد هم‌سو با بقیه‌ی سیستم بمانند. «کوین» مفهوم جداگانه‌ای نیست — طبق تصمیم قبلی، صرفاً برچسب نمایشی روی همان XP است و در بک‌اند چیزی برایش اضافه نمی‌شود.

## سطح API

ماژول کاملاً مجزا، بدون تغییر فایل‌های موجود سیستم XP:

- `backend/app/models/daily_challenge.py`
- `backend/app/repositories/daily_challenge_repository.py`
- `backend/app/services/daily_challenge_service.py`
- `backend/app/schemas/daily_challenge.py`
- `backend/app/api/routes/daily_challenge.py`

Endpointها:

- `GET /api/daily-challenge` (احراز هویت‌شده) — چالش امروز کاربر را برمی‌گرداند: هر سؤال شامل متن و گزینه‌ها (بدون `correct_index`)، و برای موقعیت‌های پاسخ‌داده‌شده `correct`/`selectedIndex`. اگر رکوردی برای امروز وجود نداشته باشد (job هنوز نساخته یا کاربر واجد شرایط نبوده)، `{"available": false}` برمی‌گردد — این endpoint خودش هرگز تولید نمی‌کند (تصمیم: batch، نه lazy).
- `POST /api/daily-challenge/{id}/answers` بدنه `{position, selectedIndex}` — مالکیت رکورد را در برابر کاربر جاری چک می‌کند، صحت را سرور-محور می‌سنجد، در `answers[position]` ذخیره می‌کند. وقتی با این پاسخ هر سه موقعیت پر شدند، `completed_at` ست و award صدا زده می‌شود؛ پاسخ شامل `correct`, `correctIndex` (بعد از پاسخ)، `explanation` در صورت وجود، و در صورت تکمیل‌شدن، `awards: [...]` (دقیقاً هم‌شکل خروجی `LearningRewardService`، تا فرانت بتواند از همان `applyAward` موجود استفاده کند).
- `POST /internal/daily-challenge/generate` — تولید batch برای همه‌ی کاربران برای روز محلی جاری. پشت هدر `X-Internal-Token` که در برابر تنظیم جدید `DAILY_CHALLENGE_INTERNAL_TOKEN` بررسی می‌شود (بدون این هدر یا با مقدار غلط، ۴۰۳). این endpoint را یک cron خارجی (crontab سرور یا معادل آن) هر روز یک‌بار صدا می‌زند؛ ساخت خودِ cron خارج از محدوده‌ی این تغییر است. پاسخش خلاصه‌ای از تعداد ساخته‌شده/رد‌شده برای لاگ برمی‌گرداند.

## فعال‌سازی

پرچم موجود و فعلاً بلااستفاده‌ی `XP_ENABLE_DAILY_CHALLENGE` واقعاً وصل می‌شود. وقتی `False` است:

- دو route کاربرمحور (`GET /api/daily-challenge` و `POST .../answers`) ۴۰۴ می‌دهند — همان الگوی `ADAPTIVE_LEARNING_ENABLED`.
- `POST /internal/daily-challenge/generate` همچنان با هدر معتبر پاسخ می‌دهد اما کاری انجام نمی‌دهد (no-op، خلاصه‌ی صفر رکورد ساخته‌شده برمی‌گرداند) — یعنی کلید خاموش/روشن واقعاً کل قابلیت را کنترل می‌کند، نه فقط نمایش آن.

## خارج از محدوده‌ی این تغییر

- هیچ کامپوننت یا صفحه‌ی فرانت‌اندی ساخته نمی‌شود.
- ساخت خودِ زیرساخت cron (crontab سرور، سرویس جدید در `docker-compose`، یا معادل) بخشی از این تغییر نیست؛ فقط endpoint داخلی که چنین چیزی می‌تواند صدایش بزند ساخته می‌شود.
- بج‌ها (`UserBadge`/`evaluate_badges`) و `daily_streak_bonus` دست‌نخورده باقی می‌مانند؛ این تغییر فقط `daily_challenge_completed` را وصل می‌کند.
