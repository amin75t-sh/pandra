from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


OUT = Path(__file__).with_name("internal-km-business-case-fa.pdf")
W, H = A4
REG = "ArialUnicode"
BOLD = "ArialBold"
pdfmetrics.registerFont(TTFont(REG, "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"))
pdfmetrics.registerFont(TTFont(BOLD, "/System/Library/Fonts/Supplemental/Arial Bold.ttf"))

C = {
    "deep": HexColor("#143A34"), "accent": HexColor("#4D8678"),
    "accent2": HexColor("#72A194"), "pale": HexColor("#EEF4F2"),
    "soft": HexColor("#DCE8E4"), "ink": HexColor("#232B2A"),
    "muted": HexColor("#5C6765"), "faint": HexColor("#8A9492"),
    "white": HexColor("#FFFFFF"), "bg": HexColor("#F7F9F8"),
    "gold": HexColor("#DBB105"), "gold_pale": HexColor("#FFF7D1"),
    "red": HexColor("#B83F48"), "red_pale": HexColor("#FBEAEC"),
    "line": HexColor("#D6E3DF"), "blue_pale": HexColor("#EAF1F8"),
}


def fa(text):
    return get_display(arabic_reshaper.reshape(text))


def wrap(text, width, font, size):
    result = []
    for para in text.split("\n"):
        if not para:
            result.append("")
            continue
        line = ""
        for word in para.split():
            candidate = word if not line else f"{line} {word}"
            if pdfmetrics.stringWidth(fa(candidate), font, size) <= width:
                line = candidate
            else:
                if line:
                    result.append(line)
                line = word
        if line:
            result.append(line)
    return result


def rtl(c, text, right, top, width, size=10, leading=None, color=None, font=REG, max_lines=None):
    leading = leading or size * 1.55
    lines = wrap(text, width, font, size)
    if max_lines:
        lines = lines[:max_lines]
    c.setFillColor(color or C["ink"])
    c.setFont(font, size)
    y = top
    for line in lines:
        c.drawRightString(right, y, fa(line))
        y -= leading
    return y


def ltr(c, text, left, top, width, size=6.5, leading=None, color=None):
    leading = leading or size * 1.35
    c.setFillColor(color or C["muted"])
    c.setFont("Courier", size)
    y = top
    current = ""
    for token in text.replace("/", " /").split():
        candidate = token if not current else f"{current} {token}"
        if pdfmetrics.stringWidth(candidate, "Courier", size) <= width:
            current = candidate
        else:
            c.drawString(left, y, current)
            y -= leading
            current = token
    if current:
        c.drawString(left, y, current)
        y -= leading
    return y


def box(c, x, y, w, h, fill, stroke=None, radius=10):
    c.setFillColor(fill)
    c.setStrokeColor(stroke or fill)
    c.setLineWidth(0.8)
    c.roundRect(x, y, w, h, radius, fill=1, stroke=1)


def circle(c, x, y, r, label, fill, color=None, size=9):
    c.setFillColor(fill)
    c.circle(x, y, r, fill=1, stroke=0)
    c.setFillColor(color or C["white"])
    c.setFont(BOLD, size)
    c.drawCentredString(x, y - size * .33, fa(label))


def pill(c, text, x, y, w, fill=None, color=None):
    box(c, x, y, w, 22, fill or C["pale"], fill or C["pale"], 11)
    rtl(c, text, x + w - 10, y + 14.2, w - 20, 8.5, color=color or C["deep"], font=BOLD)


def base(c, page, section):
    c.setFillColor(C["bg"])
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setStrokeColor(C["line"])
    c.line(38, 28, W - 38, 28)
    rtl(c, section, W - 38, 17, 260, 7.2, color=C["faint"])
    c.setFont("Helvetica", 7.5)
    c.drawString(38, 17, str(page))


def title(c, heading, section, page):
    base(c, page, section)
    rtl(c, section, W - 42, H - 44, 250, 8.5, color=C["accent"], font=BOLD)
    rtl(c, heading, W - 42, H - 72, W - 84, 20, color=C["deep"], font=BOLD)


def bullet(c, text, right, top, width, size=9, dot=None, color=None):
    circle(c, right - 4, top - 3, 2.5, "", dot or C["accent"])
    return rtl(c, text, right - 14, top, width - 14, size, color=color)


def evidence(c, tag, heading, path, lines, x, y, w):
    box(c, x, y, w, 57, C["white"], C["line"], 8)
    box(c, x + 9, y + 34, 28, 14, C["deep"], C["deep"], 7)
    c.setFillColor(C["white"])
    c.setFont("Helvetica-Bold", 6.8)
    c.drawCentredString(x + 23, y + 38.4, tag)
    rtl(c, heading, x + w - 10, y + 43, w - 58, 8.5, color=C["deep"], font=BOLD)
    ltr(c, path, x + 10, y + 23, w - 20, 6.1)
    c.setFillColor(C["faint"])
    c.setFont("Helvetica", 6.3)
    c.drawString(x + 10, y + 7, f"lines {lines}")


