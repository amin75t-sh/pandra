# Persian Architecture Review HTML Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce a polished Persian, RTL version of the architecture-review HTML while preserving every technical claim, code sample, and structural section.

**Architecture:** Treat the source HTML as an immutable reference and create one sibling output file. Translation and RTL presentation remain in the same self-contained document; technical tokens keep LTR direction through targeted CSS, while the surrounding prose and Mermaid labels are localized.

**Tech Stack:** HTML5, CSS, Tailwind CSS CDN, Mermaid CDN

## Global Constraints

- Source remains unchanged: `/private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432.html`.
- Output is `/private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html`.
- Preserve all six architecture candidates, their order, technical claims, before/after samples, dependency edges, and the final recommendation.
- Translate explanatory prose into natural professional Persian; show an English architecture term in parentheses on first use.
- Keep filenames, paths, identifiers, function names, code samples, and literal values unchanged and LTR.
- Keep Tailwind CSS and Mermaid dependencies and do not add a build step or local asset dependency.
- Limit visual changes to typography, RTL behavior, spacing, contrast, responsive behavior, and localized labels.

---

### Task 1: Create the localized RTL report

**Files:**
- Read: `/private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432.html`
- Create: `/private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html`

**Interfaces:**
- Consumes: the source document's section order, CSS class names, Mermaid graph, and code blocks.
- Produces: one browser-openable HTML document with Persian prose, RTL layout, and unchanged technical content.

- [ ] **Step 1: Copy the source to the sibling Persian output path**

Run:

```bash
rtk cp /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432.html /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html
```

Expected: the output file exists and the source checksum is unchanged.

- [ ] **Step 2: Apply document-level localization and RTL styles**

Modify the output with these exact document rules:

```html
<html lang="fa" dir="rtl">
<title>بازبینی معماری ai/ — sample-book</title>
```

Add the following declarations to the existing `<style>` block:

```css
:root{color-scheme:light}
html{scroll-behavior:smooth}
body{font-family:Vazirmatn,"IRANSansX","Segoe UI",Tahoma,Arial,sans-serif;line-height:1.85;text-align:right}
code,.file,pre{direction:ltr;text-align:left;unicode-bidi:embed}
.mermaid{direction:ltr;text-align:center}
.card{box-shadow:0 10px 30px rgba(15,23,42,.06)}
.h{font-weight:700}
details summary{cursor:pointer;list-style:none}
@media(max-width:640px){header,section{padding-left:1rem!important;padding-right:1rem!important}.card{border-radius:12px}.card.p-6{padding:1.1rem}}
```

Preserve the existing color palette and all existing CSS selectors not superseded above.

- [ ] **Step 3: Translate the report header and status vocabulary**

Use these fixed labels throughout the document:

```text
Architecture Review → بازبینی معماری
6 candidates → ۶ گزینهٔ پیشنهادی
Strong → قوی
Worth exploring → ارزش بررسی
Speculative → پیشنهادی
no tests for rag/* → بدون آزمون برای rag/*
Files → فایل‌ها
Deletion test → آزمون حذف
Problem → مسئله
Solution → راه‌حل
Benefits → مزایا
Before → پیش از تغییر
After → پس از تغییر
Top recommendation → پیشنهاد اصلی
```

Translate the title as «ai/ — خط لولهٔ RAG کتاب‌های درسی فارسی». Translate the introductory paragraph faithfully and introduce the architectural vocabulary as «ماژول (module)، رابط (interface)، عمق (depth)، درز (seam)، تطبیق‌دهنده (adapter)، اهرم اثرگذاری (leverage) و محلی‌بودن (locality)».

- [ ] **Step 4: Translate the dependency map without changing graph topology**

Use `flowchart RL`. Localize only the human-readable subgraph labels and facade marker:

```text
ingest/ — PDF → chunks → ingest/ — PDF ← قطعه‌ها
rag/ — answer/route/teach → rag/ — پاسخ / مسیریابی / آموزش
FACADE → نمای بسته
Dependency map — how the modules actually wire together → نقشهٔ وابستگی‌ها — اتصال واقعی ماژول‌ها
```

Keep node IDs, filenames, arrows, and class assignments unchanged.

- [ ] **Step 5: Translate all six candidate sections**

Translate every prose paragraph, list item, callout, heading, and before/after caption. Preserve every `<code>`, `<pre>`, and `<span class="file">` value byte-for-byte except for comments inside illustrative code blocks; translate those comments only when doing so improves comprehension and never alter executable identifiers. Use these Persian section headings:

```text
۱ · دو نمای بسته خودشان را به‌جای ماژول جا زده‌اند
۲ · تابع _extract_json چهار بار کپی شده است
۳ · ماژول‌های فراخوان LLM اسکلت مشترکی دارند که هنوز ماژول نشده است
۴ · پیکربندی با عوارض جانبی سطح ماژول بارگذاری می‌شود
۵ · مسیریابی collection به‌صورت ثابت روی شیمی تنظیم شده است
۶ · تنها آزمون موجود یک اسکریپت است، نه مجموعه‌آزمون
```

Translate architectural terms consistently using the glossary introduced in Step 3. Keep the warning semantics in Candidate 3 and the numbered two-move solution in Candidate 6.

- [ ] **Step 6: Translate and refine the final recommendation**

Keep Candidate 2 as the first recommendation, Candidate 1 as the second, and Candidate 5 deferred until testability is established. Preserve the two housekeeping gaps (`CONTEXT.md` and `docs/adr/`) and all quoted domain terms and architecture decisions.

- [ ] **Step 7: Check structural and localization invariants**

Run:

```bash
rtk rg -c '<section' /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432.html
rtk rg -c '<section' /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html
rtk rg -n '<html lang="fa" dir="rtl">|<title>بازبینی معماری|mermaid.initialize' /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html
rtk rg -n 'Problem\.|Solution\.|Benefits\.|Top recommendation|Worth exploring|Speculative' /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html
```

Expected: both files contain eight `<section` tags; the Persian file contains the localized root/title and Mermaid initialization; the final English-label scan returns no matches.

### Task 2: Render and visually verify the result

**Files:**
- Inspect: `/private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html`
- Modify only if verification finds a concrete layout or translation defect.

**Interfaces:**
- Consumes: the completed Task 1 HTML.
- Produces: a visually verified desktop/mobile report with a working Mermaid diagram.

- [ ] **Step 1: Open the local HTML in Chrome**

Open:

```text
file:///private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html
```

Expected: the report loads with Persian text aligned right and code aligned left.

- [ ] **Step 2: Verify desktop rendering**

At approximately 1440 × 900, inspect the header, dependency map, all six candidate cards, both-column before/after blocks, callout, and final dark recommendation card. Expected: no clipped text, horizontal overflow, overlapping badges, or unrendered Mermaid syntax.

- [ ] **Step 3: Verify mobile rendering**

At approximately 390 × 844, inspect the same content. Expected: `.ba` stacks into one column, padding remains readable, badges wrap, code blocks stay scrollable/contained, and Persian paragraphs keep RTL alignment.

- [ ] **Step 4: Repair only verified defects and repeat the affected viewport check**

If the browser exposes a defect, patch the smallest relevant CSS or copy fragment in the Persian output, reload, and repeat the exact viewport check. Expected: the observed defect is gone without changing source HTML or technical content.

- [ ] **Step 5: Final filesystem verification**

Run:

```bash
rtk ls -lh /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432.html /private/var/folders/gx/b5wtmczj4zd5xr5vj2zzrzbw0000gn/T/architecture-review-1784312432-fa.html
```

Expected: both source and Persian output exist as separate non-empty files.
