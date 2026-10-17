# طراحی حافظهٔ پاندرابات با mem0 (Tutor Memory)

## هدف

حافظهٔ فعلی پاندرابات فقط «۸ پیام آخر همین گفتگو» است
(`TutorService._history_for`). در گفتگوی بلند، صورت مسئله و موضوعی که اول چت
گفته شده از پنجره بیرون می‌افتد و هم intent router و هم جواب آن را گم می‌کنند.

این طراحی حافظه را به **mem0** (متن‌باز، self-host، داخل همان پروسهٔ backend)
می‌سپارد، پشت یک interface که بعداً **Memobase** بدون دست‌زدن به بقیهٔ کد
جایگزینش شود.

### تصمیم‌های کاربر

- حافظه **فقط از mem0** می‌آید — پیام‌های اخیر هم داخل mem0 نگه داشته می‌شوند.
- دامنهٔ حافظه **هر گفتگو (session) جداست**؛ چیزی بین گفتگوها منتقل نمی‌شود.
- mem0 الان، Memobase بعداً.

### خارج از محدوده

- حافظهٔ بین‌گفتگویی / پروفایل دانش‌آموز (کار Memobase در آینده).
- استفاده از دادهٔ `mastery` یادگیری تطبیقی.
- تغییر رابط کاربری.

### معیار موفقیت

- در گفتگوی بیش از ۲۰ پیام، پاندرابات صورت مسئله/موضوع ابتدای چت را به یاد دارد.
- دکمه‌های «ساده‌تر توضیح بده» / «یک مثال حل کنیم» / «یک تمرین مشابه» دقیقاً مثل
  قبل جواب قبلی را می‌بینند.
- در گفتگوهای کوتاه هیچ تأخیر اضافه‌ای قبل از جواب نیست.

## معماری

```
backend/app/services/tutor_memory/
  __init__.py   get_tutor_memory(repo) — انتخاب با TUTOR_MEMORY
  base.py       TutorMemory (Protocol) + Turn
  legacy.py     LegacyMemory — رفتار فعلی از tutor_messages
  mem0_store.py Mem0Memory — adapter مربوط به mem0
ai/rag/mem0_adapters.py   LLM و embedder سفارشی mem0 روی ai/rag/clients.py
```

### interface

| متد | قرارداد |
|---|---|
| `recent(session_id, n) -> list[dict]` | n پیام آخر، قدیمی به جدید، به شکل `{"role": "user"\|"assistant", "content": str}` |
| `recall(session_id, query, window) -> list[str]` | واقعیت‌های مرتبط از بخش‌های قدیمی‌تر از `window` پیام آخر همین گفتگو؛ ممکن است خالی باشد |
| `remember(session_id, role, text)` | یک پیام را ثبت می‌کند. **همزمان** — پیش از برگشتن جواب |
| `extract(session_id, user_text, ai_text)` | استخراج واقعیت از یک رفت‌وبرگشت، **در پس‌زمینه** |
| `forget_session(session_id)` | پاک کردن کل حافظهٔ گفتگو |

هیچ متدی به کاربر خطا نشان نمی‌دهد (بخش «خطا»).

### `LegacyMemory`

- `recent` = همان `_history_for` فعلی (از `tutor_messages`).
- `recall` = `[]`؛ `remember` / `extract` / `forget_session` = no-op (جدول
  `tutor_messages` خودش منبع است).

### `Mem0Memory`

- **دو collection جدا** در Chroma (`tutor_turns` و `tutor_facts`)، هر کدام یک
  نمونهٔ `mem0.Memory`، هر دو با `run_id=session_id`.
  - چرا جدا: اگر با `agent_id` جدا کنیم، mem0 پرامپت استخراج را به حالت
    «واقعیت‌های دستیار» می‌برد. و `get_all` روی collection مشترک مجبور است
    واقعیت‌ها را هم بخواند.
- **پیام خام** (`remember`): `turns.add([{"role", "content"}], run_id=sid,
  infer=False, metadata={"seq": time.time_ns()})`. هزینه: یک embedding.