def cover(c):
    c.setFillColor(C["deep"])
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(HexColor("#1C4B43"))
    c.circle(90, H - 120, 118, fill=1, stroke=0)
    c.setFillColor(C["gold"])
    c.circle(75, 95, 66, fill=1, stroke=0)
    c.setStrokeColor(C["accent2"])
    c.setLineWidth(2)
    c.line(92, H - 130, 180, H - 204)
    c.line(92, H - 130, 65, H - 238)
    circle(c, 92, H - 130, 27, "داده", C["accent"])
    circle(c, 180, H - 204, 31, "تصمیم", C["gold"], C["deep"])
    circle(c, 65, H - 238, 29, "عمل", C["accent2"])
    rtl(c, "پروندهٔ تصمیم برای سیستم مدیریت دانش داخلی همدرس",
        W - 48, H - 154, 340, 25, 37, C["white"], BOLD)
    rtl(c, "نسخهٔ مبتنی بر شواهد واقعی پروژه؛ با تمرکز بر مسیر داده، هزینهٔ قابل‌کاهش و محدودیت‌های فعلی",
        W - 48, H - 258, 360, 12.5, 20, C["soft"])
    pill(c, "پایلوت پیشنهادی: عملیات محصول، محتوا و مارکتینگ",
         W - 365, H - 355, 315, C["white"], C["deep"])
    box(c, 48, 86, W - 96, 132, HexColor("#1C4B43"), HexColor("#306056"), 12)
    rtl(c, "نتیجهٔ بررسی", W - 68, 191, W - 136, 11, color=C["gold"], font=BOLD)
    rtl(c, "پروژه دادهٔ عملیاتی ارزشمند دارد، اما دادهٔ مارکتینگ کامل ندارد. بنابراین ارزش فوری سیستم در کاهش زمان جست‌وجو، دوباره‌کاری، زمان تشخیص خطا و هزینهٔ کنترل محتواست. کاهش هزینهٔ جذب فقط پس از افزودن attribution قابل‌اثبات خواهد بود.",
        W - 68, 166, W - 136, 11.5, 19, C["white"])
    rtl(c, "تاریخ بررسی: ۱۴۰۵/۰۷/۰۳", W - 48, 49, 260, 8, color=C["accent2"])
    c.showPage()


def checklist(c):
    title(c, "چک‌لیست تحقیق و وضعیت شواهد", "روش بررسی", 2)
    items = [
        ("OK", "مدل‌های دادهٔ runtime بررسی شد", "Tutor، پیشرفت، پرداخت، مصرف، پوش و دسترسی ادمین"),
        ("OK", "دارایی‌های واقعی corpus شمارش شد", "۱۲٬۰۶۹ chunk، ۱۲٬۰۶۹ embedding و ۴۴۱ رکورد شکل"),
        ("OK", "منابع دانش پراکنده شمارش شد", "۳۹ spec/plan تاریخ‌دار، ۸ issue چت و گزارش ۲۱ مشکل باز"),
        ("OK", "مسیر دادهٔ مارکتینگ جست‌وجو شد", "push log وجود دارد؛ UTM، open، click و attribution وجود ندارد"),
        ("OK", "حریم خصوصی و دسترسی بررسی شد", "RBAC برای هویت، مالی، محتوای یادگیرنده و اسناد خصوصی"),
        ("OK", "مسئله‌ها به هزینه و شاخص وصل شدند", "زمان جست‌وجو، دوباره‌کاری، MTTR، QA محتوا و پشتیبانی"),
        ("!", "آمار واقعی کاربران و درآمد در repo نیست", "مدل جدول‌ها وجود دارد اما فایل دیتابیس runtime در پروژه حاضر نیست"),
        ("!", "ROI عددی هنوز قابل محاسبه نیست", "ابتدا باید baseline زمان و حجم کار ثبت شود"),
    ]
    y = H - 122
    for status, heading, detail in items:
        fill = C["pale"] if status == "OK" else C["gold_pale"]
        box(c, 42, y - 48, W - 84, 56, fill, fill, 9)
        circle(c, W - 65, y - 20, 11, status,
               C["accent"] if status == "OK" else C["gold"],
               C["white"] if status == "OK" else C["deep"], 6.5 if status == "OK" else 10)
        rtl(c, heading, W - 88, y - 13, W - 150, 10.5, color=C["deep"], font=BOLD)
        rtl(c, detail, W - 88, y - 34, W - 150, 8.2, color=C["muted"])
        y -= 67
    box(c, 42, 65, W - 84, 58, C["deep"], C["deep"], 10)
    rtl(c, "قاعدهٔ سند: هر ادعا یا به فایل/مدل موجود وصل است، یا صریحاً با برچسب «نیازمند instrumentation» آمده است.",
        W - 60, 100, W - 120, 10, color=C["white"], font=BOLD)
    c.showPage()


