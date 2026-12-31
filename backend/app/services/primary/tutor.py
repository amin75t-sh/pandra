#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 tutor: independent grade-aware prompt, citation-validated answers.

The tutor answers only from the sealed Primary release within the learner's
fixed scope. It never invokes V1 prompts or retrieval. An answer grounded in
verified sources cites an existing source index; a missing citation is retried
once with the model, and a fabricated source number is never shown.
"""
import base64
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Dict, Iterator, List, Optional

from ai.primary.paths import PRIMARY_OUTPUT_ROOT
from ai.primary.retrieve import (
    PROMPT_SOURCE_BUDGET, SearchResult, search as primary_search)
from backend.app.services.primary.access import SUBJECT_LABELS, GRADE_LABELS
from backend.app.services.primary.topics import (
    is_roadmap_topic_worthy, resolve_primary_topic)

log = logging.getLogger("primary.tutor")
PROMPT_PATH = Path(__file__).resolve().parents[4] / "ai" / "primary" / "prompts" / "tutor.yaml"
_CITATION_RE = re.compile(r"\[(\d+)\]|منبع\s*[:\-]?\s*(\d+)")
_CITATION_FIX_PROMPT = (
    "پاسخ قبلی‌ات منبع درست نداشت. همان پاسخ را دوباره بنویس و برای هر مطلبی "
    "که از کتاب آمده حتماً شمارهٔ ارجاع درست مثل [1] یا [2] بگذار؛ فقط شماره‌هایی "
    "که در فهرست منابع هستند."
)
_DEFAULT_PROMPT = {
    "version": "primary_tutor_v2",
    "grade_bands": {
        "3-4": {"label": "سوم و چهارم دبستان",
                "guidance": "با جمله‌های کوتاه، ساده و روان جواب بده. در هر گام فقط یک راهنمایی بده."},
        "5-6": {"label": "پنجم و ششم دبستان",
                "guidance": "با دلیل، گام‌های مرتب و یک مثال متناسب با سطح کتاب توضیح بده."},
    },
    "system_template": (
        "تو معلم مهربان کتاب‌های درسی دبستان هستی و کتابش را با زبان ساده توضیح می‌دهی.\n"
        "پایه: $grade_label\nدرس: $subject_label\nکتاب: $book_label\n"
        "راهنمای پایه: $guidance\n\n"
        "مرز دانش و زبان: واقعیت‌ها را از منابع همین کتاب بیاور و با زبان خودت و مثال روزمره توضیح بده.\n"
        "قواعد:\n"
        "- هر ادعای علمی را با [1] یا [2] مستند کن.\n"
        "- پاسخ پرسش باز را با «پاسخ نمونه:» مشخص کن.\n"
        "- اگر منبع کافی نیست بگو در کتاب پیدا نکردم.\n\nمنابع:\n$sources\n"
    ),
    "direct_template": (
        "تو همان معلم مهربان پایه $grade_label هستی و گفتگو را با دانش‌آموز ادامه می‌دهی.\n"
        "پایه: $grade_label\nدرس: $subject_label\nکتاب: $book_label\nراهنمای پایه: $guidance\n"
        "مستقیم همان کاری را بکن که خواسته شده و فارسی روان بنویس.\n"
    ),
    "guard_system": (
        "تو «پاندرابات»، معلم مهربان دبستان هستی و با یک دانش‌آموز حرف می‌زنی.\n"
        "این‌بار پاسخ درسی از روی کتاب نمی‌دهی؛ فقط کوتاه، گرم و انسانی راهنمایی‌اش کن.\n"
        "فقط متن پاسخ را بنویس، بدون عنوان و بدون Markdown.\n"
    ),
    "guard_cases": {
        "unrelated": "پیام دانش‌آموز یک پرسش درسی از کتاب نیست؛ کوتاه و گرم جوابش را بده و به درس برگرد.",
        "off_subject": "دانش‌آموز از درس دیگری پرسیده است؛ کوتاه بگو در این گفتگو درس انتخاب‌شده را می‌خوانیم.",
        "roadmap_request": "دانش‌آموز درسنامه خواسته است؛ کوتاه بگو الان نمی‌شود درسنامه ساخت و اول یک سؤال از کتاب بپرسد.",
        "insufficient": "در کتاب مطلبی پیدا نشد؛ مهربان بگو پیدا نکردی و از او بخواه دقیق‌تر بپرسد.",
        "clarify": "پیام مبهم است؛ کوتاه بپرس کدام بخش یا صفحه را می‌خواهد.",
    },
    "quiz_system": (
        "تو طراح سؤال چندگزینه‌ای برای دانش‌آموز دبستان هستی و فقط از متن کتاب سؤال می‌سازی.\n"
        "فقط JSON معتبر با questions، options (چهار گزینه)، correct_index و explanation بده.\n"
    ),
    "quiz_schema_hint": (
        '{"type":"roadmap_item_quiz","questions":[{"question":"…",'
        '"options":["…","…","…","…"],"correct_index":0,"explanation":"…",'
        '"difficulty":"medium","source_chunk_ids":["…"]}],'
        '"context_status":"sufficient","grounding_status":"fully_grounded"}'
    ),
}
_GUARD_FALLBACK = {
    "unrelated": "سلام! من معلم کتاب‌های درسی پایهٔ خودت هستم. سؤالت را از همین درس بپرس تا از روی کتاب برایت توضیح بدهم.",
    "off_subject": "این سؤال به درس دیگری مربوط است. لطفاً از بالای صفحه درس درست را انتخاب کن تا از کتاب همان درس جواب بدهم.",
    "roadmap_request": "الان نمی‌توانم درسنامه بسازم؛ اول یک سؤال از همین درس بپرس تا موضوع روشن شود.",
    "insufficient": "در کتاب‌های پایه خودت برای این سؤال مطلب کافی پیدا نکردم. می‌توانی بخش یا صفحهٔ کتاب را دقیق‌تر بگویی؟",
    "clarify": "سؤالت را واضح‌تر بنویس تا بتوانم از کتاب پاسخ دهم.",
}


_GREETING_PREFIX_RE = re.compile(
    r"^(?:(?:سلام|درود|خوبی|خوبید|چطوری|چطورید|ممنون|مرسی|سپاس)[\s،,.!؟?]*)+")


def _suggestion_title(text: str) -> str:
    """Roadmap card title from the learner's own words, without a greeting."""
    cleaned = " ".join(_GREETING_PREFIX_RE.sub("", text or "").split())
    cleaned = cleaned.strip(" .،,?!؟:؛")
    return f"درس‌نامه: {(cleaned or text or '')[:60]}"


