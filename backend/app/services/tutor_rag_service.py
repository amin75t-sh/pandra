#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tutor RAG boundary: turn a student's question (scoped to one subject) into a
textbook-grounded Persian answer.

This is the ONLY seam that touches the AI provider for the tutor flow. It reuses
the project's existing retrieval stack end-to-end:
  query normalizer  -> retrieval queries
  subject collection -> ChromaStore (never mixes subjects)
  retrieve_multi     -> BGE-M3 embeddings + bge-reranker
  answer             -> Qwen chat, grounded strictly in the retrieved chunks

If retrieval finds nothing usable we return a useful Persian "not found in the
book" reply with grounding_status='insufficient' instead of letting the model
fabricate textbook facts. Provider 429 (RateLimitError) and URLError propagate to
the route, which maps them to the structured error envelope.
"""
import json
import os
import re
from typing import Tuple, Dict, Any, List, Optional

from ai.rag.query_normalizer import normalize_query
from ai.rag.quiz_generator import generate_quiz
from ai.rag.retrieve import (retrieve_multi, retrieve_topic, answer, answer_stream,
                             answer_direct, answer_direct_stream,
                             answer_image_teaching,
                             answer_guard, answer_guard_stream)
from ai.rag.clients import RERANK_DISABLED
from ai.index.vector_store import get_store, COLLECTION
from ai.config import get_collection_for_subject
from ai.config.grades import grade_scope, mentioned_grade, scoped_books
from ai.rag.page_range import detect_page_range, page_window
from ai.config.paths import OUTPUT_DIR
from ai.config.books import get_book_meta
from backend.app.config import settings
from ai.common.logging import get_logger

log = get_logger("backend.tutor_rag")

# chunk_id -> {"path": "<book_id>/<file>.png", "caption": "..."} for the small,
# hand-curated set of chunks a figure has been cropped for (ai/cli/extract_figures.py).
# Not every chunk has one; this is a targeted addition, not corpus-wide coverage.
_FIGURE_MANIFEST_PATH = os.path.join(OUTPUT_DIR, "figures", "manifest.json")
# Path -> {"description", ...}, produced offline by ai/cli/describe_figures.py.
# Optional: until it exists (or for a crop the model could not read) the caption
# falls back to the page/book attribution.
_DESCRIPTIONS_PATH = os.path.join(OUTPUT_DIR, "figures", "descriptions.json")
_figure_manifest_cache: Optional[Dict[str, dict]] = None
_descriptions_cache: Optional[Dict[str, dict]] = None
_descriptions_mtime: Optional[float] = None

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_PAGE_NAME_RE = re.compile(r"^p(\d+)\.png$")


def _figure_manifest() -> Dict[str, dict]:
    """Chunk -> figure map. Any unreadable shape degrades to no figures:
    answering must never depend on this file being well-formed."""
    global _figure_manifest_cache
    if _figure_manifest_cache is None:
        try:
            with open(_FIGURE_MANIFEST_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        _figure_manifest_cache = data if isinstance(data, dict) else {}
    return _figure_manifest_cache


def _figure_descriptions() -> Dict[str, dict]:
    """Vision-written captions by crop path, reloaded when the file changes.

    Missing or malformed JSON is not an error: the feature degrades to the
    deterministic page caption, so a half-written file never breaks answering.
    """
    global _descriptions_cache, _descriptions_mtime
    try:
        mtime = os.path.getmtime(_DESCRIPTIONS_PATH)
    except OSError:
        return {}
    if _descriptions_cache is not None and mtime == _descriptions_mtime:
        return _descriptions_cache
    try:
        with open(_DESCRIPTIONS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    _descriptions_cache = data if isinstance(data, dict) else {}
    _descriptions_mtime = mtime
    return _descriptions_cache


def _figure_caption(path: str, description: str) -> str:
    """Page/book attribution from the manifest path; never from the model."""
    book_id, _, fname = path.partition("/")
    meta = get_book_meta(book_id=book_id) or {}
    # get_book_meta falls back to the primary book for an unknown id; borrowing
    # its title would attribute this crop to the wrong book, so keep the id.
    if meta.get("book_id") != book_id:
        meta = {}
    book = meta.get("book") or book_id
    match = _PAGE_NAME_RE.match(fname)
    where = (f"صفحهٔ {match.group(1).translate(_FA_DIGITS)} — {book}"
             if match else book)
    grade = meta.get("grade_label")
    if grade:
        where = f"{where}، {grade}"
    desc = (description or "").strip()
    return f"{desc} ({where})" if desc else f"برشی از {where}"


def _description_text(raw) -> str:
    """Accept the documented {"description": ...} shape and a bare string."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        value = raw.get("description")
        return value if isinstance(value, str) else ""
    return ""


def _figure_entries(sources: List[dict]) -> List[dict]:
    """One entry per unique crop among the cited sources, keyed to its source.

    Dedupe by path, not chunk id: several chunks can share a page, and the same
    crop must never be shown twice. Entries whose manifest value is not a dict
    with a string path are skipped rather than trusted.
    """
    manifest = _figure_manifest()
    if not manifest:
        return []
    descriptions = _figure_descriptions()
    by_path: Dict[str, dict] = {}
    for index, source in enumerate(sources, start=1):
        if not isinstance(source, dict):
            continue
        entry = manifest.get(source.get("chunk_id"))
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        if not isinstance(path, str) or not path:
            continue
        if path in by_path:
            # Several chunks can share one page crop. Keep every source index:
            # the answer may cite only the second chunk on that page.
            by_path[path]["source_indices"].append(index)
            continue
        description = _description_text(descriptions.get(path))
        by_path[path] = {
            "source_index": index,
            "source_indices": [index],
            "path": path,
            "caption": _figure_caption(path, description),
            "url": f"{settings.PUBLIC_BASE_URL}/media/figures/{path}",
        }
    return list(by_path.values())