def scope(c):
    title(c, "دقیقاً چه چیزی را می‌خواهیم مدیریت کنیم؟", "دامنه", 3)
    cards = [
        ("۱", "تصمیم و حقیقت جاری", "یک رجیستری برای تصمیم، دلیل، مالک، وضعیت و شاهد؛ تا spec قدیمی با رفتار جاری اشتباه نشود.", C["pale"]),
        ("۲", "کیفیت و رخداد Tutor", "پیوند سؤال بد، session/message، ریشهٔ خطا، نسخهٔ prompt/index، اصلاح و تست رگرسیون.", C["gold_pale"]),
        ("۳", "عملیات محتوای کتاب", "وضعیت chunk، فصل، نیاز تصویری، بازبینی، انتشار index و rollback در یک جریان قابل‌ردیابی.", C["blue_pale"]),
        ("۴", "حافظهٔ مارکتینگ", "پرسونا، پیام، کمپین، آزمایش، نتیجه و درس‌آموخته؛ با اتصال تدریجی به eventهای محصول.", C["red_pale"]),
    ]
    positions = [(42, 503), (303, 503), (42, 278), (303, 278)]
    for (num, heading, body, fill), (x, y) in zip(cards, positions):
        box(c, x, y, 250, 188, fill, fill, 13)
        circle(c, x + 213, y + 151, 17, num, C["deep"])
        rtl(c, heading, x + 198, y + 156, 174, 13, color=C["deep"], font=BOLD)
        rtl(c, body, x + 222, y + 112, 198, 9.4, 16, C["ink"])
    box(c, 42, 86, W - 84, 130, C["white"], C["line"], 11)
    rtl(c, "چه چیزی نیست؟", W - 60, 192, 210, 11, color=C["red"], font=BOLD)
    y = 166
    for item in [
        "جایگزین data warehouse، CRM، پنل ادمین یا issue tracker نیست.",
        "متن خام گفتگو و تصویر دانش‌آموز را برای همهٔ تیم‌ها قابل‌جست‌وجو نمی‌کند.",
        "بدون دادهٔ attribution ادعای کاهش CAC یا افزایش ROAS نمی‌کند.",
    ]:
        y = bullet(c, item, W - 64, y, W - 130, 8.8, C["red"]) - 7
    c.showPage()


def data_map(c):
    title(c, "داده الان از کجا می‌آید و کجا می‌رود؟", "نقشهٔ دادهٔ موجود", 4)
    groups = [
        ("رفتار یادگیری", "Tutor sessions/messages\nroadmaps، quiz، XP، focus", C["pale"]),
        ("درآمد و مصرف", "plans، subscriptions\npayments، usage counters", C["gold_pale"]),
        ("محتوا و RAG", "PDF → chunk → embedding\nfigure manifest → retrieval", C["blue_pale"]),
        ("عملیات سازمان", "specها، issueها، promptها\nadmin audit و push log", C["red_pale"]),
    ]
    y_positions = [628, 524, 420, 316]
    for (heading, body, fill), y in zip(groups, y_positions):
        box(c, 42, y, 180, 82, fill, fill, 10)
        rtl(c, heading, 204, y + 57, 140, 10.5, color=C["deep"], font=BOLD)
        rtl(c, body, 204, y + 35, 140, 7.8, 11.5, C["muted"])
        c.setStrokeColor(C["accent2"])
        c.setLineWidth(1.5)
        c.line(223, y + 41, 273, 471)
    box(c, 273, 361, 164, 220, C["deep"], C["deep"], 14)
    circle(c, 355, 545, 18, "KM", C["gold"], C["deep"], 8)
    rtl(c, "لایهٔ دانش داخلی", 414, 510, 118, 13, color=C["white"], font=BOLD)
    y = 474
    for item in ["مرجع معتبر", "مالک و دسترسی", "نسخه و تاریخ", "پیوند شاهد", "بازبینی و بازخورد"]:
        y = bullet(c, item, 414, y, 120, 8.7, C["gold"], C["white"]) - 7
    targets = [
        ("مارکتینگ", "پیام، کمپین، آزمایش", C["red_pale"]),
        ("محصول و QA", "مسئله، trace، ریشه", C["pale"]),
        ("محتوا", "بازبینی و انتشار index", C["blue_pale"]),
        ("پشتیبانی", "هویت، مالی، ارجاع فنی", C["gold_pale"]),
    ]
    for (heading, body, fill), y in zip(targets, y_positions):
        box(c, 487, y, 66, 82, fill, fill, 10)
        rtl(c, heading, 544, y + 57, 49, 8.2, color=C["deep"], font=BOLD)
        rtl(c, body, 544, y + 32, 49, 6.4, 9, C["muted"])
        c.setStrokeColor(C["accent2"])
        c.line(438, 471, 486, y + 41)
    box(c, 42, 84, W - 84, 167, C["white"], C["line"], 11)
    rtl(c, "اصل معماری", W - 60, 224, 190, 11, color=C["accent"], font=BOLD)
    notes = [
        "دادهٔ خام در منبع اصلی می‌ماند؛ سیستم دانش reference، metadata و خلاصهٔ تأییدشده نگه می‌دارد.",
        "محتوای یادگیرنده فقط با نقش QUALITY دیده می‌شود و خواندنش audit می‌شود.",
        "برای مارکتینگ، داده‌ها باید aggregate یا pseudonymous باشند؛ شماره تلفن و متن خام ورودی نیست.",
    ]
    y = 194
    for note in notes:
        y = bullet(c, note, W - 64, y, W - 130, 8.7) - 8
    c.showPage()