- **`recent`**: `turns.get_all(filters={"run_id": sid}, top_k=10000)`، مرتب
  بر اساس `metadata.seq`، n تای آخر. `get_all` در mem0 ترتیب ندارد و پیش‌فرض ۲۰
  ردیف است — پس مرتب‌سازی با ماست.
- **انتقال گفتگوی قدیمی**: اگر mem0 برای این session هیچ پیامی ندارد ولی
  `tutor_messages` دارد، n پیام آخر دیتابیس یک‌بار با `seq` برابر `created_at`
  به mem0 منتقل می‌شود.
- **عقب‌ماندن mem0**: اگر آخرین پیام mem0 با آخرین ردیف دیتابیس یکی نیست (یک
  `remember` شکست خورده)، همان نوبت از دیتابیس خوانده می‌شود — دکمهٔ پیگیری هرگز
  جواب کهنه نمی‌بیند. گفتگوی بدون ردیف در دیتابیس (حذف‌شده) همیشه خالی است.
- **`recall`**: فقط وقتی تعداد پیام‌های گفتگو بیشتر از n است (در چت کوتاه همه‌چیز
  در `recent` هست). `facts.search(query, filters={"run_id": sid}, top_k=5)`.
- **`extract`**: `facts.add([user, assistant], run_id=sid, infer=True)` در یک
  `ThreadPoolExecutor(max_workers=1)` — ترتیب حفظ می‌شود، هم‌زمانی/هزینه محدود
  می‌ماند و به `BackgroundTasks` هر مسیر وابسته نیست.
- **`custom_instructions` فارسی** برای استخراج: صورت مسئله و عددهایش، موضوع/فصل
  در حال بحث، اشتباه مفهومی دانش‌آموز، سبک توضیحی که خواسته. واقعیت‌ها به فارسی.
- **`forget_session`**: `delete_all(run_id=sid)` روی هر دو collection.

### adapterهای mem0 (`ai/rag/mem0_adapters.py`)

- **LLM**: کلاس `ClientsLLM(LLMBase)` که `generate_response` را با
  `clients.chat(..., temperature=0)` جواب می‌دهد؛ ثبت با
  `LlmFactory.register_provider("pandra_clients", ...)`. قانون «هر تماس AI از
  `clients.py`» و رفع SSE gateway حفظ می‌شود.
- **Embedder**: کلاس `ClientsEmbedder(EmbeddingBase)` با `embed` و `embed_batch`
  روی `clients.embed_texts`. `EmbedderFactory` هوک ثبت ندارد، پس بعد از ساخت
  `Memory` جایگزین `memory.embedding_model` می‌شود (config اولیه یک provider
  بی‌خطر است). `embedding_model_dims=1024` (BGE-M3).
- **محیط** پیش از import mem0: `MEM0_TELEMETRY=False` (PostHog از ایران در
  دسترس نیست)، `MEM0_DIR=ai/output/mem0`. history DB و Chroma هم زیر
  `ai/output/mem0/` (روی volume ماندگار).
- spaCy نصب نمی‌شود؛ mem0 بدون آن به‌درستی fallback می‌کند (مدل انگلیسی‌اش برای
  فارسی بی‌فایده است).

### وابستگی‌ها

- `mem0ai==2.0.5` — آخرین نسخه‌ای که با `chromadb==1.4.1` (`posthog<6`) جور است.
  `mem0ai 2.2.1` به `posthog>=7.14` نیاز دارد و نصب نمی‌شود.
- `httpx` از `0.27.2` به `0.28.1` (حداقل لازم mem0).

## جریان یک پیام

`TutorService` به‌جای `_history_for` از `self.memory` استفاده می‌کند:

1. `history = memory.recent(sid, MAX_HISTORY_TURNS)` — برای router و جواب.
2. `notes = memory.recall(sid, clean)` — فقط چت بلند.
3. `notes` (اگر خالی نیست) به system prompt سه جا اضافه می‌شود: `classify`
   (فیلد `earlier_notes` در payload)، `_answer_msgs`، `_direct_msgs` — با پارامتر
   اختیاری `notes`. وقتی خالی است هیچ kwarg اضافه‌ای پاس نمی‌شود.