def _ref_indices(match: re.Match) -> List[int]:
    """Extract 1-based source numbers from a single `_SOURCE_REF_RE` match."""
    body = match.group(1) or match.group(2) or ""
    found: List[int] = []
    for part in _REF_SPLIT_RE.split(body):
        part = _REF_WORD_RE.sub("", part.strip())
        if not part:
            continue
        try:
            found.append(int(part.translate(_PERSIAN_DIGITS)))
        except ValueError:
            continue
    return found


def _cited_indices(block: str) -> set:
    """Source numbers cited in one paragraph, ASCII or Persian digits."""
    found = set()
    for match in _SOURCE_REF_RE.finditer(block):
        found.update(_ref_indices(match))
    return found


def _markdown_alt(caption: str) -> str:
    """Escape what would terminate an image alt: the model's words ride there."""
    return caption.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _insert_figures(text: str, entries: List[dict]) -> str:
    """Insert each entry's image markdown after the first paragraph citing it.

    An entry whose source the answer never cites is dropped: an unexplained
    image at the end of a reply is exactly what this replaces. A cited figure
    in a text without blank-line paragraphs becomes its own trailing block.
    """
    if not text or not entries:
        return text
    blocks = text.split("\n\n")
    by_block: Dict[int, List[dict]] = {}
    for entry in entries:
        indices = set(entry.get("source_indices") or [entry["source_index"]])
        index = next((i for i, block in enumerate(blocks)
                      if indices & _cited_indices(block)), None)
        if index is not None:
            by_block.setdefault(index, []).append(entry)
    if not by_block:
        return text
    out: List[str] = []
    for i, block in enumerate(blocks):
        out.append(block)
        for entry in by_block.get(i, []):
            out.append(f"![{_markdown_alt(entry['caption'])}]({entry['url']})")
    return "\n\n".join(out)


# The model writes «[منبع ۳]», «[منبع ۱، ۲، ۳]», «[منبع ۱، منبع ۴]»,
# «[منبع ۱ و ۲]», «[منابع ۱ و ۲]», «[منبع شماره ۱]», and occasionally
# parentheses «(منبع ۱)». Matching only the bare bracket/comma form caused
# validly cited answers to look uncited and drop their sources (or get
# withheld). Every accepted variant is normalized back to «[منبع 1، 2]» so the
# frontend superscript renderer always recognizes it.
_REF_BODY = (
    r"(?:منبع|منابع)\s*(?:شمارهٔ?\s*)?"
    r"([0-9۰-۹]+(?:\s*(?:[،,]|و)\s*(?:(?:منبع|شمارهٔ?)\s*)?[0-9۰-۹]+)*)"
)
_SOURCE_REF_RE = re.compile(
    rf"(?:\[\s*{_REF_BODY}\s*\]|\(\s*{_REF_BODY}\s*\))")
_REF_SPLIT_RE = re.compile(r"(?:[،,]|\s*و\s*)")
# Strips repeated leading "منبع" / "شماره" words from one split part before int-parsing.
_REF_WORD_RE = re.compile(r"^(?:(?:منبع|شمارهٔ?)\s*)+")


# ---- quiz grounding guard ---------------------------------------------------
# The quiz prompt (ai/rag/quiz_generator.py SYS) tells the model to use ONLY
# rag_context.chunks — but nothing downstream checked that it actually did.
# Seen live: given chunks that were pure "identify وابسته پیشین/پسین" grammar
# exercises (which happen to open with the lesson title "خوان هشتم"), the model
# asked what the character «شغاد» symbolizes — a real, well-known comprehension
# question about that lesson, just not one answerable from the given text. The
# lesson title alone gave enough incidental token overlap to pass a naive
# question-text check, so this checks the CORRECT OPTION's own vocabulary
# instead: that's the actual factual claim being asserted, and distractor
# options are expected to diverge from the text (that's what makes them
# distractors), so only the answer being asserted true needs to be grounded.
_CHAR_FOLD = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})
_WORD_RE = re.compile(r"[\w؀-ۿ‌]+", re.UNICODE)
_QUIZ_STOPWORDS = {
    "از", "به", "با", "در", "را", "و", "یا", "یک", "این", "آن", "که", "است",
    "هست", "می", "های", "ها", "چه", "کدام", "کدامیک", "کسانی", "چیست", "چگونه",
    "برای", "بر", "تا", "نیز", "هم", "شود", "کند", "کرد", "شد", "بود",
}


def _quiz_tokens(text: str) -> set[str]:
    normalized = str(text or "").translate(_CHAR_FOLD).replace("‌", " ").casefold()
    tokens = {t.strip("؟،؛:!.()[]{}«»\"'") for t in _WORD_RE.findall(normalized)}
    return {t for t in tokens if len(t) > 1 and t not in _QUIZ_STOPWORDS}
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def _insufficient_message(subject: str) -> str:
    return (f"در کتاب‌های «{subject}» مطلبی که مستقیماً به این پرسش پاسخ دهد پیدا نکردم. "
            "لطفاً پرسش را کمی دقیق‌تر یا با واژه‌های کتاب درسی بیان کن تا بتوانم از روی "
            "متن کتاب برایت توضیح دهم.")


def _off_subject_message(subject: str, detected: Optional[str] = None) -> str:
    """Guard reply when a real academic question belongs to a DIFFERENT subject
    than the one the chat is scoped to. Points the student back to this subject
    (or to switch the subject at the top), naming the likely subject when known."""
    if detected and detected != subject:
        return (f"این پرسش به درس «{subject}» مربوط نمی‌شود؛ به نظر می‌رسد به درس «{detected}» "
                "مربوط است. لطفاً سؤالت را از همین درس بپرس، یا از بالای صفحه درسِ درست را انتخاب کن.")
    return (f"این پرسش به درس «{subject}» مربوط نمی‌شود. لطفاً سؤالِ درستی از همین درس بپرس، "
            "یا از بالای صفحه درسِ مناسب را انتخاب کن.")


def _unrelated_message(subject: str) -> str:
    """Guard reply when the message is not a high-school textbook question at all
    (code requests, chit-chat, personal asks). Keeps the chat on task."""
    return (f"این گفتگو فقط برای پرسش‌های درسیِ «{subject}» است و این پیام به محتوای درسی مربوط نیست. "
            f"لطفاً سؤالی از درس «{subject}» بپرس.")