def inventory(c):
    title(c, "چه داده‌ای همین حالا واقعاً داریم؟", "فهرست موجودی", 5)
    rows = [
        ("Tutor", "subject، متن، grounding، evidence، quiz، next actions", "کیفیت، نیاز کاربر، پشتیبانی", "حساس؛ دسترسی محدود"),
        ("Roadmap و یادگیری", "درخواست، node، lesson، quiz، source chunks، snapshot", "تحلیل تقاضا و کیفیت محتوا", "نیازمند تجمیع"),
        ("XP و آزمون", "event type، XP، node، پاسخ و درستی", "engagement و mastery", "user-linked"),
        ("پرداخت و مصرف", "plan، مبلغ، gateway، status، feature/day/count", "monetization و مشکل 402", "مالی؛ RBAC"),
        ("Push", "title، body، path، target، sent/failed", "حافظهٔ ارسال کمپین", "open/click ندارد"),
        ("Corpus", "کتاب، پایه، درس، فصل، صفحه، متن، authority", "RAG و عملیات محتوا", "دارایی سازمان"),
    ]
    x = [42, 176, 355, 472, 553]
    widths = [134, 179, 117, 81]
    headers = ["منبع", "فیلدهای موجود", "کاربرد داخلی", "محدودیت"]
    for i, header in enumerate(headers):
        box(c, x[i], 688, widths[i], 32, C["deep"], C["deep"], 0)
        rtl(c, header, x[i] + widths[i] - 8, 707, widths[i] - 16, 8.5, color=C["white"], font=BOLD)
    y = 627
    for idx, row in enumerate(rows):
        fill = C["white"] if idx % 2 == 0 else C["pale"]
        for i, value in enumerate(row):
            box(c, x[i], y, widths[i], 61, fill, C["line"], 0)
            rtl(c, value, x[i] + widths[i] - 7, y + 44, widths[i] - 14,
                7.2 if i else 8.1, 10.5, C["deep"] if i == 0 else C["muted"],
                BOLD if i == 0 else REG, 4)
        y -= 61
    box(c, 42, 115, W - 84, 106, C["gold_pale"], C["gold_pale"], 10)
    rtl(c, "دادهٔ قابل‌شمارش داخل repo", W - 60, 193, 250, 10.5, color=C["deep"], font=BOLD)
    pill(c, "۱۲٬۰۶۹ chunk", 61, 145, 103, C["white"], C["deep"])
    pill(c, "۶۶۷ نیاز تصویری", 177, 145, 112, C["white"], C["deep"])
    pill(c, "۴۴۱ شکل ثبت‌شده", 302, 145, 117, C["white"], C["deep"])
    pill(c, "۱٬۰۵۶ فصل خالی/null", 432, 145, 121, C["white"], C["red"])
    rtl(c, "تعداد کاربران، پرداخت‌ها و پیام‌های production قابل‌شمارش نبود؛ دیتابیس runtime در repo نیست.",
        W - 60, 98, W - 120, 8.3, color=C["red"], font=BOLD)
    c.showPage()


def marketing_flow(c):
    title(c, "مسیر دادهٔ مارکتینگ: موجود در برابر لازم", "مارکتینگ", 6)
    rtl(c, "امروز", W - 48, H - 115, 100, 11, color=C["accent"], font=BOLD)
    stages = [
        ("پنل ادمین", "title/body/path/target"),
        ("FCM / Push", "send attempt"),
        ("push_messages", "sent/failed + sender"),
    ]
    for i, (head, body) in enumerate(stages):
        x = 50 + i * 174
        box(c, x, 610, 143, 90, C["pale"] if i != 2 else C["deep"],
            C["pale"] if i != 2 else C["deep"], 11)
        rtl(c, head, x + 128, 667, 113, 10.5,
            color=C["white"] if i == 2 else C["deep"], font=BOLD)
        rtl(c, body, x + 128, 640, 113, 7.8,
            color=C["soft"] if i == 2 else C["muted"])
        if i < 2:
            c.setStrokeColor(C["accent"])
            c.setLineWidth(2)
            c.line(x + 144, 655, x + 170, 655)
    box(c, 42, 487, W - 84, 80, C["red_pale"], C["red_pale"], 11)
    rtl(c, "حلقه در اینجا قطع می‌شود", W - 60, 541, 220, 11, color=C["red"], font=BOLD)
    rtl(c, "مدل PushMessage فقط ارسال/شکست را نگه می‌دارد؛ event بازشدن، کلیک، campaign_id، UTM و attribution در کد یافت نشد.",
        W - 60, 515, W - 120, 9, 14, C["ink"])
    rtl(c, "برای یادگیری واقعی کمپین", W - 48, 443, 250, 11, color=C["accent"], font=BOLD)
    fields = [
        ("campaign_id", "کمپین"), ("creative_id", "دارایی"),
        ("channel/source", "کانال"), ("impression/open/click", "تعامل"),
        ("signup/payment", "تبدیل"), ("experiment/variant", "آزمایش"),
    ]
    for idx, (field, label) in enumerate(fields):
        col, row = idx % 3, idx // 3
        x, y = 42 + col * 174, 350 - row * 88
        box(c, x, y, 158, 67, C["white"], C["line"], 9)
        rtl(c, label, x + 143, y + 44, 125, 9, color=C["deep"], font=BOLD)
        ltr(c, field, x + 12, y + 18, 132, 7)
    box(c, 42, 115, W - 84, 77, C["deep"], C["deep"], 10)
    rtl(c, "نتیجهٔ صادقانه", W - 60, 166, 180, 10.5, color=C["gold"], font=BOLD)
    rtl(c, "الان می‌توان حافظهٔ کمپین و انسجام پیام را بهتر کرد؛ بهینه‌سازی هزینه جذب بعد از ساخت این event chain قابل‌اندازه‌گیری می‌شود.",
        W - 60, 143, W - 120, 9.2, 14, C["white"])
    c.showPage()


