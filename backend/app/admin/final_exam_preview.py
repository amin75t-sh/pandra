# backend/app/admin/final_exam_preview.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only staff preview of an exam exactly as learners will see the text:
Markdown + KaTeX, figures inline. Without it a broken $...$ is invisible
until a student hits it."""
import base64
import html
import json
import os

from backend.app.services.final_exam_service import figures_dir

_CDN = "https://cdnjs.cloudflare.com/ajax/libs"
_TEMPLATE = """<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="__CDN__/KaTeX/0.16.11/katex.min.css">
<script src="__CDN__/KaTeX/0.16.11/katex.min.js"></script>
<script src="__CDN__/KaTeX/0.16.11/contrib/auto-render.min.js"></script>
<script src="__CDN__/marked/12.0.2/marked.min.js"></script>
<script src="__CDN__/dompurify/3.1.6/purify.min.js"></script>
<style>
body{font-family:Vazirmatn,Tahoma,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;line-height:1.9;background:#fff;color:#111}
.q{border:1px solid #ddd;border-radius:10px;padding:12px 16px;margin:16px 0}
.meta{color:#666;font-size:13px}.draft{color:#b45309}.ok{color:#047857}
h3{margin:4px 0}.box{background:#f6f6f6;border-radius:8px;padding:8px 12px;margin-top:8px}
img{max-width:100%;border:1px solid #eee}
</style></head><body>
<h1>__TITLE__</h1><div id="root"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const qs = JSON.parse(document.getElementById('data').textContent);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const md = (s) => DOMPurify.sanitize(marked.parse(s || ''));
const root = document.getElementById('root');
for (const q of qs) {
  const el = document.createElement('div'); el.className = 'q';
  el.innerHTML = `<h3>سؤال ${esc(q.label)} <span class="meta">بارم ${esc(q.maxScore)} · فصل ${esc(q.chapter ?? '—')}</span>
    <span class="${q.status === 'approved' ? 'ok' : 'draft'}">${esc(q.status)}</span></h3>
    <div>${md(q.body)}</div>${q.figures.map((f) => `<img src="${esc(f)}">`).join('')}
    <div class="box"><b>پاسخ رسمی</b>${md(q.answer)}</div>
    <div class="box"><b>توضیح</b>${md(q.explanation || '—')}</div>
    <div class="meta">${q.refs.map((r) => `${esc(r.book)} ص ${esc(r.page)}`).join('، ')}</div>`;
  root.appendChild(el);
}
renderMathInElement(document.body, {delimiters: [{left: '$$', right: '$$', display: true}, {left: '$', right: '$', display: false}]});
</script></body></html>"""


def figure_data_uri(exam_id: str, name: str) -> str:
    path = os.path.join(figures_dir(), exam_id, os.path.basename(name))
    try:
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return ""


def render_exam_preview(exam, questions) -> str:
    data = [{
        "label": q.label, "maxScore": q.max_score, "chapter": q.chapter,
        "status": q.review_status, "body": q.body_md,
        "answer": q.official_answer_md, "explanation": q.explanation_md or "",
        "figures": [u for u in (figure_data_uri(exam.id, f) for f in (q.figures or [])) if u],
        "refs": list(q.textbook_refs or []),
    } for q in sorted(questions, key=lambda q: q.position)]
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    title = html.escape(f"{exam.title_fa} — {exam.session_label}")
    return (_TEMPLATE.replace("__CDN__", _CDN).replace("__TITLE__", title)
            .replace("__DATA__", payload))