_QUIZ_REQUEST_HINT = {
    "medium": "یک سؤال کوتاه در حد فهم مطلب از همین منابع بپرس.",
    "hard": "یک سؤال کمی سخت‌تر که نیاز به تحلیل دارد از همین منابع بپرس.",
}


def _quiz_need_topic_message(subject: str) -> str:
    """Shown when the learner asked for a quiz but named no topic and there is
    no previous grounded answer to take one from."""
    return (f"از کدوم مبحث یا کدوم صفحهٔ کتاب «{subject}» سؤال بپرسم؟ "
            "اسم مبحث یا شمارهٔ صفحه را بگو تا یک سؤال چهارگزینه‌ای از همان بخش بسازم.")


def _quiz_no_source_message(topic: str) -> str:
    """The topic is known but a fresh search of the book for it found nothing."""
    return (f"برای مبحث «{topic}» در کتاب منبعی پیدا نکردم که بشه ازش سؤال ساخت؛ "
            "اسم مبحث یا شمارهٔ صفحه را دقیق‌تر بگو.")


def _quiz_generation_failed_message() -> str:
    """Book chunks were found but the generated question failed validation."""
    return ("نتوانستم از این بخش سؤال مطمئنی بسازم؛ یک بار دیگر امتحان کن، "
            "یا اسم بخش یا صفحهٔ کتاب را دقیق‌تر بگو.")


def _quiz_chunks(sources) -> List[Dict]:
    return [{"chunk_id": s.get("chunk_id"), "text": s.get("content") or "",
             "book": s.get("book"), "grade": s.get("grade"),
             "chapter": s.get("chapter"), "page_start": s.get("page_start")}
            for s in (sources or []) if (s.get("content") or "").strip()]


def _roadmap_ack_message(topic: str) -> str:
    """Persian reply to an explicit roadmap request. Nothing is built yet: the
    suggestion card under it (status=pending, reason «user_request») opens the
    price sheet, and the build starts only once the learner confirms there."""
    return (f"حتماً! می‌تونم یه درسنامهٔ گام‌به‌گام برای «{topic}» برات بسازم. "
            "هزینه‌اش رو ببین؛ اگه موافق بودی تأیید کن تا بسازمش.")