def problems_and_costs(c):
    title(c, "چه مسئله‌ای حل می‌شود و کدام هزینه کم می‌شود؟", "پروندهٔ هزینه", 7)
    rows = [
        ("دانش پراکنده و منسوخ", "۳۹ سند تاریخ‌دار + ۸ issue چت؛ بعضی issueها با کد جاری همگام نیستند", "زمان جست‌وجو و دوباره‌کاری", "زمان پاسخ معتبر؛ نرخ سند stale"),
        ("تشخیص کند خطای Tutor", "۲۱ مشکل باز به ۷ ریشه رسیده؛ trace/replay نسخه‌دار وجود ندارد", "MTTR، کیفیت و پشتیبانی", "زمان root-cause؛ نرخ تکرار"),
        ("کنترل دستی corpus", "۱۲٬۰۶۹ chunk؛ ۶۶۷ نیاز تصویری؛ ۱٬۰۵۶ فصل خالی/null", "QA محتوا و re-index", "review throughput؛ reject rate"),
        ("حافظه ناقص کمپین", "ارسال پوش ثبت می‌شود، اما تعامل و attribution ثبت نمی‌شود", "تکرار تحقیق و پیام ناسازگار", "reuse rate؛ زمان brief؛ duplicate test"),
        ("پشتیبانی بدون context فنی", "کانال فعلی تلگرام/ایمیل است؛ ticket به session/message وصل نیست", "زمان بازتولید و handoff", "زمان escalation؛ نرخ reopen"),
    ]
    y = 645
    for idx, (problem, proof, cost, metric) in enumerate(rows):
        fill = C["white"] if idx % 2 == 0 else C["pale"]
        box(c, 42, y - 78, W - 84, 88, fill, C["line"], 9)
        circle(c, W - 67, y - 12, 12, str(idx + 1), C["deep"])
        rtl(c, problem, W - 91, y - 7, 220, 10.5, color=C["deep"], font=BOLD)
        rtl(c, proof, W - 91, y - 31, W - 150, 7.7, 11, C["muted"], max_lines=2)
        pill(c, cost, 55, y - 61, 185, C["gold_pale"], C["deep"])
        rtl(c, f"شاخص: {metric}", W - 260, y - 57, 270, 7.6, color=C["accent"], font=BOLD)
        y -= 104
    box(c, 42, 73, W - 84, 57, C["red_pale"], C["red_pale"], 9)
    rtl(c, "ادعای غیرمجاز در این مرحله: «کاهش CAC/افزایش ROAS». برای آن، دادهٔ attribution و baseline لازم است.",
        W - 60, 105, W - 120, 9, color=C["red"], font=BOLD)
    c.showPage()


def cost_model(c):
    title(c, "ROI را چگونه بدون عددسازی اندازه می‌گیریم؟", "مدل اندازه‌گیری", 8)
    box(c, 42, 626, W - 84, 94, C["deep"], C["deep"], 12)
    rtl(c, "ارزش پایلوت", W - 60, 689, 120, 11, color=C["gold"], font=BOLD)
    rtl(c, "زمان ذخیره‌شده + دوباره‌کاری حذف‌شده + رخداد سریع‌تر حل‌شده + خطای محتوایی پیشگیری‌شده − هزینهٔ اجرا",
        W - 60, 657, W - 120, 11, 18, C["white"], BOLD)
    cards = [
        ("زمان جست‌وجو", "۱۰ سؤال واقعی تیم را قبل/بعد زمان‌گیری کن", "median time-to-answer"),
        ("دوباره‌کاری", "issue، آزمایش یا محتوای تکراری را در هر ماه بشمار", "duplicate-work rate"),
        ("تشخیص رخداد", "از ثبت پاسخ بد تا تعیین ریشه را اندازه بگیر", "MTTR / reopen rate"),
        ("کنترل محتوا", "حجم review و reject قبل از publish را ثبت کن", "chunks per reviewer-hour"),
        ("حافظه کمپین", "زمان ساخت brief و استفاده مجدد از learning را ثبت کن", "brief time / reuse rate"),
        ("پشتیبانی", "از ticket تا context کامل و escalation را زمان بگیر", "handle time / handoffs"),
    ]
    for idx, (head, method, metric) in enumerate(cards):
        col, row = idx % 2, idx // 2
        x, y = 42 + col * 261, 476 - row * 137
        box(c, x, y, 250, 116, C["white"], C["line"], 10)
        circle(c, x + 215, y + 82, 13, str(idx + 1), C["accent"])
        rtl(c, head, x + 195, y + 88, 165, 10.5, color=C["deep"], font=BOLD)
        rtl(c, method, x + 225, y + 57, 200, 8, 12, C["muted"], max_lines=2)
        pill(c, metric, x + 16, y + 15, 216, C["pale"], C["accent"])
    box(c, 42, 62, W - 84, 58, C["gold_pale"], C["gold_pale"], 9)
    rtl(c, "Gate ادامه: فقط اگر دست‌کم سه شاخص نسبت به baseline بهتر شوند و ریسک دسترسی قابل‌کنترل بماند.",
        W - 60, 95, W - 120, 9.5, color=C["deep"], font=BOLD)
    c.showPage()