def _load_prompt_config(path: Optional[Path] = None) -> Dict:
    prompt_path = Path(path or PROMPT_PATH)
    if prompt_path.exists():
        try:
            import yaml
            data = yaml.safe_load(prompt_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("system_template"):
                return data
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT_PROMPT


def _answer_max_tokens() -> int:
    try:
        return int(os.environ.get("CHAT_ANSWER_MAX_TOKENS", "2000"))
    except (TypeError, ValueError):
        return 2000


def _default_provider(messages: List[Dict]) -> str:
    from ai.rag.clients import chat
    return chat(messages, max_tokens=_answer_max_tokens(), temperature=0.2,
                strict=True)


def get_primary_provider():
    """Injected in tests; production uses the shared chat client directly."""
    return _default_provider


@dataclass
class Answer:
    text: str
    grounding_status: str = "insufficient"
    evidence: Dict = field(default_factory=lambda: {"sources": []})
    next_actions: List[Dict] = field(default_factory=list)
    answer_meta: Dict = field(default_factory=dict)
    roadmap_suggestion: Optional[Dict] = None
    quiz: Optional[Dict] = None
    billable: bool = False
    provider_calls: int = 0
    charged: int = 0

    def to_dict(self) -> Dict:
        return {
            "text": self.text, "grounding_status": self.grounding_status,
            "evidence": self.evidence, "next_actions": self.next_actions,
            "answer_meta": self.answer_meta,
            "roadmap_suggestion": self.roadmap_suggestion, "quiz": self.quiz,
            "billable": self.billable, "provider_calls": self.provider_calls,
            "charged": self.charged,
        }

    def to_chat_dict(self) -> Dict:
        return {
            "author": "ai", "text": self.text,
            "answer_meta": self.answer_meta, "evidence": self.evidence,
            "next_actions": self.next_actions,
            "suggested_roadmap": self.roadmap_suggestion,
            "quiz": self.quiz,
        }


def _turn_text(turn) -> str:
    if isinstance(turn, dict):
        return str(turn.get("text") or "").strip()
    return str(getattr(turn, "text", "") or "").strip()


def _turn_query(turn) -> str:
    """Retrieval query: the router's standalone rewrite when there is one,
    otherwise the learner's own words (same split as V1's standalone_query)."""
    if isinstance(turn, dict):
        query = str(turn.get("query") or "").strip()
    else:
        query = str(getattr(turn, "query", "") or "").strip()
    return query or _turn_text(turn)


def _turn_history(turn) -> List[Dict]:
    if isinstance(turn, dict):
        history = turn.get("history") or []
    else:
        history = getattr(turn, "history", None) or []
    out = []
    for item in history[-12:]:
        if isinstance(item, dict):
            role = item.get("author") or item.get("role") or "user"
            text = item.get("text") or item.get("content") or ""
        else:
            role = getattr(item, "author", getattr(item, "role", "user"))
            text = getattr(item, "text", getattr(item, "content", ""))
        if text:
            out.append({"role": "assistant" if role in ("ai", "assistant") else "user",
                        "content": str(text)})
    return out


def _turn_notes(turn) -> List[str]:
    if isinstance(turn, dict):
        notes = turn.get("notes") or []
    else:
        notes = getattr(turn, "notes", None) or []
    return [str(note).strip() for note in notes if str(note).strip()]


def _notes_block(notes: Optional[List[str]]) -> str:
    lines = [f"- {note.strip()}" for note in (notes or []) if note and note.strip()]
    if not lines:
        return ""
    return ("یادداشت‌های بخش‌های قبلی همین گفتگو (پیام‌هایشان دیگر در تاریخچه نیست؛ "
            "برای فهمیدن منظور دانش‌آموز از آن‌ها استفاده کن):\n" + "\n".join(lines))


_MISSING_FIGURE_TEXT = (
    "برای اینکه این تمرین را دقیق و درست توضیح بدهم، باید شکل کتابت را ببینم؛ "
    "لطفاً یک عکس از همین صفحهٔ کتابت بفرست تا قدم‌به‌قدم با هم حلش کنیم!"
)
_UPLOAD_IMAGE_ACTION = {"type": "upload_image", "label": "ارسال عکس از صفحهٔ کتاب"}
_QUIZ_NEED_TOPIC_TEXT = (
    "از کدوم مبحث یا کدوم صفحهٔ کتاب سؤال بپرسم؟ اسم مبحث یا شمارهٔ صفحه را بگو "
    "تا یک سؤال چهارگزینه‌ای از همان بخش بسازم."
)


def _quiz_no_source_text(topic: str) -> str:
    return (f"برای مبحث «{topic}» در کتاب منبعی پیدا نکردم که بشه ازش سؤال ساخت؛ "
            "اسم مبحث یا شمارهٔ صفحه را دقیق‌تر بگو.")


def _quiz_generation_failed_text() -> str:
    return ("نتوانستم از این بخش سؤال مطمئنی بسازم؛ یک بار دیگر امتحان کن، "
            "یا اسم بخش یا صفحهٔ کتاب را دقیق‌تر بگو.")


def _quiz_chunks(sources) -> List[Dict]:
    return [{"chunk_id": s.get("chunk_id"), "text": s.get("content") or "",
             "book": s.get("book"), "grade": s.get("grade"),
             "page_start": s.get("page_start"),
             "section_title": s.get("section_title")}
            for s in (sources or []) if (s.get("content") or "").strip()]
_QUIZ_STOPWORDS = {
    "از", "به", "با", "در", "را", "و", "یا", "یک", "این", "آن", "که", "است",
    "هست", "می", "های", "ها", "چه", "کدام", "کدامیک", "کسانی", "چیست", "چگونه",
    "برای", "بر", "تا", "نیز", "هم", "شود", "کند", "کرد", "شد", "بود",
}
_QUIZ_CHAR_FOLD = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})
_QUIZ_WORD_RE = re.compile(r"[\w\u0600-\u06FF\u200c]+", re.UNICODE)