class TutorRagService:
    """Subject-scoped, textbook-grounded answering for the tutor chat."""

    # Question types that ask for a whole topic rather than one fact. The intent
    # router already labels them (question_type/answer_depth); retrieval used to
    # ignore that and answer «مثلثات» from the same 5 chunks as a point question.
    TOPIC_QUESTION_TYPES = {"broad_learning"}
    TOPIC_DEPTHS = {"deep"}
    # A calculation or a follow-up is narrow by nature, whatever it looks like.
    POINT_QUESTION_TYPES = {"calculation", "followup"}
    # The router labels «مثلثات را توضیح بده» broad_learning but the bare word
    # «مثلثات» only conceptual — yet a bare topic name is the *most* topic-shaped
    # ask there is. A short message with no interrogative marker is one.
    MAX_TOPIC_WORDS = 3
    QUESTION_MARKERS = ("?", "؟", "چیست", "چیه", "چرا", "چگونه", "چطور", "کدام",
                        "آیا", "چند", "حساب", "محاسبه", "حل ")

    def __init__(self, store=None, top_k: Optional[int] = None,
                 n_dense: Optional[int] = None, topic_top_k: Optional[int] = None,
                 topic_n_dense: Optional[int] = None):
        self._store = store          # injected store (tests) always wins
        self.top_k = top_k if top_k is not None else settings.TUTOR_RAG_TOP_K
        self.n_dense = n_dense if n_dense is not None else settings.TUTOR_RAG_N_DENSE
        self.topic_top_k = (topic_top_k if topic_top_k is not None
                            else settings.TUTOR_RAG_TOPIC_TOP_K)
        self.topic_n_dense = (topic_n_dense if topic_n_dense is not None
                              else settings.TUTOR_RAG_TOPIC_N_DENSE)

    def _is_topic_ask(self, plan: Optional[Dict], text: str = "") -> bool:
        """Whether this asks for a whole topic (a chapter) or a single fact."""
        plan = plan or {}
        question_type = plan.get("question_type")
        if question_type in self.POINT_QUESTION_TYPES:
            return False
        if (question_type in self.TOPIC_QUESTION_TYPES
                or plan.get("answer_depth") in self.TOPIC_DEPTHS):
            return True
        text = (text or "").strip()
        if not text or len(text.split()) > self.MAX_TOPIC_WORDS:
            return False
        return not any(marker in text for marker in self.QUESTION_MARKERS)

    def _retrieve(self, subject: str, queries: List[str], rerank_q: str,
                  plan: Optional[Dict], text: str = "",
                  grade: Optional[str] = None,
                  field: Optional[str] = None) -> List[Dict]:
        """Retrieve within THIS subject's collection (never cross-subject), with
        the budget and strategy the router's plan calls for.

        `grade` is the learner's profile grade («دهم», "11", ...). It narrows the
        scope to that grade (see `ai.config.grades.grade_scope`); None keeps
        the subject-only scope.
        `field` is their رشته («علوم تجربی», ...): it narrows to the editions
        that رشته studies (فیزیک of تجربی, not of ریاضی)."""
        store = self._store_for(subject)
        where = {"subject": subject}
        grade_clause, prefer_grade = grade_scope(subject, grade, field)
        if grade_clause:
            where = {"$and": [where, grade_clause]}
        if grade is not None and prefer_grade is None:
            log.warning("tutor retrieval: unrecognised learner grade %r, "
                        "falling back to subject-only scope", grade)
        question_type = (plan or {}).get("question_type")
        if self._is_topic_ask(plan, text):
            return retrieve_topic(queries, store, rerank_query=rerank_q,
                                  n_dense=self.topic_n_dense, k=self.topic_top_k,
                                  where=where, question_type=question_type,
                                  prefer_grade=prefer_grade)
        return retrieve_multi(queries, store, rerank_query=rerank_q,
                              n_dense=self.n_dense, k=self.top_k, where=where,
                              question_type=question_type,
                              collection=self._collection_for(subject),
                              prefer_grade=prefer_grade)

    @staticmethod
    def _asked_grade(subject: str, grade: Optional[str], *texts) -> Optional[str]:
        """The grade to search: one the learner names («شیمی دهم», «شیمی ۱»)
        wins over their profile grade, which is the default."""
        for text in texts:
            named = mentioned_grade(text or "", subject)
            if named:
                return named
        return grade

    def _page_window(self, subject: str, texts, grade: Optional[str],
                     field: Optional[str]):
        """The pages a «۲۰ صفحهٔ اول کتاب» ask names, read from the learner's
        own official book by page number, or None for any other ask. The
        learner's words are checked first, then the router's rewrite (a
        follow-up «ادامه بده» becomes «صفحه ۹ تا ۲۰ را توضیح بده»)."""
        pages = next((p for p in map(detect_page_range, texts) if p), None)
        if pages is None:
            return None
        books = [b for b in scoped_books(subject, grade, field)
                 if b.get("is_official", True)]
        return page_window(self._store_for(subject), books, *pages)

    def _search(self, subject: str, queries: List[str], rerank_q: str,
                plan: Optional[Dict], text: str, original_text: Optional[str],
                grade: Optional[str], field: Optional[str]):
        """(hits, tail): the chunks to answer from, and a line to append after
        the answer («برای ادامه …») when a page range did not fit in one."""
        texts = [t for t in (original_text, text) if t]
        grade = self._asked_grade(subject, grade, *texts)
        window = self._page_window(subject, texts, grade, field)
        if window is None:
            return self._retrieve(subject, queries, rerank_q, plan, text,
                                  grade=grade, field=field), ""
        return window.hits, self._continuation(window)

    @staticmethod
    def _continuation(window) -> str:
        if not window.hits or not window.truncated:
            return ""
        fa = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
        covered = f"{window.first}".translate(fa), f"{window.covered_last}".translate(fa)
        rest = f"{window.covered_last + 1}".translate(fa), f"{window.last}".translate(fa)
        return (f"این توضیح صفحه‌های {covered[0]} تا {covered[1]} کتاب «{window.book}» "
                f"را پوشش داد. برای ادامه بنویس: «صفحه {rest[0]} تا {rest[1]} را توضیح بده».")

    @staticmethod
    def _collection_for(subject: Optional[str]) -> str:
        """The collection name BM25 indexes under. Kept separate from
        `_store_for` because an injected test store has no collection of its
        own, and the lexical index is cached by name."""
        return get_collection_for_subject(subject) or COLLECTION

    def _store_for(self, subject: Optional[str]):
        """Resolve the vector store for a subject's collection. Each subject
        lives in its own collection (chemistry_books, math_books, ...) so a chat
        scoped to شیمی never retrieves from ریاضی. Injected store wins (tests)."""
        if self._store is not None:
            return self._store
        coll = get_collection_for_subject(subject) or COLLECTION
        return get_store(coll)

    def generate_reply(self, subject: str, text: str, role: str = "student",
                       history: Optional[List[Dict]] = None,
                       plan: Optional[Dict] = None,
                       original_text: Optional[str] = None,
                       grade: Optional[str] = None,
                       field: Optional[str] = None,
                       notes: Optional[List[str]] = None) -> Dict[str, Any]:
        """Return {text, grounding_status, sources}. Grounded in `subject`'s
        corpus only. `history` (prior turns as OpenAI-shaped dicts) is threaded
        into the final answer so the model can resolve follow-ups. Raises
        RateLimitError / URLError on provider failure."""
        # 1) normalize + expand the student's question into search queries
        nq = normalize_query(text, subject=subject)
        queries = (nq.get("retrieval_queries") or [text])[:5]
        rerank_q = nq.get("corrected_query") or text

        # 2) retrieve within THIS subject's collection (never cross-subject)
        hits, tail = self._search(subject, queries, rerank_q, plan, text,
                                  original_text, grade, field)

        # 3) no usable context -> say so in the model's own words, never fabricate
        if not hits:
            return {"text": self._guard_text("insufficient", subject,
                                             question=original_text or text),
                    "grounding_status": "insufficient", "sources": [],
                    "evidence": {"sources": []},
                    "answer_meta": self._answer_meta(plan, "insufficient")}

        # 4) grounded answer (chat model, restricted to the retrieved chunks)
        reply = answer(rerank_q, hits, role=role, subject=subject,
                       history=history, plan=plan, original_query=original_text,
                       notes=notes)
        prefix = nq.get("answer_prefix") or ""
        if prefix:
            reply = f"{prefix}\n\n{reply}"

        sources = self._sources(hits)
        reply = self.ensure_source_references(reply, len(sources))
        meta = {"grounding_status": "grounded", "sources": sources,
                "evidence": {"sources": sources},
                "answer_meta": self._answer_meta(plan, "grounded")}
        # An answer that cites nothing still carries no verified book provenance:
        # keep a non-empty educational reply as `direct` (clearing sources so no
        # unverified citations or figure cards are attached), and only fall back
        # to the fixed «پیدا نشد» text when nothing usable remains.
        if not self.has_source_reference(reply, len(sources)):
            text, meta = self.demote_uncited(reply, subject, meta)
            if tail and meta.get("grounding_status") == "direct":
                text = f"{text}\n\n{tail}"
            return {"text": text, **meta}
        reply = self.attach_figures(reply, sources)
        if tail:
            reply = f"{reply}\n\n{tail}"
        return {"text": reply, **meta}

    def generate_reply_stream(self, subject: str, text: str, role: str = "student",
                              history: Optional[List[Dict]] = None,
                              plan: Optional[Dict] = None,
                              original_text: Optional[str] = None,
                              grade: Optional[str] = None,
                              field: Optional[str] = None,
                              notes: Optional[List[str]] = None):
        """Return (meta, deltas). `meta` is known after normalize+retrieve;
        `deltas` is a generator of answer text chunks. `history` is threaded
        into the streamed answer. Raises RateLimitError / URLError from the
        provider (during retrieval or streaming)."""
        events = self.generate_reply_events(subject, text, role=role, history=history,
                                            plan=plan, original_text=original_text,
                                            grade=grade, field=field, notes=notes)
        while True:
            try:
                next(events)
            except StopIteration as done:
                return done.value

    def generate_reply_events(self, subject: str, text: str, role: str = "student",
                              history: Optional[List[Dict]] = None,
                              plan: Optional[Dict] = None,
                              original_text: Optional[str] = None,
                              grade: Optional[str] = None,
                              field: Optional[str] = None,
                              notes: Optional[List[str]] = None):
        """`generate_reply_stream` as a generator: yields a `searching` status
        event once the question is rewritten and the book search starts, then
        returns (meta, deltas). Drive it with `yield from` to forward the status
        to the learner."""
        nq = normalize_query(text, subject=subject)
        queries = (nq.get("retrieval_queries") or [text])[:5]
        rerank_q = nq.get("corrected_query") or text
        yield {"event": "status", "phase": "searching"}
        hits, tail = self._search(subject, queries, rerank_q, plan, text,
                                  original_text, grade, field)
        if not hits:
            meta = {"grounding_status": "insufficient", "sources": [],
                    "evidence": {"sources": []},
                    "answer_meta": self._answer_meta(plan, "insufficient")}
            return meta, self._guard_stream("insufficient", subject,
                                            question=original_text or text)
        sources = self._sources(hits)
        meta = {"grounding_status": "grounded", "sources": sources,
                "evidence": {"sources": sources},
                "answer_meta": self._answer_meta(plan, "grounded")}
        prefix = nq.get("answer_prefix") or ""

        def _gen():
            if prefix:
                yield prefix + "\n\n"
            yield from answer_stream(rerank_q, hits, role=role, subject=subject,
                                     history=history, plan=plan,
                                     original_query=original_text, notes=notes)
            if tail:
                yield f"\n\n{tail}"

        return meta, _gen()

    # ---- image -> topic -> teaching ------------------------------------------
    IMAGE_TOP_K = 8
    IMAGE_N_DENSE = 25

    def _retrieve_image(self, subject: str, queries: List[str], rerank_q: str,
                        grade: Optional[str], field: Optional[str]) -> List[Dict]:
        """Topic retrieval for a photo: wider budget than a single chat question
        (several topics can be on one sheet), scoped by the chosen grade."""
        store = self._store_for(subject)
        where: Dict[str, Any] = {"subject": subject}
        grade_clause, prefer_grade = grade_scope(subject, grade, field)
        if grade_clause:
            where = {"$and": [where, grade_clause]}
        if grade is not None and prefer_grade is None:
            log.warning("image teaching: unrecognised grade %r, falling back to "
                        "subject-only scope", grade)
        return retrieve_multi(queries, store, rerank_query=rerank_q,
                              n_dense=self.IMAGE_N_DENSE, k=self.IMAGE_TOP_K,
                              where=where,
                              collection=self._collection_for(subject),
                              prefer_grade=prefer_grade)

    def _image_hits(self, subject: str, queries: List[str], rerank_q: str,
                    grade: Optional[str], field: Optional[str]) -> List[Dict]:
        hits = self._retrieve_image(subject, queries, rerank_q, grade, field)
        if not hits and grade is not None:
            # A topic may live in a lower/other grade's book («نسبت و تناسب»
            # in grade 10 for a grade-12 learner). One grade-agnostic retry.
            log.info("image teaching: no hits for grade %r; retrying all grades",
                     grade)
            hits = self._retrieve_image(subject, queries, rerank_q, None, field)
        return hits

    def generate_image_teaching_reply(
            self, subject: str, reading: Dict[str, Any],
            queries: Optional[List[str]] = None,
            rerank_q: Optional[str] = None, *,
            history: Optional[List[Dict]] = None,
            original_text: Optional[str] = None,
            focus_instruction: str = "",
            grade: Optional[str] = None,
            field: Optional[str] = None,
            notes: Optional[List[str]] = None) -> Dict[str, Any]:
        """Teach the photographed question(s) instead of withholding.

        Unlike `generate_reply` (RAG-001/002), an educational reply that cites
        no `[منبع N]` is NOT replaced with «پیدا نشد»: the caller receives it
        as `grounding_status="direct"` with empty evidence. Only a valid
        citation keeps it `grounded` and carries the sources + figure cards.
        """
        reading = reading or {}
        hint = str(reading.get("grade_hint") or "").strip()
        if grade is None and hint in {"10", "11", "12"}:
            grade = hint
        clean_queries = [str(q).strip() for q in (queries or []) if str(q).strip()]
        if not clean_queries:
            # The vision topics are already clean, textbook-shaped queries.
            clean_queries = [str(t).strip() for t in (reading.get("topics") or [])
                             if str(t).strip()][:5]
        if not clean_queries:
            raw = (original_text or reading.get("query")
                   or reading.get("reading") or "")
            if raw.strip():
                nq = normalize_query(raw, subject=subject)
                clean_queries = (nq.get("retrieval_queries") or [raw])[:5]
        if not clean_queries:
            clean_queries = [reading.get("query") or reading.get("reading") or subject]
        clean_queries = clean_queries[:5]
        if not rerank_q:
            rerank_q = (reading.get("query") or clean_queries[0] or subject)

        hits = self._image_hits(subject, clean_queries, rerank_q, grade, field)
        sources = self._sources(hits) if hits else []
        reply = answer_image_teaching(
            reading, hits, subject=subject, history=history,
            original_text=original_text or "",
            focus_instruction=focus_instruction or "", notes=notes)
        reply = self.ensure_source_references(reply or "", len(sources))
        meta = self._answer_meta(None, "direct")
        meta["mode"] = "image_teaching"
        if sources and self.has_source_reference(reply, len(sources)):
            reply = self.attach_figures(reply, sources)
            meta = {**meta, "grounding_status": "grounded"}
            return {"text": reply, "grounding_status": "grounded",
                    "sources": sources, "evidence": {"sources": sources},
                    "answer_meta": meta}
        # Direct replies carry no sources, so any [منبع N] the model emitted is
        # a fabricated attribution: strip it rather than show fake provenance.
        reply = re.sub(r"[ \t]{2,}", " ", _SOURCE_REF_RE.sub("", reply or "")).strip()
        log.info("image teaching reply delivered directly (subject=%s, "
                 "no valid citation)", subject)
        return {"text": reply, "grounding_status": "direct", "sources": [],
                "evidence": {"sources": []}, "answer_meta": meta}

    # ---- direct (non-grounded) reply for follow-ups / chitchat ----------------
    def direct_reply(self, subject: str, text: str,
                     history: Optional[List[Dict]] = None,
                     plan: Optional[Dict] = None,
                     notes: Optional[List[str]] = None) -> Dict[str, Any]:
        """Answer a follow-up / chitchat message directly from history, skipping
        retrieval entirely (no «not found in books» fallback). Same return shape
        as generate_reply so the caller treats both uniformly. Raises
        RateLimitError / URLError on provider failure."""
        reply = answer_direct(text, subject=subject, history=history, plan=plan,
                              notes=notes)
        return {"text": reply, "grounding_status": "direct", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(plan, "direct")}

    def direct_reply_stream(self, subject: str, text: str,
                            history: Optional[List[Dict]] = None,
                            plan: Optional[Dict] = None,
                            notes: Optional[List[str]] = None):
        """Stream a direct (non-grounded) reply. Returns (meta, deltas)."""
        meta = {"grounding_status": "direct", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(plan, "direct")}

        def _gen():
            yield from answer_direct_stream(text, subject=subject, history=history,
                                            plan=plan, notes=notes)

        return meta, _gen()

    # ---- guard replies: the model writes them, fixed strings are the fallback --
    _GUARD_FALLBACK = {
        "insufficient": _insufficient_message,
        "unrelated": _unrelated_message,
    }

    def _guard_text(self, kind: str, subject: str,
                    detected_subject: Optional[str] = None,
                    question: Optional[str] = None) -> str:
        """A short, human «I can't answer this from the books» reply, written by
        the model. Falls back to the fixed Persian string if the provider fails —
        a refusal must never turn into a 500."""
        try:
            text = (answer_guard(kind, subject, detected_subject, question) or "").strip()
            if text:
                return text
        except Exception as e:  # noqa: BLE001 -- a refusal must always be deliverable
            log.warning("answer_guard(%s) failed, using fixed text: %s: %s",
                        kind, type(e).__name__, e)
        return self._guard_fallback_text(kind, subject, detected_subject)

    def _guard_stream(self, kind: str, subject: str,
                      detected_subject: Optional[str] = None,
                      question: Optional[str] = None):
        """Streamed guard reply. Falls back to yielding the fixed string whole if
        the provider fails before the first delta.

        A failure AFTER the first delta is re-raised instead: appending the whole
        fixed text to half a model sentence produces a reply that is neither, and
        the learner has already seen the half."""
        def _gen():
            first = True
            try:
                for delta in answer_guard_stream(kind, subject, detected_subject, question):
                    first = False
                    yield delta
                if not first:
                    return
            except Exception as e:  # noqa: BLE001
                if not first:
                    raise
                log.warning("answer_guard_stream(%s) failed, using fixed text: %s: %s",
                            kind, type(e).__name__, e)
            yield self._guard_fallback_text(kind, subject, detected_subject)
        return _gen()

    @staticmethod
    def _guard_fallback_text(kind: str, subject: str,
                             detected_subject: Optional[str] = None) -> str:
        if kind == "off_subject":
            return _off_subject_message(subject, detected_subject)
        return TutorRagService._GUARD_FALLBACK[kind](subject)

    # ---- topic guard: off-subject / unrelated (pure compute, no LLM) ----------
    def off_subject_reply(self, subject: str,
                          detected_subject: Optional[str] = None) -> Dict[str, Any]:
        """Reply for a question that belongs to another subject. No retrieval,
        no LLM — a fixed, honest redirect. Same shape as generate_reply."""
        return {"text": self._guard_text("off_subject", subject, detected_subject),
                "grounding_status": "off_subject", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "off_subject")}

    def off_subject_reply_stream(self, subject: str,
                                 detected_subject: Optional[str] = None):
        """Stream variant of off_subject_reply. Returns (meta, deltas)."""
        meta = {"grounding_status": "off_subject", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "off_subject")}
        return meta, self._guard_stream("off_subject", subject, detected_subject)

    def unrelated_reply(self, subject: str,
                        question: Optional[str] = None) -> Dict[str, Any]:
        """Reply for a message that isn't a textbook question at all."""
        return {"text": self._guard_text("unrelated", subject, question=question),
                "grounding_status": "unrelated", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "unrelated")}

    def unrelated_reply_stream(self, subject: str,
                               question: Optional[str] = None):
        """Stream variant of unrelated_reply. Returns (meta, deltas)."""
        meta = {"grounding_status": "unrelated", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "unrelated")}
        return meta, self._guard_stream("unrelated", subject, question=question)

    # ---- quick_check: ask the student a question ------------------------------
    def quiz_reply(self, subject: str, sources: List[Dict],
                   difficulty: str = "medium", topic: str = "", *,
                   grade: Optional[str] = None,
                   field: Optional[str] = None) -> Dict[str, Any]:
        """Build ONE multiple-choice question from book sources about `topic`.

        Preferred sources are the previous grounded answer's evidence (the
        service passes them only when the newest AI turn IS that grounded
        answer). When there are none — a direct/ungrounded math answer or no
        previous book turn — it retrieves fresh chunks from THIS subject's
        book for `topic`, instead of refusing or reusing stale evidence from
        older turns.

        `topic` also scopes WHICH part of the chunks the question comes from: a
        chunk is a whole textbook page and can bundle unrelated exercises.

        Returns the standard reply dict plus a `quiz` payload. Raises nothing —
        an unusable generation degrades to a plain message, because a broken quiz
        must not break the chat.
        """
        topic = (topic or "").strip()
        sources = list(sources or [])
        chunks = _quiz_chunks(sources)
        if not chunks and topic:
            try:
                nq = normalize_query(topic, subject=subject)
                queries = (nq.get("retrieval_queries") or [topic])[:5]
                rerank_q = nq.get("corrected_query") or topic
                hits, _tail = self._search(subject, queries, rerank_q, None,
                                           topic, topic, grade, field)
                sources = self._sources(hits) if hits else []
                chunks = _quiz_chunks(sources)
            except Exception as e:  # noqa: BLE001 -- quiz must not break the chat
                log.warning("quiz fresh retrieval failed: %s: %s",
                            type(e).__name__, e)
                sources, chunks = [], []
        if not chunks:
            text = (_quiz_no_source_message(topic) if topic
                    else _quiz_need_topic_message(subject))
            return {"text": text,
                    "grounding_status": "quiz_unavailable", "sources": [],
                    "evidence": {"sources": []}, "quiz": None,
                    "answer_meta": self._answer_meta(
                        {"question_type": "quick_check", "answer_depth": "brief"},
                        "quiz_unavailable")}
        hint = _QUIZ_REQUEST_HINT.get(difficulty, _QUIZ_REQUEST_HINT["medium"])
        request = (
            f'موضوعِ دقیقی که باید دربارهٔ آن سؤال بسازی: «{topic}». '
            f'{hint} اگر chunkها شاملِ بخش‌های دیگری هم بودند که به این موضوعِ '
            'مشخص مربوط نیستند (مثلاً تمرینِ دیگری از همان صفحهٔ کتاب)، '
            'از آن‌ها سؤال نساز.'
        ) if topic else hint
        try:
            quiz = generate_quiz({
                "num_questions": 1,
                "role": "student",
                "user_request": request,
                "roadmap_item": {"title": topic or subject, "difficulty": difficulty},
                "rag_context": {"chunks": chunks},
            })
            question = self._first_valid_question(quiz, chunks, difficulty)
        except Exception as e:  # noqa: BLE001 -- a failed quiz is not a failed chat
            log.warning("quiz generation failed: %s: %s", type(e).__name__, e)
            question = None
        if question is None:
            return {"text": _quiz_generation_failed_message(),
                    "grounding_status": "quiz_unavailable", "sources": sources,
                    "evidence": {"sources": sources}, "quiz": None,
                    "answer_meta": self._answer_meta(
                        {"question_type": "quick_check", "answer_depth": "brief"},
                        "quiz_unavailable")}
        return {"text": question["question"], "grounding_status": "quiz",
                "sources": sources, "evidence": {"sources": sources},
                "quiz": question,
                "answer_meta": self._answer_meta(
                    {"question_type": "quick_check", "answer_depth": "brief"},
                    "quiz")}

    @staticmethod
    def _first_valid_question(quiz: Dict, chunks: List[Dict],
                              difficulty: str) -> Optional[Dict]:
        """The first question that is actually answerable, or None.

        A malformed generation (three options, an out-of-range answer index) would
        render an unanswerable question, so it is rejected here rather than shown.
        A structurally valid but ungrounded generation (the model answered from
        its own knowledge instead of the given chunks — see _quiz_tokens above)
        is rejected the same way, so it degrades to `quiz_unavailable` instead of
        reaching the student as if the book had said it.
        """
        chunk_vocab: set[str] = set()
        for c in chunks:
            chunk_vocab |= _quiz_tokens(c.get("text") or "")
        for raw in (quiz or {}).get("questions") or []:
            options = [str(o).strip() for o in (raw.get("options") or []) if str(o).strip()]
            try:
                correct = int(raw.get("correct_index"))
            except (TypeError, ValueError):
                continue
            text = str(raw.get("question") or "").strip()
            if not text or len(options) != 4 or not 0 <= correct < len(options):
                continue
            if chunk_vocab and not (_quiz_tokens(options[correct]) & chunk_vocab):
                log.warning("quiz question rejected: correct option not grounded "
                            "in given chunks: %r", options[correct][:80])
                continue
            valid_ids = {c["chunk_id"] for c in chunks}
            return {
                "question": text, "options": options, "correct_index": correct,
                "explanation": str(raw.get("explanation") or "").strip(),
                "difficulty": str(raw.get("difficulty") or difficulty),
                # keep only ids the generator was actually given, mirroring the
                # grounding guard the roadmap quiz path already applies
                "source_chunk_ids": [i for i in (raw.get("source_chunk_ids") or [])
                                     if i in valid_ids],
                "status": "asked", "selected_index": None,
            }
        return None

    @staticmethod
    def grade_quiz(quiz: Dict, selected_index: int) -> str:
        """The reply shown once the student answers. Pure compute — no LLM.

        This is the reason the question is multiple-choice: grading is an integer
        comparison, so the student's answer can never be mistaken for a new
        textbook question and routed back into retrieval.
        """
        options = quiz.get("options") or []
        correct = int(quiz.get("correct_index", 0))
        explanation = (quiz.get("explanation") or "").strip()
        right = selected_index == correct
        head = "درست است 🌿" if right else "درست نبود."
        if not right and 0 <= correct < len(options):
            head += f" پاسخ درست: «{options[correct]}»"
        return f"{head}\n\n{explanation}" if explanation else head

    # ---- roadmap request: acknowledge, the build runs in the background -------
    def roadmap_reply(self, subject: str, topic: str) -> Dict[str, Any]:
        """Acknowledge an explicit roadmap request. Returns the standard reply
        dict shape with ``grounding_status="roadmap"`` and
        ``roadmap_worthy=True, roadmap_title=topic`` so the service layer builds
        a ``pending`` suggestion the learner confirms (and pays for) through the
        accept route. Pure compute (no LLM, no retrieval)."""
        return {"text": _roadmap_ack_message(topic),
                "grounding_status": "roadmap", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(
                    {"question_type": "broad_learning", "answer_depth": "deep"},
                    "roadmap")}

    def roadmap_reply_stream(self, subject: str, topic: str):
        """Stream the roadmap acknowledgement. Returns (meta, deltas). Nothing is
        built until the learner accepts the suggestion's price."""
        meta = {"grounding_status": "roadmap", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(
                    {"question_type": "broad_learning", "answer_depth": "deep"},
                    "roadmap")}
        text = _roadmap_ack_message(topic)

        def _gen():
            yield text

        return meta, _gen()

    @staticmethod
    def _sources(hits: List[dict]) -> List[dict]:
        out = []
        for h in hits:
            p = h.get("payload", {})
            chunk_id = p.get("id")
            out.append({
                "chunk_id": chunk_id,
                "subject": p.get("subject"),
                "book": p.get("book"),
                # Lets the UI label a گاج/فرمول بیست page as کمک‌درسی (PRD §5.2:
                # supplementary content must say what it is).
                "source_kind": p.get("source_kind"),
                "grade": p.get("grade"),
                "chapter": p.get("chapter"),
                "section_title": p.get("section_title"),
                "page_start": p.get("page_start"),
                "page_end": p.get("page_end"),
                "content": p.get("normalized_text") or "",
                # None (not a number) when the reranker is off: the passthrough
                # emits synthetic 1.0/0.999999 scores that mean nothing, and the
                # frontend must not present those as a relevance measure.
                "relevance_score": (h.get("rerank_score")
                                    if not RERANK_DISABLED else None),
            })
        return out

    @staticmethod
    def demote_uncited(text: str, subject: str,
                       meta: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """Degrade an uncited answer to `direct` instead of wiping it.

        When retrieval returned textbook chunks and the model produced a real
        answer (for example, a Persian grammar breakdown or an exercise hint)
        without emitting `[منبع N]`, replacing the already-streamed reply with
        «در کتاب پیدا نکردم» breaks trust. Instead we keep the text, mark the
        turn `direct`, and clear `sources`/`evidence` so no unverified textbook
        attribution or figure cards are shown — mirroring
        `generate_image_teaching_reply`.

        If nothing usable remains after stripping invalid citations (empty text),
        delegate to `withhold_uncited` so the learner never receives a blank
        bubble and gets the standard `insufficient` fallback (and refund).

        Shared by the plain and streaming paths so the two cannot drift.
        """
        cleaned = re.sub(r"[ \t]{2,}", " ", (text or "")).strip()
        if not cleaned:
            return TutorRagService.withhold_uncited(subject, meta)
        meta = dict(meta)
        meta["grounding_status"] = "direct"
        meta["sources"] = []
        meta["evidence"] = {"sources": []}
        answer_meta = dict(meta.get("answer_meta") or {})
        answer_meta["grounding_status"] = "direct"
        meta["answer_meta"] = answer_meta
        log.info("tutor answer delivered directly: no valid citation (subject=%s)", subject)
        return cleaned, meta

    @staticmethod
    def withhold_uncited(subject: str, meta: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """Replace an empty/unusable uncited answer with the fixed «پیدا نشد» text.

        Sets status `insufficient` and clears `sources`/`evidence` so every
        consumer (UI warning, next-action chips, billing refund, quiz-from-evidence)
        treats it as a no-answer turn. `answer_meta["withheld"]` keeps it
        countable apart from zero-hit retrieval.
        """
        meta = dict(meta)
        meta["grounding_status"] = "insufficient"
        meta["sources"] = []
        meta["evidence"] = {"sources": []}
        answer_meta = dict(meta.get("answer_meta") or {})
        answer_meta["grounding_status"] = "insufficient"
        answer_meta["withheld"] = "no_citation"
        meta["answer_meta"] = answer_meta
        log.warning("tutor answer withheld: no citation (subject=%s)", subject)
        return _insufficient_message(subject), meta

    @staticmethod
    def ensure_source_references(text: str, source_count: int) -> str:
        """Drop reference ids the API never returned. Normalizes valid ones.

        The answer prompt normally emits inline citations. This deterministic
        guard prevents a malformed model response from pointing at a source the
        API did not return, and normalizes accepted Persian variants (such as
        «(منبع ۱)» or «[منابع ۱ و ۲]») into canonical «[منبع 1، 2]» form. In
        streaming, TutorService applies it once more to the accumulated final
        text before persistence/the `done` event.

        It deliberately does NOT add a citation when the model emitted none:
        stapling «این پاسخ بر اساس [منبع ۱]…» underneath an uncited answer
        asserts provenance that does not exist. `has_source_reference` reports
        that case instead, so the caller can demote it (`demote_uncited`).
        """
        if not text or source_count < 1:
            return text

        def replace(match):
            kept = []
            for index in _ref_indices(match):
                if 1 <= index <= source_count and index not in kept:
                    kept.append(index)
            if not kept:
                return ""
            return f"[منبع {'، '.join(str(i) for i in kept)}]"

        return _SOURCE_REF_RE.sub(replace, text)

    @staticmethod
    def has_source_reference(text: str, source_count: int) -> bool:
        """Whether `text` cites at least one source the API actually returned."""
        if not text or source_count < 1:
            return False
        for match in _SOURCE_REF_RE.finditer(text):
            for index in _ref_indices(match):
                if 1 <= index <= source_count:
                    return True
        return False

    def attach_figures(self, text: str, sources: List[dict]) -> str:
        """Place each cited source's figure card after the paragraph citing it.

        Called on the final answer text only (non-stream, and the post-stream
        `full` before persistence), because placement depends on the finished
        paragraphs and on citation ids being normalised.
        """
        return _insert_figures(text, _figure_entries(sources))

    @staticmethod
    def _answer_meta(plan: Optional[Dict], grounding_status: str) -> Dict[str, Any]:
        plan = plan or {}
        return {
            "question_type": plan.get("question_type") or "conceptual",
            "depth": plan.get("answer_depth") or "standard",
            "grounding_status": grounding_status,
        }


tutor_rag_service = TutorRagService()