def architecture(c):
    title(c, "مسیر پیشنهادی داده؛ از منبع تا تصمیم", "معماری پیشنهادی", 9)
    stages = [
        ("۱", "منابع", "DB runtime\ncorpus و prompt\nspec و issue"),
        ("۲", "Connector", "شناسه، hash\nزمان، مالک\nبدون کپی بی‌دلیل"),
        ("۳", "حاکمیت", "RBAC و audit\nredaction\nretention"),
        ("۴", "دانش", "Decision\nIncident\nCampaign\nContent release"),
        ("۵", "مصرف", "جست‌وجو\nپاسخ مستند\nworkflow و گزارش"),
    ]
    for i, (num, head, body) in enumerate(stages):
        x = 35 + i * 111
        fill = C["deep"] if i == 3 else (C["gold_pale"] if i == 2 else C["pale"])
        box(c, x, 536, 94, 140, fill, fill, 11)
        circle(c, x + 47, 646, 13, num, C["gold"] if i == 3 else C["accent"],
               C["deep"] if i == 3 else C["white"])
        rtl(c, head, x + 82, 620, 70, 9.5,
            color=C["white"] if i == 3 else C["deep"], font=BOLD)
        rtl(c, body, x + 82, 585, 70, 7.2, 10.5,
            C["soft"] if i == 3 else C["muted"])
        if i < 4:
            c.setStrokeColor(C["accent"])
            c.setLineWidth(1.8)
            c.line(x + 95, 606, x + 109, 606)
    rtl(c, "چه چیزی ذخیره می‌شود؟", W - 42, 503, 250, 12, color=C["deep"], font=BOLD)
    stored = [
        ("Reference", "شناسه و مسیر منبع، نه کپی کنترل‌نشده"),
        ("Metadata", "نوع، مالک، وضعیت، نسخه، تاریخ و دسترسی"),
        ("Approved summary", "خلاصه‌ای که انسان تأیید کرده است"),
        ("Evidence link", "پیوند به کد، پیام، chunk، کمپین یا سند"),
        ("Feedback", "استفاده شد؟ درست بود؟ منسوخ شد؟"),
    ]
    y = 425
    for idx, (head, body) in enumerate(stored):
        fill = C["white"] if idx % 2 == 0 else C["pale"]
        box(c, 42, y, W - 84, 53, fill, C["line"], 8)
        rtl(c, head, W - 60, y + 33, 130, 9, color=C["accent"], font=BOLD)
        rtl(c, body, W - 203, y + 33, W - 262, 8.2, color=C["muted"])
        y -= 61
    box(c, 42, 64, W - 84, 52, C["red_pale"], C["red_pale"], 8)
    rtl(c, "خط قرمز: متن خام دانش‌آموز و تصاویر او وارد جست‌وجوی عمومی سازمان نمی‌شوند.",
        W - 60, 94, W - 120, 9.3, color=C["red"], font=BOLD)
    c.showPage()


def gaps(c):
    title(c, "برای بستن حلقه چه داده‌ای باید اضافه شود؟", "شکاف داده", 10)
    headers = ["شکاف", "حداقل دادهٔ جدید", "چرا لازم است", "اولویت"]
    xs, widths = [42, 161, 352, 484], [119, 191, 132, 69]
    for i, header in enumerate(headers):
        box(c, xs[i], 688, widths[i], 32, C["deep"], C["deep"], 0)
        rtl(c, header, xs[i] + widths[i] - 7, 707, widths[i] - 14, 8.1, color=C["white"], font=BOLD)
    rows = [
        ("Attribution", "campaign_id، creative_id، source، event، timestamp، conversion", "سنجش هزینه جذب و نتیجه کمپین", "P0"),
        ("Tutor trace", "trace_id، prompt hash، model، index version، route، scores", "بازپخش و کاهش MTTR", "P0"),
        ("Support context", "ticket_id، session_id، message_id، deploy version", "کاهش بازتولید و handoff", "P1"),
        ("Content release", "index version، review status، reviewer، publish/rollback", "کنترل کیفیت و rollback", "P0"),
        ("Knowledge governance", "owner، valid_from، review_at، status، supersedes", "جلوگیری از سند منسوخ", "P0"),
        ("Experiment registry", "hypothesis، variant، audience، result، decision", "جلوگیری از تست تکراری", "P1"),
    ]
    y = 623
    for ridx, row in enumerate(rows):
        fill = C["white"] if ridx % 2 == 0 else C["pale"]
        for i, value in enumerate(row):
            box(c, xs[i], y, widths[i], 65, fill, C["line"], 0)
            rtl(c, value, xs[i] + widths[i] - 6, y + 47, widths[i] - 12,
                7.4 if i != 3 else 9, 10.2,
                C["red"] if i == 3 and value == "P0" else C["muted"],
                BOLD if i in (0, 3) else REG, 4)
        y -= 65
    box(c, 42, 153, W - 84, 71, C["gold_pale"], C["gold_pale"], 10)
    rtl(c, "پیشنهاد data contract مارکتینگ", W - 60, 200, 260, 10.5, color=C["deep"], font=BOLD)
    ltr(c, "marketing_event(event_id, campaign_id, creative_id, channel, event_name, anonymous_actor_id, occurred_at, entity_id)",
        58, 175, W - 116, 7)
    box(c, 42, 72, W - 84, 55, C["red_pale"], C["red_pale"], 9)
    rtl(c, "anonymous_actor_id باید pseudonymous باشد؛ phone و متن گفتگو وارد event مارکتینگ نشود.",
        W - 60, 104, W - 120, 8.8, color=C["red"], font=BOLD)
    c.showPage()


