#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 tutor: independent grade-aware prompt, citation-validated answers.

The tutor answers only from the sealed Primary release within the learner's
fixed scope. It never invokes V1 prompts or retrieval, and every scientific
answer must cite an existing source index whose printed page is verified.
"""
import base64
import re
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Dict, Iterator, List, Optional

from ai.primary.paths import PRIMARY_OUTPUT_ROOT
from ai.primary.retrieve import SearchResult, search as primary_search
from backend.app.services.primary.access import SUBJECT_LABELS, GRADE_LABELS

PROMPT_PATH = Path(__file__).resolve().parents[4] / "ai" / "primary" / "prompts" / "tutor.yaml"
_CITATION_RE = re.compile(r"\[(\d+)\]|منبع\s*[:\-]?\s*(\d+)")
_DEFAULT_PROMPT = {
    "version": "primary_tutor_v1",
    "grade_bands": {
        "3-4": {"label": "سوم و چهارم دبستان",
                "guidance": "با جمله‌های کوتاه و ساده و یک راهنمایی در هر گام پاسخ بده."},
        "5-6": {"label": "پنجم و ششم دبستان",
                "guidance": "با دلیل و یک مثال متناسب با سطح کتاب توضیح بده."},
    },
    "system_template": (
        "تو معلم دبستان هستی. فقط از منابع همین کتاب استفاده کن.\n"
        "پایه: $grade_label\nدرس: $subject_label\nکتاب: $book_label\n"
        "راهنمای پایه: $guidance\nقوانین:\n"
        "- هر ادعای علمی را با [1] یا [2] مستند کن.\n"
        "- پاسخ پرسش باز را با «پاسخ نمونه:» مشخص کن.\n"
        "- اگر منبع کافی نیست بگو در کتاب پیدا نکردم.\n\nمنابع:\n$sources\n"
    ),
}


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


def _default_provider(messages: List[Dict]) -> str:
    from ai.rag.clients import chat
    return chat(messages, max_tokens=700, temperature=0.2, strict=True)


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
    billable: bool = False
    provider_calls: int = 0
    charged: int = 0

    def to_dict(self) -> Dict:
        return {
            "text": self.text, "grounding_status": self.grounding_status,
            "evidence": self.evidence, "next_actions": self.next_actions,
            "answer_meta": self.answer_meta,
            "roadmap_suggestion": self.roadmap_suggestion,
            "billable": self.billable, "provider_calls": self.provider_calls,
            "charged": self.charged,
        }

    def to_chat_dict(self) -> Dict:
        return {
            "author": "ai", "text": self.text,
            "answer_meta": self.answer_meta, "evidence": self.evidence,
            "next_actions": self.next_actions,
            "suggested_roadmap": self.roadmap_suggestion,
        }


def _turn_text(turn) -> str:
    if isinstance(turn, dict):
        return str(turn.get("text") or "").strip()
    return str(getattr(turn, "text", "") or "").strip()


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


_MISSING_FIGURE_TEXT = (
    "برای اینکه این تمرین را دقیق و درست توضیح بدهم، باید شکل کتابت را ببینم؛ "
    "لطفاً یک عکس از همین صفحهٔ کتابت بفرست تا قدم‌به‌قدم با هم حلش کنیم!"
)
_UPLOAD_IMAGE_ACTION = {"type": "upload_image", "label": "ارسال عکس از صفحهٔ کتاب"}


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

    def _messages(self, scope, text: str, history: List[Dict], sources: List[Dict]):
        band = "3-4" if str(scope.grade) in ("3", "4") else "5-6"
        bands = self.prompt_cfg.get("grade_bands") or {}
        band_cfg = bands.get(band) or bands.get("3-4") or {}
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

    # ---- answer -----------------------------------------------------------
    def answer(self, scope, turn) -> Answer:
        text = _turn_text(turn)
        history = _turn_history(turn)
        if not text:
            return Answer(text="سؤالت را بنویس تا از کتاب برایت توضیح بدهم.",
                          grounding_status="clarify",
                          answer_meta={"question_type": "conceptual", "depth": "brief",
                                       "grounding_status": "clarify", "mode": "primary"})
        result = self._search(scope, text)
        base_meta = {"question_type": "conceptual", "depth": "standard",
                     "grounding_status": "insufficient", "mode": "primary"}
        if result is None or result.action == "clarify":
            reason = result.reason if result is not None else None
            return Answer(text=_clarify_text(reason), grounding_status="clarify",
                          evidence={"sources": []}, answer_meta={**base_meta, "grounding_status": "clarify"})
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
            return Answer(
                text="در کتاب‌های پایه خودت برای این سؤال مطلب کافی پیدا نکردم. "
                     "می‌توانی بخش یا صفحه کتاب را دقیق‌تر بگویی؟",
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta=base_meta)
        sources = self._sources_from_result(result, scope, release=self.release)
        if not sources:
            return Answer(
                text="برای این سؤال منبع تأییدشده‌ای با شماره صفحه در کتاب پایه پیدا نشد.",
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta=base_meta)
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
            return Answer(
                text="برای پاسخ قطعی به این سؤال، متن کامل یا شکل لازم کتاب در دسترس نیست؛ "
                     "لطفاً صفحه یا بخش را دقیق‌تر بگو.",
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta={**base_meta, "missing_evidence": problem, "grounding_status": "insufficient"})
        messages = self._messages(scope, text, history, sources)
        source_chars = sum(len(s.get("content") or "") for s in sources)
        if source_chars > 9000:
            return Answer(
                text="منبع این سؤال برای پاسخ قطعی بیش از حد طولانی است؛ لطفاً صفحه یا بخش را دقیق‌تر بگو.",
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta={**base_meta, "missing_evidence": "prompt_budget", "grounding_status": "insufficient"})
        try:
            raw_answer = self._call_provider(messages).strip()
        except Exception:
            raise
        if not raw_answer:
            return Answer(text="پاسخی از معلم دریافت نشد؛ لطفاً دوباره تلاش کن.",
                          grounding_status="insufficient",
                          evidence={"sources": []}, answer_meta=base_meta,
                          provider_calls=1)
        valid, _ = self._validate_citations(raw_answer, len(sources))
        if not valid:
            return Answer(
                text="پاسخ با متن کتاب تطبیق داده نشد؛ لطفاً سؤال را دقیق‌تر بپرس "
                     "یا نام بخش کتاب را مشخص کن.",
                grounding_status="insufficient", evidence={"sources": []},
                answer_meta=base_meta, provider_calls=1)
        public_sources = [
            {k: v for k, v in s.items() if not k.startswith("_")}
            for s in sources
        ]
        evidence = {"sources": public_sources}
        suggestion = None
        if self.learning_enabled:
            suggestion = {
                "title": f"درس‌نامه: {text[:60]}",
                "subject": SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
                "closing_line": "", "reason_code": "primary_learning",
                "reason": "پیشنهاد درس‌نامه برای تمرین بیشتر",
            }
        return Answer(
            text=raw_answer, grounding_status="grounded", evidence=evidence,
            next_actions=[], answer_meta={**base_meta, "grounding_status": "grounded"},
            roadmap_suggestion=suggestion, billable=True, provider_calls=1)

    # ---- buffered stream --------------------------------------------------
    def stream(self, scope, turn) -> Iterator[Dict]:
        """Yield tutor-style frames; the scientific text is computed and
        citation-validated BEFORE any token is emitted (buffered stream)."""
        yield {"event": "status", "phase": "understanding"}
        answer = self.answer(scope, turn)
        yield {"event": "status", "phase": "writing"}
        yield {"event": "token", "delta": answer.text}
        yield {"event": "done",
               "user": {"author": "user", "text": _turn_text(turn)},
               "ai": answer.to_chat_dict(),
               "answer": answer.to_dict()}