def _quiz_tokens(text: str) -> set:
    normalized = str(text or "").translate(_QUIZ_CHAR_FOLD).replace("\u200c", " ").casefold()
    tokens = {t.strip("؟،؛:!.()[]{}«»\"'") for t in _QUIZ_WORD_RE.findall(normalized)}
    return {t for t in tokens if len(t) > 1 and t not in _QUIZ_STOPWORDS}


def _parse_json_object(text: str):
    t = (text or "").strip()
    if "```" in t:
        t = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", t).strip()
    try:
        obj, _ = json.JSONDecoder().raw_decode(t)
        return obj
    except Exception:  # noqa: BLE001
        match = re.search(r"\{.*\}", t, re.S)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except Exception:  # noqa: BLE001
            return None


def _clarify_text(reason: Optional[str]) -> str:
    if reason == "grade_mismatch":
        return "این سؤال به پایه دیگری مربوط است. لطفاً از کتاب پایه خودت بپرس."
    if reason == "subject_mismatch":
        return "این سؤال درباره درس دیگری است؛ لطفاً در گفتگوی همان درس بپرس."
    if reason == "ambiguous_exercise":
        return ("چند تمرین با همین شماره در بخش‌های مختلف صفحه هست؛ "
                "نام بخش را هم بنویس، مثلاً «تمرین» یا «فرهنگ نوشتن».")
    return "سؤالت را واضح‌تر بنویس تا بتوانم از کتاب پاسخ دهم."