def rollout(c):
    title(c, "MVP پیشنهادی: چهار Gate، نه یک پروژهٔ بزرگ", "مسیر اجرا", 11)
    phases = [
        ("Gate 0", "خط پایه", "۱۰ سؤال واقعی، ۵ رخداد، ۳ جریان محتوا و ۳ brief مارکتینگ را زمان‌گیری کن.", "خروجی: baseline و مالک"),
        ("Gate 1", "رجیستری دانش", "Decision/Incident/Campaign/Content Release با owner، status، version و evidence.", "خروجی: حقیقت جاری"),
        ("Gate 2", "جست‌وجو و workflow", "پاسخ مستند، هشدار stale، صف review و اتصال issue به root cause.", "خروجی: کاهش زمان"),
        ("Gate 3", "Instrumentation", "Tutor trace و event chain مارکتینگ را اضافه و KPI را با baseline مقایسه کن.", "خروجی: تصمیم ادامه"),
    ]
    y = 625
    for idx, (gate, head, body, out) in enumerate(phases):
        fill = C["pale"] if idx % 2 == 0 else C["white"]
        box(c, 42, y - 85, W - 84, 98, fill, C["line"], 11)
        circle(c, W - 72, y - 35, 20, str(idx), C["deep"])
        pill(c, gate, 58, y - 66, 82, C["gold_pale"], C["deep"])
        rtl(c, head, W - 105, y - 15, 170, 12, color=C["deep"], font=BOLD)
        rtl(c, body, W - 105, y - 42, 365, 8.5, 12.5, C["muted"], max_lines=2)
        rtl(c, out, W - 105, y - 71, 355, 8, color=C["accent"], font=BOLD)
        y -= 122
    box(c, 42, 99, W - 84, 71, C["deep"], C["deep"], 10)
    rtl(c, "شرط توقف", W - 60, 146, 130, 10.5, color=C["gold"], font=BOLD)
    rtl(c, "اگر تیم استفاده نکند، پاسخ‌ها منبع معتبر نداشته باشند، یا سه شاخص بهتر نشوند؛ توسعهٔ بیشتر متوقف شود.",
        W - 60, 121, W - 120, 9.2, 14, C["white"])
    c.showPage()


def recommendation(c):
    base(c, 12, "جمع‌بندی")
    c.setFillColor(C["deep"])
    c.rect(0, H - 270, W, 270, fill=1, stroke=0)
    rtl(c, "جمع‌بندی و درخواست تصمیم", W - 48, H - 80, W - 96, 23, color=C["white"], font=BOLD)
    rtl(c, "مسئلهٔ واقعی پروژه «نبودن سند» نیست؛ نداشتن پیوند قابل‌اعتماد میان داده، تصمیم، نسخه، مالک و نتیجه است.",
        W - 48, H - 130, W - 96, 12, 19, C["soft"])
    pill(c, "تصمیم پیشنهادی: تصویب Gate 0 و Gate 1", 150, H - 213, 295, C["gold"], C["deep"])
    asks = [
        ("مالک", "یک مالک سازمانی برای اعتبار دانش؛ نه صرفاً مالک فنی ابزار"),
        ("دامنه", "Tutor quality، انتشار corpus و حافظهٔ کمپین push"),
        ("دسترسی", "اجرای همان RBAC موجود و audit برای محتوای یادگیرنده"),
        ("معیار", "baseline و KPI قبل از توسعهٔ دستیار هوشمند"),
        ("تعهد", "هر سند بدون owner/status/review_at حقیقت سازمان محسوب نشود"),
    ]
    y = H - 337
    for idx, (head, body) in enumerate(asks):
        box(c, 48, y - 54, W - 96, 64, C["white"] if idx % 2 == 0 else C["pale"], C["line"], 9)
        circle(c, W - 71, y - 22, 12, str(idx + 1), C["accent"])
        rtl(c, head, W - 95, y - 16, 110, 10.5, color=C["deep"], font=BOLD)
        rtl(c, body, W - 205, y - 16, W - 270, 8.7, 13, C["muted"], max_lines=2)
        y -= 78
    box(c, 48, 81, W - 96, 74, C["gold_pale"], C["gold_pale"], 10)
    rtl(c, "آنچه اکنون دفاع‌پذیر است", W - 66, 130, 220, 10.5, color=C["deep"], font=BOLD)
    rtl(c, "کاهش هزینهٔ جست‌وجو، دوباره‌کاری، تشخیص رخداد، کنترل محتوا و handoff پشتیبانی. اثر بر CAC/ROAS پس از instrumentation سنجیده می‌شود.",
        W - 66, 106, W - 132, 9, 14, C["ink"])
    c.showPage()