4. بعد از ذخیرهٔ ردیف‌ها در دیتابیس، helper واحد `_remember_pair(sid, user_text,
   ai_text)`: دو `remember` همزمان + یک `extract` در پس‌زمینه — در متن، stream
   (پیش از رویداد `done`)، عکس و جواب کوییز. در مسیر خوانش عکس، پیام دانش‌آموز
   (کپشن یا اصلاحیه) همان لحظهٔ ذخیره `remember` می‌شود و `_answer_from_reading`
   فقط جواب را اضافه می‌کند، تا هیچ پیامی دو بار ثبت نشود.
5. `delete_session` → `memory.forget_session`.

کوییز (`_pending_quiz`) و خوانش عکس (`_pending_reading`) و `_latest_evidence` /
`_latest_topic` همچنان مستقیم از دیتابیس — این‌ها وضعیت‌اند، نه حافظه.

### هزینهٔ سرعت

| مرحله | چت کوتاه | چت بلند |
|---|---|---|
| قبل از جواب | ~۰ (خواندن محلی Chroma) | + یک embedding |
| بعد از جواب | دو embedding (پس از نمایش جواب در stream) | همان |
| پس‌زمینه | ۱ تماس LLM + چند embedding برای هر پیام | همان |

## خطا

| متد | در صورت خطای mem0 |
|---|---|
| `recent` | fallback به `LegacyMemory.recent` |
| `recall` | `[]` |
| `remember` / `extract` | فقط log؛ پیام در دیتابیس هست |
| `forget_session` | log؛ حذف گفتگو انجام می‌شود |

ساخت نمونهٔ `Memory` (import یا config خراب) هم خطا محسوب می‌شود: کل adapter
به‌طور خودکار رفتار legacy را می‌گیرد و یک بار warning می‌نویسد.

## تست

- contract test مشترک روی `LegacyMemory` و `Mem0Memory` (mem0 واقعی + Chroma
  موقت + LLM/embedder جعلی، بدون شبکه). adapter آیندهٔ Memobase باید همین را پاس کند.
- ترتیب `recent` با `seq`؛ انتقال گفتگوی قدیمی؛ `recall` فقط در چت بلند؛
  fallback در خطا؛ `forget_session`.
- سرویس: دکمهٔ پیگیری بلافاصله بعد از جواب، جواب قبلی را در history می‌بیند
  (`TUTOR_MEMORY=mem0`)؛ `notes` به prompt می‌رسد؛ حذف گفتگو حافظه را پاک می‌کند.
- کل suite موجود با پیش‌فرض `legacy` بدون تغییر سبز.

## راه‌اندازی

1. merge با `TUTOR_MEMORY=legacy` (پیش‌فرض) — رفتار تغییر نمی‌کند.
2. build روی سرور (نصب `mem0ai==2.0.5`، `httpx==0.28.1`) و اجرای تست‌ها.
3. اسکریپت ارزیابی `backend/scripts/eval_tutor_memory.py`: چند گفتگوی واقعی بلند
   را replay می‌کند و واقعیت‌های استخراج‌شده + history هر نوبت را چاپ می‌کند.
4. `TUTOR_MEMORY=mem0`. برگشت = همین env.

### زیر نظر داشتن بعد از روشن کردن

- **بار gateway**: هر پیام یک تماس LLM استخراج اضافه دارد (یک worker، صف بی‌سقف).
  در ساعت شلوغ ممکن است ۴۲۹ برای جواب‌های زنده بیشتر شود یا واقعیت‌ها با تأخیر
  برسند. اگر دیده شد: استخراج را فقط برای گفتگوهای بلندتر از پنجره روشن کنید.
- **embedding همزمان**: `remember` / `recall` فقط یک تلاش با سقف
  `MEM0_EMBED_TIMEOUT` (پیش‌فرض ۸ ثانیه) دارند؛ اگر سرویس embedding کند شد،
  همان نوبت از دیتابیس خوانده می‌شود.
- **حذف گفتگو**: `forget_session` علاوه بر Chroma جدول‌های `messages` و
  `history` در SQLite خود mem0 را هم پاک می‌کند (mem0 خودش متن را آنجا نگه
  می‌دارد)، در صف همان worker و پس از استخراج‌های در انتظار.