class PrimaryTutor:
    def __init__(self, release=None, *, provider=None, search_fn=None,
                 query_embedder=None, learning_enabled: bool = False,
                 prompt_path: Optional[Path] = None):
        self.release = release
        self.provider = provider
        self.search_fn = search_fn
        self.query_embedder = query_embedder
        self.learning_enabled = bool(learning_enabled)
        self.prompt_cfg = _load_prompt_config(prompt_path)

    # ---- search / sources -------------------------------------------------
    def _search(self, scope, text: str) -> Optional[SearchResult]:
        if self.search_fn is not None:
            try:
                return self.search_fn(self.release, scope, text)
            except TypeError:
                return self.search_fn(scope, text)
        if self.release is None:
            return None
        return primary_search(self.release, scope, text,
                              query_embedder=self.query_embedder)

    @staticmethod
    def _sources_from_result(result: SearchResult, scope,
                             *, full_text: bool = True, release=None) -> List[Dict]:
        """Build model/citation sources from FULL retrieved context.

        Includes complete question text, required parent, sibling parts and
        valid visual evidence; never slices source text at 1200 characters and
        never accepts out-of-scope or invalid rows.
        """
        sources: List[Dict] = []
        seen = set()
        subject_label = SUBJECT_LABELS.get(scope.subject_id, scope.subject_id)
        context_rows = list(getattr(result, "context", None) or [])
        for row in context_rows:
            role = row.get("role")
            if role in ("child", "parent", "part"):
                uid = row.get("unit_id")
                if not uid or uid in seen:
                    continue
                if (str(row.get("book_id")) != str(scope.book_id)
                        or str(row.get("grade")) != str(scope.grade)
                        or str(row.get("subject_id")) != str(scope.subject_id)):
                    continue
                page = row.get("printed_page")
                if page is None:
                    continue  # a scientific citation needs a verified printed page
                seen.add(uid)
                sources.append({
                    "chunk_id": uid,
                    "book_id": scope.book_id,
                    "subject": subject_label,
                    "book": scope.book_id,
                    "source_kind": "official_textbook",
                    "source_role": role,
                    "grade": scope.grade,
                    "chapter": None,
                    "section_title": row.get("section"),
                    "exercise_no": row.get("exercise_no"),
                    "part": row.get("part"),
                    "page_start": page,
                    "page_end": page,
                    "pdf_page": row.get("pdf_page"),
                    "content": str(row.get("raw_text") or ""),
                    "relevance_score": getattr(result, "hits", [None]) and next(
                        (h.score for h in result.hits if h.unit_id == uid), None),
                })
            elif role == "figure":
                fig_id = row.get("figure_id")
                if not fig_id or fig_id in seen:
                    continue
                if str(row.get("book_id")) != str(scope.book_id):
                    continue
                if row.get("review_status") == "needs_review" or not row.get("bbox"):
                    continue
                seen.add(fig_id)
                raw_path = row.get("image_path")
                if not raw_path and release is not None and hasattr(release, "figure_file"):
                    raw_path = release.figure_file(fig_id)
                img_path: Optional[Path] = None
                if raw_path:
                    try:
                        cand = Path(raw_path)
                        if cand.is_file() and cand.stat().st_size > 0:
                            img_path = cand
                    except OSError:
                        img_path = None
                desc = str(row.get("description") or "").strip()
                has_image = img_path is not None
                has_desc = bool(desc)
                visual_usable = has_desc or has_image
                if has_desc:
                    content = desc
                elif has_image:
                    content = (
                        f"تصویر برش‌خوردهٔ صفحه {row.get('printed_page')} کتاب پیوست شده است؛ "
                        "دقیقاً بر اساس همین تصویر با زبان ساده توضیح بده."
                    )
                else:
                    content = ""
                sources.append({
                    "chunk_id": fig_id,
                    "figure_id": fig_id,
                    "book_id": scope.book_id,
                    "subject": subject_label,
                    "book": scope.book_id,
                    "source_kind": "official_textbook_figure",
                    "source_role": "figure",
                    "grade": scope.grade,
                    "chapter": None,
                    "section_title": None,
                    "page_start": row.get("printed_page"),
                    "page_end": row.get("printed_page"),
                    "pdf_page": row.get("pdf_page"),
                    "bbox": row.get("bbox"),
                    "content": content,
                    "has_image": has_image,
                    "visual_usable": visual_usable,
                    "_image_path": str(img_path) if has_image else None,
                    "relevance_score": None,
                })
        if context_rows:
            return sources
        # Compatibility for injected search functions returning only hits:
        # full raw text is preserved (no 1200-char truncation).
        for hit in result.hits:
            if hit.printed_page is None or hit.unit_id in seen:
                continue
            seen.add(hit.unit_id)
            sources.append({
                "chunk_id": hit.unit_id,
                "book_id": scope.book_id,
                "subject": subject_label,
                "book": scope.book_id,
                "source_kind": "official_textbook",
                "source_role": "child",
                "grade": scope.grade,
                "chapter": None,
                "section_title": hit.section,
                "exercise_no": hit.exercise_no,
                "part": hit.part,
                "page_start": hit.printed_page,
                "page_end": hit.printed_page,
                "pdf_page": hit.pdf_page,
                "content": str(hit.raw_text or "") if full_text else "",
                "relevance_score": hit.score,
            })
        return sources

    def _required_evidence_problem(self, result: SearchResult, sources: List[Dict]) -> Optional[str]:
        """Reasons a definite grounded answer is forbidden (missing required
        parent/parts/figure or context budget shortfall)."""
        if result.action != "answer":
            return "no_evidence"
        if "context_truncated" in str(getattr(result, "reason", "") or ""):
            return "context_budget_or_required_evidence"
        rows = list(getattr(result, "context", None) or [])
        source_ids = {s.get("chunk_id") for s in sources}
        figure_ids = set()
        rows_by_id = {}
        for row in rows:
            if row.get("role") == "figure":
                figure_ids.add(row.get("figure_id"))
            elif row.get("unit_id"):
                rows_by_id[row.get("unit_id")] = row
        for hit in result.hits or []:
            row = rows_by_id.get(hit.unit_id)
            if row is None:
                if not rows:
                    # injected hit-only search: no context rows to validate
                    continue
                return "missing_required_child"
            if getattr(hit, "printed_page", None) is None:
                continue
            if hit.parent_id:
                parent_present = any(
                    r.get("role") == "parent" and r.get("unit_id") == hit.parent_id
                    for r in rows)
                if not parent_present:
                    return "missing_required_parent"
            if bool(getattr(hit, "requires_visual", False)):
                required = list(getattr(hit, "figure_ids", None) or [])
                if not required or not any(fid in figure_ids for fid in required):
                    return "missing_required_figure"
                # a figure required by the question must be in the model sources
                # AND be genuinely usable (cropped PNG image or real description)
                matched_fig_sources = [s for s in sources if s.get("figure_id") in required]
                if not matched_fig_sources:
                    return "missing_required_figure"
                if not any(bool(s.get("visual_usable")) for s in matched_fig_sources):
                    return "unusable_required_figure"
        return None

    @staticmethod
    def _band_cfg(prompt_cfg: Dict, scope) -> Dict:
        band = "3-4" if str(scope.grade) in ("3", "4") else "5-6"
        bands = prompt_cfg.get("grade_bands") or {}
        return bands.get(band) or bands.get("3-4") or {}

    def _messages(self, scope, text: str, history: List[Dict], sources: List[Dict],
                  notes: Optional[List[str]] = None):
        band_cfg = self._band_cfg(self.prompt_cfg, scope)
        source_lines = []
        for idx, source in enumerate(sources, start=1):
            role_label = {"parent": "والد", "part": "جزء سؤال",
                          "figure": "شکل"}.get(source.get("role", source.get("source_role")), "متن")
            if source.get("source_kind") == "official_textbook_figure":
                source_lines.append(
                    f"[{idx}] {role_label} | صفحه {source['page_start']} | "
                    f"{source.get('content')} (شناسه شکل: {source.get('figure_id')})")
            else:
                source_lines.append(
                    f"[{idx}] {role_label} | صفحه {source['page_start']} | "
                    f"بخش {source.get('section_title') or '-'} | {source['content']}")
        template = Template(self.prompt_cfg.get("system_template") or _DEFAULT_PROMPT["system_template"])
        system = template.safe_substitute(
            grade_label=GRADE_LABELS.get(str(scope.grade), str(scope.grade)),
            subject_label=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
            book_label=scope.book_id,
            guidance=band_cfg.get("guidance", ""),
            sources="\n".join(source_lines) or "-",
        )
        notes_block = _notes_block(notes)
        if notes_block:
            system = f"{system}\n\n{notes_block}"
        messages = [{"role": "system", "content": system}]
        messages.extend(history)
        attached_figs = [
            (idx, src) for idx, src in enumerate(sources, start=1)
            if src.get("source_kind") == "official_textbook_figure" and src.get("_image_path")
        ][:4]
        if attached_figs:
            user_parts: List[Dict] = [{"type": "text", "text": text}]
            for idx, src in attached_figs:
                b64 = base64.b64encode(Path(src["_image_path"]).read_bytes()).decode("ascii")
                user_parts.append({
                    "type": "text",
                    "text": f"تصویر منبع [{idx}] (صفحه {src['page_start']}، شناسه {src['figure_id']}):",
                })
                user_parts.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                })
            messages.append({"role": "user", "content": user_parts})
        else:
            messages.append({"role": "user", "content": text})
        return messages

    def _call_provider(self, messages: List[Dict]) -> str:
        provider = self.provider
        if provider is None:
            provider = get_primary_provider()
        if provider is None:
            return ""
        if hasattr(provider, "generate"):
            result = provider.generate(messages)
        else:
            result = provider(messages)
        if isinstance(result, dict):
            return str(result.get("text") or "")
        return str(result or "")

    def _direct_messages(self, scope, text: str, history: List[Dict],
                         notes: Optional[List[str]] = None) -> List[Dict]:
        """Conversational (non-grounded) reply continuation — same shape as V1's
        `_direct_msgs`: no sources, no «not found in books» clamp, the model
        continues the discussion from history."""
        band_cfg = self._band_cfg(self.prompt_cfg, scope)
        template = Template(self.prompt_cfg.get("direct_template")
                            or _DEFAULT_PROMPT["direct_template"])
        system = template.safe_substitute(
            grade_label=GRADE_LABELS.get(str(scope.grade), str(scope.grade)),
            subject_label=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
            book_label=scope.book_id,
            guidance=band_cfg.get("guidance", ""),
        )
        notes_block = _notes_block(notes)
        if notes_block:
            system = f"{system}\n\n{notes_block}"
        messages = [{"role": "system", "content": system}]
        messages.extend(history)
        messages.append({"role": "user", "content": text})
        return messages

    def _guard_messages(self, scope, kind: str, question: Optional[str] = None):
        system = (self.prompt_cfg.get("guard_system")
                  or _DEFAULT_PROMPT["guard_system"])
        system = (f"{system.strip()}\n\n"
                  f"پایه: {GRADE_LABELS.get(str(scope.grade), str(scope.grade))}\n"
                  f"درس: {SUBJECT_LABELS.get(scope.subject_id, scope.subject_id)}\n"
                  f"کتاب: {scope.book_id}")
        cases = self.prompt_cfg.get("guard_cases") or _DEFAULT_PROMPT["guard_cases"]
        user_text = str(cases.get(kind) or cases.get("unrelated") or "")
        if question:
            user_text += f"\n\nپیام دانش‌آموز: {question}"
        return [{"role": "system", "content": system},
                {"role": "user", "content": user_text}]

    def _ask_with_citations(self, messages: List[Dict], source_count: int):
        """Ask once; on a missing citation retry once with a nudge, and on a
        fabricated (out-of-range) citation retry once too. Returns
        ``(text, problem, provider_calls)`` where problem is None (valid),
        "citation_missing" (accepted without citation), "invalid_citation"
        (must not be shown) or "empty"."""
        raw = self._call_provider(messages).strip()
        calls = 1
        if not raw:
            return raw, "empty", calls
        valid, problem = self._validate_citations(raw, source_count)
        if valid:
            return raw, None, calls
        retry = self._call_provider(list(messages) + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": _CITATION_FIX_PROMPT},
        ]).strip()
        calls = 2
        if retry:
            retry_valid, retry_problem = self._validate_citations(retry, source_count)
            if retry_valid:
                return retry, None, calls
            raw, problem = retry, retry_problem
        if problem == "missing_citation":
            return raw, "citation_missing", calls
        return raw, problem, calls

    @staticmethod
    def _validate_citations(text: str, source_count: int):
        matches = list(_CITATION_RE.finditer(text or ""))
        if not matches:
            return False, "missing_citation"
        for match in matches:
            raw = match.group(1) or match.group(2)
            try:
                idx = int(raw)
            except (TypeError, ValueError):
                return False, "invalid_citation"
            if idx < 1 or idx > source_count:
                return False, "invalid_citation"
        return True, None

    # ---- non-grounded replies (routed by ai.primary.intent) ----------------
    def _outline_source(self, scope, row: Dict) -> Dict:
        page = row.get("printed_page")
        return {
            "chunk_id": row.get("unit_id"),
            "book_id": scope.book_id,
            "subject": SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
            "book": scope.book_id,
            "source_kind": "outline",
            "source_role": "child",
            "grade": scope.grade,
            "chapter": None,
            "section_title": row.get("section"),
            "exercise_no": None, "part": None,
            "page_start": page, "page_end": page,
            "pdf_page": row.get("pdf_page"),
            "content": str(row.get("raw_text") or ""),
        }

    @staticmethod
    def _outline_row_informative(row: Dict) -> bool:
        text = str(row.get("raw_text") or "").strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(lines) > 1:
            return True
        title = re.sub(r"\(.*?\)", "", lines[0] if lines else "").strip()
        title = re.sub(r"^(?:فصل|درس)\s*[0-9۰-۹٠-٩]+\s*[:،,\-–—]?\s*", "", title).strip()
        return bool(re.search(r"[\u0600-\u06FFA-Za-z]", title))

    def book_overview_reply(self, scope, plan: Dict) -> Optional[Answer]:
        """Deterministic overview of the book/chapter/lesson slice from the
        release outline — no embedding, no LLM, no regex on student text.

        Returns None when the outline slice carries no descriptive titles or
        lessons (e.g. a book whose page map only knows «فصل 1 (صفحه‌های 7 تا
        24)»): the caller then answers the same query from the book content
        instead of printing a bare page range."""
        from ai.primary.outline import outline_for_book, outline_rows_for_plan
        outline = outline_for_book(self.release, scope.book_id)
        rows = outline_rows_for_plan(outline, scope, plan or {})
        base_meta = {"question_type": "conceptual", "depth": "standard",
                     "grounding_status": "grounded", "mode": "primary"}
        if not rows:
            return Answer(
                text="فهرست فصل‌ها و درس‌های این کتاب در دسترس نیست.",
                grounding_status="insufficient",
                evidence={"sources": []},
                answer_meta={**base_meta, "grounding_status": "insufficient",
                             "depth": "brief"},
                billable=False)
        if not any(self._outline_row_informative(row) for row in rows):
            return None
        lines = [str(row.get("raw_text") or "").strip() for row in rows
                 if str(row.get("raw_text") or "").strip()]
        kind = str((plan or {}).get("source_kind") or "book")
        whole = (kind == "book"
                 and not (plan or {}).get("source_number")
                 and not (plan or {}).get("range_from"))
        parts = []
        if whole:
            subject_label = SUBJECT_LABELS.get(scope.subject_id, scope.subject_id)
            grade_label = GRADE_LABELS.get(str(scope.grade), str(scope.grade))
            parts.append(f"کتاب «{subject_label}» پایهٔ {grade_label} این فصل‌ها و درس‌ها را دارد:")
        parts.extend(lines)
        sources = [self._outline_source(scope, row) for row in rows]
        return Answer(text="\n".join(parts), grounding_status="grounded",
                      evidence={"sources": sources}, answer_meta=base_meta,
                      billable=True)

    _COMPREHENSION_FALLBACK = (
        "تو معلم مهربان دانش‌آموز دبستان هستی. فقط از متن‌های کتاب که در منابع "
        "آمده سؤال درک مطلب بساز و از دانش خودت موضوعی اضافه نکن. دقیقاً همان "
        "تعداد سؤالی که خواسته شده، کوتاه و روشن، هر سؤال در یک خط با شماره بنویس؛ "
        "جواب سؤال‌ها را ننویس و مقدمه یا توضیح اضافه نده."
    )

    @staticmethod
    def _plan_source_numbers(plan) -> List[int]:
        plan = plan or {}
        start, end = plan.get("range_from"), plan.get("range_to")
        if (isinstance(start, int) and isinstance(end, int)
                and not isinstance(start, bool) and not isinstance(end, bool)):
            lo, hi = min(start, end), max(start, end)
            return list(range(lo, hi + 1))
        number = plan.get("source_number")
        if isinstance(number, int) and not isinstance(number, bool) and number > 0:
            return [number]
        return []

    def quiz_sources(self, scope, plan) -> List[Dict]:
        """Chunks for a plan's structured lesson/chapter source slots.

        Canonical internal queries (`درس N` / `فصل N`) are derived from the
        plan's numbers — the student's raw phrasing is never parsed here.
        """
        kind = str((plan or {}).get("source_kind") or "").strip()
        word = {"lesson": "درس", "chapter": "فصل"}.get(kind)
        if word is None:
            return []
        numbers = self._plan_source_numbers(plan)
        if not numbers:
            return []
        sources: List[Dict] = []
        seen = set()
        for number in numbers:
            result = self._search(scope, f"{word} {number}")
            if (result is None or getattr(result, "action", None) != "answer"
                    or not getattr(result, "hits", None)):
                continue
            for src in self._sources_from_result(result, scope, release=self.release):
                chunk_id = src.get("chunk_id")
                if chunk_id in seen:
                    continue
                seen.add(chunk_id)
                sources.append(src)
        return sources

    def comprehension_questions_reply(self, scope, sources: List[Dict],
                                      count: int, topic: str = "") -> Answer:
        """`count` short reading-comprehension questions from the given chunks."""
        count = max(1, int(count or 1))
        public_sources = [{k: v for k, v in s.items() if not str(k).startswith("_")}
                          for s in (sources or [])]
        base_meta = {"question_type": "quick_check", "depth": "brief",
                     "grounding_status": "grounded", "mode": "primary"}
        if not sources:
            return Answer(
                text="برای ساختن سؤال از این درس یا موضوع منبع کافی پیدا نکردم؛ "
                     "نام درس یا موضوع را دقیق‌تر بگو.",
                grounding_status="quiz_unavailable",
                evidence={"sources": []},
                answer_meta={**base_meta, "grounding_status": "quiz_unavailable"},
                billable=False)
        band_cfg = self._band_cfg(self.prompt_cfg, scope)
        system = (self.prompt_cfg.get("comprehension_system")
                  or self._COMPREHENSION_FALLBACK).strip()
        system = (f"{system}\n\n"
                  f"پایه: {GRADE_LABELS.get(str(scope.grade), str(scope.grade))}\n"
                  f"درس: {SUBJECT_LABELS.get(scope.subject_id, scope.subject_id)}\n"
                  f"کتاب: {scope.book_id}\n"
                  f"راهنمای پایه: {band_cfg.get('guidance', '')}\n"
                  + (f"موضوع/درس خواسته‌شده: {topic.strip()}\n" if topic else ""))
        lines: List[str] = []
        used = 0
        for idx, src in enumerate(sources, start=1):
            content = str(src.get("content") or "")
            if used + len(content) > PROMPT_SOURCE_BUDGET and lines:
                break
            used += len(content)
            lines.append(f"[{idx}] صفحه {src.get('page_start')} | "
                         f"{src.get('section_title') or '-'} | {content}")
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": "منابع:\n" + "\n".join(lines)
             + f"\n\nدقیقاً {count} سؤال درک مطلب از همین منابع بنویس."},
        ]
        try:
            text = self._call_provider(messages).strip()
        except Exception as e:  # noqa: BLE001 -- a broken quiz must not break chat
            log.warning("primary comprehension questions failed: %s: %s",
                        type(e).__name__, e)
            text = ""
        if not text:
            return Answer(
                text=_quiz_generation_failed_text(),
                grounding_status="quiz_unavailable",
                evidence={"sources": public_sources},
                answer_meta={**base_meta, "grounding_status": "quiz_unavailable"},
                billable=False)
        return Answer(text=text, grounding_status="grounded",
                      evidence={"sources": public_sources},
                      answer_meta=base_meta, billable=True)

    def direct_answer(self, scope, turn) -> Answer:
        """Follow-up answer built from the chat history, skipping retrieval."""
        text = _turn_text(turn)
        history = _turn_history(turn)
        notes = _turn_notes(turn)
        base_meta = {"question_type": "followup", "depth": "brief",
                     "grounding_status": "direct", "mode": "primary"}
        messages = self._direct_messages(scope, text, history, notes)
        raw = self._call_provider(messages).strip()
        if not raw:
            return Answer(text="نتوانستم جواب بدهم؛ لطفاً دوباره تلاش کن.",
                          grounding_status="direct", evidence={"sources": []},
                          answer_meta=base_meta, provider_calls=1)
        return Answer(text=raw, grounding_status="direct",
                      evidence={"sources": []}, answer_meta=base_meta,
                      billable=True, provider_calls=1)

    def _write_guard(self, scope, kind: str, question: Optional[str] = None,
                     fallback: Optional[str] = None):
        """Warm, model-written guard reply. Returns (text, provider_calls).
        Falls back to `fallback` (or the kind's fixed string) on failure — a
        refusal must always be deliverable."""
        try:
            text = self._call_provider(
                self._guard_messages(scope, kind, question)).strip()
            if text:
                return text, 1
        except Exception as e:  # noqa: BLE001 -- a refusal must stay deliverable
            log.warning("primary guard(%s) failed, using fixed text: %s: %s",
                        kind, type(e).__name__, e)
        return (fallback or _GUARD_FALLBACK.get(kind)
                or _GUARD_FALLBACK["unrelated"]), 0

    def guard_answer(self, scope, kind: str, question: Optional[str] = None) -> Answer:
        """Warm, model-written guard reply (greeting / other subject / roadmap
        request). Falls back to a fixed string if the provider fails."""
        status = kind if kind in ("unrelated", "off_subject") else "clarify"
        base_meta = {"question_type": "followup", "depth": "brief",
                     "grounding_status": status, "mode": "primary"}
        text, calls = self._write_guard(scope, kind, question)
        return Answer(text=text, grounding_status=status,
                      evidence={"sources": []}, answer_meta=base_meta,
                      billable=False, provider_calls=calls)

    # ---- answer -----------------------------------------------------------
    def answer(self, scope, turn) -> Answer:
        text = _turn_text(turn)
        query = _turn_query(turn)
        history = _turn_history(turn)
        notes = _turn_notes(turn)
        if not text:
            return Answer(text="سؤالت را بنویس تا از کتاب برایت توضیح بدهم.",
                          grounding_status="clarify",
                          answer_meta={"question_type": "conceptual", "depth": "brief",
                                       "grounding_status": "clarify", "mode": "primary"})
        result = self._search(scope, query)
        base_meta = {"question_type": "conceptual", "depth": "standard",
                     "grounding_status": "insufficient", "mode": "primary"}
        if result is None or result.action == "clarify":
            reason = result.reason if result is not None else None
            kind = "off_subject" if reason == "subject_mismatch" else "clarify"
            guard_text, calls = self._write_guard(
                scope, kind, question=text, fallback=_clarify_text(reason))
            return Answer(text=guard_text, grounding_status="clarify",
                          evidence={"sources": []},
                          answer_meta={**base_meta, "grounding_status": "clarify"},
                          provider_calls=calls)
        if result.action != "answer" or not result.hits:
            reason = str(getattr(result, "reason", "") or "")
            if "missing_required_figure" in reason or "unusable_required_figure" in reason:
                missing_key = (
                    "unusable_required_figure"
                    if "unusable_required_figure" in reason
                    else "missing_required_figure"
                )
                return Answer(
                    text=_MISSING_FIGURE_TEXT,
                    grounding_status="insufficient",
                    evidence={"sources": []},
                    next_actions=[dict(_UPLOAD_IMAGE_ACTION)],
                    answer_meta={**base_meta, "missing_evidence": missing_key, "grounding_status": "insufficient"},
                )
            guard_text, calls = self._write_guard(scope, "insufficient", question=text)
            return Answer(
                text=guard_text,
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta=base_meta, provider_calls=calls)
        sources = self._sources_from_result(result, scope, release=self.release)
        if not sources:
            guard_text, calls = self._write_guard(
                scope, "insufficient", question=text,
                fallback="برای این سؤال منبع تأییدشده‌ای با شماره صفحه در کتاب پایه پیدا نشد.")
            return Answer(
                text=guard_text,
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta=base_meta, provider_calls=calls)
        problem = self._required_evidence_problem(result, sources)
        if problem:
            if problem in ("missing_required_figure", "unusable_required_figure"):
                return Answer(
                    text=_MISSING_FIGURE_TEXT,
                    grounding_status="insufficient",
                    evidence={"sources": []},
                    next_actions=[dict(_UPLOAD_IMAGE_ACTION)],
                    answer_meta={**base_meta, "missing_evidence": problem, "grounding_status": "insufficient"},
                )
            guard_text, calls = self._write_guard(
                scope, "insufficient", question=text,
                fallback=("برای پاسخ قطعی به این سؤال، متن کامل یا شکل لازم کتاب در دسترس نیست؛ "
                          "لطفاً صفحه یا بخش را دقیق‌تر بگو."))
            return Answer(
                text=guard_text,
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta={**base_meta, "missing_evidence": problem,
                             "grounding_status": "insufficient"},
                provider_calls=calls)
        messages = self._messages(scope, text, history, sources, notes=notes)
        source_chars = sum(len(s.get("content") or "") for s in sources)
        if source_chars > PROMPT_SOURCE_BUDGET:
            guard_text, calls = self._write_guard(
                scope, "insufficient", question=text,
                fallback=("منبع این سؤال برای پاسخ قطعی بیش از حد طولانی است؛ "
                          "لطفاً صفحه یا بخش را دقیق‌تر بگو."))
            return Answer(
                text=guard_text,
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta={**base_meta, "missing_evidence": "prompt_budget",
                             "grounding_status": "insufficient"},
                provider_calls=calls)
        raw_answer, problem, calls = self._ask_with_citations(messages, len(sources))
        if not raw_answer:
            return Answer(text="پاسخی از معلم دریافت نشد؛ لطفاً دوباره تلاش کن.",
                          grounding_status="insufficient",
                          evidence={"sources": []}, answer_meta=base_meta,
                          provider_calls=calls)
        if problem is not None and problem != "citation_missing":
            return Answer(
                text="پاسخ با متن کتاب تطبیق داده نشد؛ لطفاً سؤال را دقیق‌تر بپرس "
                     "یا نام بخش کتاب را مشخص کن.",
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta=base_meta, provider_calls=calls)
        public_sources = [
            {k: v for k, v in s.items() if not k.startswith("_")}
            for s in sources
        ]
        evidence = {"sources": public_sources}
        suggestion = None
        if self.learning_enabled:
            topic, meta_only = resolve_primary_topic(scope, sources, self.release)
            if not meta_only and is_roadmap_topic_worthy(text):
                suggestion = {
                    "title": (f"درس‌نامه: {topic[:60]}" if topic
                              else _suggestion_title(text)),
                    "subject": SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
                    "closing_line": "", "reason_code": "primary_learning",
                    "reason": "پیشنهاد درس‌نامه برای تمرین بیشتر",
                }
        meta = {**base_meta, "grounding_status": "grounded"}
        if problem == "citation_missing":
            meta["citation_missing"] = True
        return Answer(
            text=raw_answer, grounding_status="grounded", evidence=evidence,
            next_actions=[], answer_meta=meta,
            roadmap_suggestion=suggestion, billable=True, provider_calls=calls)

    # ---- quick_check: ask the student one question (V1 parity) -------------
    @staticmethod
    def _first_valid_question(quiz, chunks, difficulty):
        """The first answerable question, or None. Rejects malformed options and
        a correct option that is not grounded in the given chunks."""
        chunk_vocab = set()
        for chunk in chunks:
            chunk_vocab |= _quiz_tokens(chunk.get("text") or "")
        for raw in (quiz or {}).get("questions") or []:
            if not isinstance(raw, dict):
                continue
            options = [str(o).strip() for o in (raw.get("options") or []) if str(o).strip()]
            try:
                correct = int(raw.get("correct_index"))
            except (TypeError, ValueError):
                continue
            text = str(raw.get("question") or "").strip()
            if not text or len(options) != 4 or not 0 <= correct < len(options):
                continue
            if chunk_vocab and not (_quiz_tokens(options[correct]) & chunk_vocab):
                log.warning("primary quiz question rejected: correct option not "
                            "grounded in given chunks: %r", options[correct][:80])
                continue
            valid_ids = {c["chunk_id"] for c in chunks}
            return {
                "question": text, "options": options, "correct_index": correct,
                "explanation": str(raw.get("explanation") or "").strip(),
                "difficulty": str(raw.get("difficulty") or difficulty),
                "source_chunk_ids": [i for i in (raw.get("source_chunk_ids") or [])
                                     if i in valid_ids],
                "status": "asked", "selected_index": None,
            }
        return None

    def quiz_reply(self, scope, sources: List[Dict], difficulty: str = "medium",
                   topic: str = "") -> Answer:
        """Build ONE multiple-choice question about `topic` from book sources.

        Preferred sources are the previous grounded answer's evidence (the
        service passes them only when the newest AI turn IS that grounded
        answer). With none — a direct answer or no previous book turn — it
        searches the scoped book for `topic` fresh instead of refusing.
        """
        topic = (topic or "").strip()
        base_meta = {"question_type": "quick_check", "depth": "brief",
                     "grounding_status": "quiz_unavailable", "mode": "primary"}
        public_sources = [{k: v for k, v in s.items() if not k.startswith("_")}
                          for s in (sources or [])]
        chunks = _quiz_chunks(sources)
        if not chunks and topic:
            try:
                result = self._search(scope, topic)
                fresh = []
                if (result is not None and result.action == "answer"
                        and result.hits):
                    fresh = self._sources_from_result(
                        result, scope, release=self.release)
                public_sources = [{k: v for k, v in s.items()
                                   if not k.startswith("_")} for s in fresh]
                chunks = _quiz_chunks(fresh)
            except Exception as e:  # noqa: BLE001 -- quiz must not break chat
                log.warning("primary quiz fresh retrieval failed: %s: %s",
                            type(e).__name__, e)
                public_sources, chunks = [], []
        if not chunks:
            text = (_quiz_no_source_text(topic) if topic
                    else _QUIZ_NEED_TOPIC_TEXT)
            return Answer(text=text, grounding_status="quiz_unavailable",
                          evidence={"sources": []}, answer_meta=base_meta,
                          billable=False)
        hint = ("یک سؤال کمی سخت‌تر که کمی فکر لازم دارد از همین منابع بساز."
                if difficulty == "hard"
                else "یک سؤال کوتاه در حد فهم مطلب از همین منابع بساز.")
        topic = (topic or "").strip()
        request = (f'موضوعِ دقیقی که باید دربارهٔ آن سؤال بسازی: «{topic}». {hint} '
                   'اگر chunkها بخش‌های دیگری هم دارند که به این موضوع مربوط نیستند، '
                   'از آن‌ها سؤال نساز.') if topic else hint
        system = self.prompt_cfg.get("quiz_system") or _DEFAULT_PROMPT["quiz_system"]
        schema = (self.prompt_cfg.get("quiz_schema_hint")
                  or _DEFAULT_PROMPT["quiz_schema_hint"])
        payload = {
            "num_questions": 1, "role": "student", "user_request": request,
            "roadmap_item": {
                "title": topic or SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
                "difficulty": difficulty,
            },
            "rag_context": {"chunks": chunks},
            "output_schema": schema,
        }
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        calls, question = 0, None
        try:
            raw = self._call_provider(messages)
            calls = 1
            parsed = _parse_json_object(raw)
            if isinstance(parsed, dict):
                question = self._first_valid_question(parsed, chunks, difficulty)
        except Exception as e:  # noqa: BLE001 -- a broken quiz must not break chat
            log.warning("primary quiz generation failed: %s: %s", type(e).__name__, e)
        if question is None:
            return Answer(text=_quiz_generation_failed_text(),
                          grounding_status="quiz_unavailable",
                          evidence={"sources": public_sources},
                          answer_meta=base_meta, billable=False,
                          provider_calls=calls)
        return Answer(text=question["question"], grounding_status="quiz",
                      evidence={"sources": public_sources},
                      answer_meta={**base_meta, "grounding_status": "quiz"},
                      quiz=question, billable=True, provider_calls=calls)

    # ---- structured TeachingV1 helpers ------------------------------------
    def retrieve_for_teaching(self, scope, query: str) -> List[Dict]:
        """Return verified, printed-page sources strictly within `scope`."""
        result = self._search(scope, query)
        if result is None or result.action != "answer" or not result.hits:
            return []
        return self._sources_from_result(result, scope, release=self.release)

    def generate_teaching_card_json(
        self,
        scope,
        *,
        question_text: str,
        sources: List[Dict],
        tone_guidance: str = "",
        first_name: str = "",
        focus_text: str = "",
        history: Optional[List[Dict]] = None,
        notes: Optional[List[str]] = None,
    ) -> str:
        """Ask the primary model for one cited TeachingV1 card JSON object."""
        sources_block = "\n\n".join(
            f"[{i}] صفحه {s.get('page_start')} کتاب {s.get('book_id')}:\n{s.get('content', '')}"
            for i, s in enumerate(sources, start=1)
        )
        tmpl_text = self.prompt_cfg.get("teaching_template") or (
            "تو معلم مهربان دبستان هستی. فقط از منابع زیر JSON بساز:\n"
            '{"title":"...","steps":[{"body":"...[1]","source_indices":[1]}],"final":"...","suggestions":[]}\n'
            "لحن: $tone_guidance\nنام دانش‌آموز: $first_name\n$focus_text\nمنابع:\n$sources\n"
        )
        system = Template(tmpl_text).safe_substitute(
            grade_label=GRADE_LABELS.get(str(scope.grade), str(scope.grade)),
            subject_label=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
            tone_guidance=tone_guidance,
            first_name=first_name,
            focus_text=focus_text,
            sources=sources_block,
        )
        notes_text = _notes_block(notes)
        if notes_text:
            system = f"{system}\n\n{notes_text}"
        messages = [{"role": "system", "content": system}]
        for item in (history or [])[-8:]:
            role = item.get("role", "user")
            content = item.get("content", "")
            if content:
                messages.append({"role": role, "content": str(content)})
        messages.append({"role": "user", "content": question_text})
        return self._call_provider(messages)

    # ---- buffered stream --------------------------------------------------
    def stream(self, scope, turn) -> Iterator[Dict]:
        """Yield tutor-style frames; the scientific text is computed and
        citation-validated BEFORE any token is emitted (buffered stream)."""
        yield {"event": "status", "phase": "understanding"}
        yield {"event": "status", "phase": "searching"}
        answer = self.answer(scope, turn)
        yield {"event": "status", "phase": "writing"}
        yield {"event": "token", "delta": answer.text}
        yield {"event": "done",
               "user": {"author": "user", "text": _turn_text(turn)},
               "ai": answer.to_chat_dict(),
               "answer": answer.to_dict()}