def sources_one(c):
    title(c, "شواهد اصلی داخل پروژه", "منابع", 13)
    refs = [
        ("E01", "مدل پیام و session Tutor",
         "web-pwa/backend/app/models/tutor.py", "22–79"),
        ("E02", "مدل پرداخت، اشتراک و مصرف",
         "web-pwa/backend/app/models/billing.py", "30–132"),
        ("E03", "ledger پیشرفت، XP و پاسخ آزمون",
         "web-pwa/backend/app/models/progress.py", "27–86"),
        ("E04", "لاگ ارسال Push و فیلدهای موجود",
         "web-pwa/backend/app/models/push.py", "58–81"),
        ("E05", "RBAC و سطح حساسیت داده",
         "web-pwa/backend/app/admin/roles.py", "1–80"),
        ("E06", "telemetry فعلی: log + buffer 500تایی",
         "web-pwa/backend/app/services/adaptive_metrics.py", "1–57"),
        ("E07", "گزارش ۲۱ مشکل باز Tutor",
         "app/pandra_bot/test/pandrabot_chat_issues.md", "1–32"),
        ("E08", "تجمیع ۲۱ علامت در ۷ ریشه",
         "web-pwa/docs/plans/tutor-chat-fixes/00-remediation-plan.md", "1–24"),
    ]
    y = 649
    for idx, ref in enumerate(refs):
        evidence(c, *ref, 42 if idx % 2 == 0 else 303, y, 250)
        if idx % 2 == 1:
            y -= 73
    box(c, 42, 91, W - 84, 125, C["pale"], C["pale"], 10)
    rtl(c, "روش شمارش artifactهای واقعی", W - 60, 188, 250, 10.5, color=C["deep"], font=BOLD)
    rtl(c, "تعداد رکوردهای JSONL با شمارش خط و تعداد figureها با شمارش کلیدهای سطح اول manifest به‌دست آمده است. این اعداد مربوط به فایل‌های حاضر در repo هستند، نه production.",
        W - 60, 161, W - 120, 8.5, 13, C["muted"])
    ltr(c, "web-pwa/ai/output/chunks_clean.jsonl  -> 12,069 lines", 58, 124, W - 116, 7)
    ltr(c, "web-pwa/ai/output/embeddings_ready.jsonl -> 12,069 lines", 58, 109, W - 116, 7)
    c.showPage()


def sources_two(c):
    title(c, "شواهد تکمیلی و مرز ادعا", "منابع", 14)
    refs = [
        ("E09", "رجیستری RAG-001 تا RAG-035",
         "app/pandra_bot/docs/rag-v2/PRD.md", "350–385"),
        ("E10", "واژه‌نامه و سردرگمی نام محصول",
         "web-pwa/CONTEXT.md", "10–29"),
        ("E11", "کانال پشتیبانی خارج از محصول",
         "web-pwa/front/curve/src/pages/Profile/SupportPage.tsx", "9–24"),
        ("E12", "قاعدهٔ issueهای محلی در .scratch",
         "web-pwa/docs/agents/issue-tracker.md", "1–19"),
        ("E13", "فیلدهای chunk و منبع رسمی",
         "web-pwa/ai/output/chunks_clean.jsonl", "sample rows"),
        ("E14", "manifest شکل‌ها",
         "web-pwa/ai/output/figures/manifest.json", "top-level keys"),
    ]
    y = 649
    for idx, ref in enumerate(refs):
        evidence(c, *ref, 42 if idx % 2 == 0 else 303, y, 250)
        if idx % 2 == 1:
            y -= 73
    box(c, 42, 304, W - 84, 148, C["white"], C["line"], 10)
    rtl(c, "مواردی که با جست‌وجوی کد یافت نشد", W - 60, 423, 270, 10.5, color=C["red"], font=BOLD)
    missing = [
        "فیلد یا pipeline برای UTM و campaign attribution",
        "رویداد impression، push open و click",
        "پیوند ticket پشتیبانی به session/message",
        "trace_id و index version کامل برای replay هر turn",
        "فایل دیتابیس runtime برای شمارش کاربران، پرداخت‌ها یا پیام‌ها",
    ]
    y = 394
    for item in missing:
        y = bullet(c, item, W - 64, y, W - 130, 8.5, C["red"]) - 5
    box(c, 42, 91, W - 84, 164, C["deep"], C["deep"], 11)
    rtl(c, "مرز اعتبار این گزارش", W - 60, 227, 220, 11, color=C["gold"], font=BOLD)
    rtl(c, "این سند معماری و مدل دادهٔ موجود در repository را ارزیابی می‌کند. نبودن یک field در repo لزوماً ثابت نمی‌کند هیچ ابزار بیرونی در سازمان وجود ندارد؛ اما تا وقتی منبع بیرونی معرفی نشود، نباید آن را جزو ظرفیت فعلی سیستم فرض کرد.",
        W - 60, 196, W - 120, 9.2, 15, C["white"])
    rtl(c, "نسخه: Evidence review 2026-09-25", W - 60, 116, 280, 7.5, color=C["accent2"])
    c.showPage()


def build():
    c = canvas.Canvas(str(OUT), pagesize=A4)
    c.setTitle("پرونده تصمیم سیستم مدیریت دانش داخلی همدرس")
    c.setAuthor("Hamdars")
    cover(c)
    checklist(c)
    scope(c)
    data_map(c)
    inventory(c)
    marketing_flow(c)
    problems_and_costs(c)
    cost_model(c)
    architecture(c)
    gaps(c)
    rollout(c)
    recommendation(c)
    sources_one(c)
    sources_two(c)
    c.save()
    print(OUT)


if __name__ == "__main__":
    build()
