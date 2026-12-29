#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Strictly textbook-grounded TeachingV1 step-by-step generator (V1 and Primary V2)."""
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from backend.app.models.auth import User
from backend.app.models.tutor import TutorSession
from backend.app.schemas.teaching import (
    NextAction,
    StepRef,
    TeachingCard,
    TeachingStep,
    TeachingV1,
)
from backend.app.services.photo_questions import PhotoQuestion
from backend.app.services.teaching import has_solved_teaching_card

log = logging.getLogger("tutor.teaching_generator")

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
_DEFAULT_INSUFFICIENT_GUIDANCE = (
    "برای این سؤال در کتاب‌های درسی مجاز پایه و درس تو منبع کافی پیدا نکردم. "
    "لطفاً نام درس، بخش یا شمارهٔ صفحه را دقیق‌تر بنویس یا عکس واضح‌تری بفرست."
)
_DEFAULT_UNCLEAR_GUIDANCE = (
    "این سؤال در تصویر واضح نبود؛ لطفاً متن سؤال را بنویس یا از نزدیک‌تر و با نور بهتر عکس بفرست."
)
_DEFAULT_SUGGESTIONS: List[NextAction] = [
    NextAction(
        type="simplify",
        label="ساده‌تر توضیح بده",
        prompt="همین راه‌حل را ساده‌تر و کوتاه‌تر توضیح بده",
    ),
    NextAction(
        type="similar_exercise",
        label="یک تمرین مشابه",
        prompt="یک تمرین مشابه از همین بخش کتاب بده",
    ),
]


@dataclass
class GeneratedTeaching:
    teaching: TeachingV1
    evidence: Dict = field(default_factory=lambda: {"sources": []})
    grounding_status: str = "insufficient"
    answer_meta: Dict = field(default_factory=dict)
    next_actions: List[Dict] = field(default_factory=list)


def question_from_text(text: str, subject: str, *, qid: str = "q-1") -> PhotoQuestion:
    return PhotoQuestion(
        id=qid,
        number="۱",
        text=(text or "").strip(),
        subject=(subject or "").strip(),
        unclear=False,
    )


def _short_first_name(user: Optional[User]) -> str:
    raw = str(getattr(user, "display_name", "") or "").strip()
    if not raw:
        return ""
    return raw.split()[0][:24]


def grade_tone_guidance(grade: Optional[str]) -> str:
    raw = str(grade or "").strip()
    if any(tok in raw for tok in ("سوم", "چهارم", "3", "4", "۳", "۴")):
        return "لحن بسیار گرم، ساده و کوتاه برای دبستان (پایه سوم و چهارم) با مثال روزمره."
    if any(tok in raw for tok in ("پنجم", "ششم", "5", "6", "۵", "۶")):
        return "لحن مهربان و روشن برای دبستان (پایه پنجم و ششم) با گام‌های کوتاه و دلیل ساده."
    if any(tok in raw for tok in ("هفتم", "هشتم", "نهم", "7", "8", "9", "۷", "۸", "۹")):
        return "لحن دوستانه و منظم برای متوسطهٔ اول با توضیح روشن هر گام."
    return "لحن صمیمی، دقیق و منظم برای دبیرستان؛ استدلال و فرمول را مرحله‌به‌مرحله بنویس."


def _parse_json_object(raw) -> Optional[dict]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    body = _FENCE_RE.sub("", raw.strip())
    if not body:
        return None
    try:
        obj = json.loads(body)
        return obj if isinstance(obj, dict) else None
    except (ValueError, TypeError):
        match = re.search(r"\{.*\}", body, re.S)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
            return obj if isinstance(obj, dict) else None
        except (ValueError, TypeError):
            return None


def _source_key(src: dict) -> str:
    cid = str(src.get("chunk_id") or "").strip()
    if cid:
        return cid
    return f"{src.get('book_id') or src.get('book')}:{src.get('page_start')}:{(src.get('content') or '')[:64]}"


def _merge_sources(all_sources: List[dict], key_to_idx: Dict[str, int], item_sources: List[dict]) -> Dict[int, int]:
    """Merge per-question sources into the deduped response evidence list.

    Returns ``{local_1based_idx: global_1based_idx}``.
    """
    mapping: Dict[int, int] = {}
    for local_idx, src in enumerate(item_sources, start=1):
        public = {k: v for k, v in src.items() if not str(k).startswith("_")}
        key = _source_key(public)
        if key not in key_to_idx:
            all_sources.append(public)
            key_to_idx[key] = len(all_sources)
        mapping[local_idx] = key_to_idx[key]
    return mapping


def _sanitize_suggestions(raw_suggestions) -> List[NextAction]:
    out: List[NextAction] = []
    if not isinstance(raw_suggestions, list):
        return out
    seen_prompts = set()
    for item in raw_suggestions:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()[:60]
        prompt = str(item.get("prompt") or label).strip()[:200]
        atype = str(item.get("type") or "followup").strip()[:40]
        if not label or not prompt or prompt in seen_prompts:
            continue
        seen_prompts.add(prompt)
        out.append(NextAction(type=atype, label=label, prompt=prompt))
        if len(out) == 3:
            break
    return out


def _focus_text_for(focus: Optional[StepRef], question_id: str) -> str:
    if focus is None:
        return ""
    if focus.question_id and focus.question_id != question_id:
        return ""
    parts = [f"message_id={focus.message_id}", f"question_id={focus.question_id}"]
    if focus.step_id:
        parts.append(f"step_id={focus.step_id}")
    return "تمرکز دانش‌آموز روی این بخش است: " + "، ".join(parts)


def _insufficient_card(q: PhotoQuestion, *, guidance: Optional[str] = None) -> TeachingCard:
    title = (q.text or f"سؤال {q.number}").strip()[:60]
    return TeachingCard(
        id=q.id,
        number=q.number,
        title=title,
        status="insufficient",
        steps=[],
        final=None,
        guidance=guidance or _DEFAULT_INSUFFICIENT_GUIDANCE,
        suggestions=[],
    )


def _unclear_card(q: PhotoQuestion) -> TeachingCard:
    title = (q.text or f"سؤال {q.number}").strip()[:60]
    return TeachingCard(
        id=q.id,
        number=q.number,
        title=title,
        status="unclear",
        steps=[],
        final=None,
        guidance=_DEFAULT_UNCLEAR_GUIDANCE,
        suggestions=[],
    )


def _retrieve_v1(rag, user: User, session: TutorSession, q: PhotoQuestion) -> List[dict]:
    grade = getattr(user, "grade", None)
    field_name = getattr(user, "field", None)
    hits, _tail = rag._search(
        session.subject,
        [q.text],
        q.text,
        None,
        q.text,
        q.text,
        grade,
        field_name,
    )
    if not hits:
        return []
    if hasattr(rag, "_sources"):
        return rag._sources(hits)
    sources = []
    for h in hits:
        p = h.get("payload") or {}
        sources.append({
            "chunk_id": p.get("id"),
            "subject": p.get("subject"),
            "book": p.get("book"),
            "source_kind": p.get("source_kind"),
            "grade": p.get("grade"),
            "chapter": p.get("chapter"),
            "section_title": p.get("section_title"),
            "page_start": p.get("page_start"),
            "page_end": p.get("page_end"),
            "content": p.get("normalized_text") or "",
        })
    return sources


def generate_teaching_bundle(
    *,
    user: User,
    session: TutorSession,
    questions: List[PhotoQuestion],
    focus: Optional[StepRef] = None,
    reading_text: Optional[str] = None,
    history: Optional[List[Dict]] = None,
    notes: Optional[List[str]] = None,
    rag=None,
    primary_tutor=None,
    llm_fn: Optional[Callable] = None,
    mode: str = "teaching_v1",
) -> GeneratedTeaching:
    """Generate validated, strictly textbook-grounded ``TeachingV1`` cards.

    - Unclear questions become ``status="unclear"`` with 0 LLM calls.
    - Questions with 0 scoped book sources become ``status="insufficient"`` with
      0 LLM calls (no general-knowledge fallback).
    - Every step's ``source_indices`` are verified against the retrieved sources
      for THAT question and remapped to the merged response ``evidence.sources``.
    - Cards with zero cited steps or no final answer are demoted to
      ``insufficient`` with ``steps=[]`` and ``final=None``, without affecting
      valid sibling cards.
    """
    primary_scope_dict = getattr(session, "primary_scope", None)
    is_primary = bool(primary_scope_dict)
    primary_scope_obj = None
    if is_primary:
        from ai.primary.scope import Scope
        primary_scope_obj = Scope(**{
            k: primary_scope_dict[k]
            for k in ("grade", "book_id", "subject_id", "release_id")
        })
        if primary_tutor is None:
            from backend.app.services.primary.access import load_primary_release
            from backend.app.services.primary.tutor import PrimaryTutor
            primary_tutor = PrimaryTutor(load_primary_release())
    elif rag is None:
        from backend.app.services.tutor_rag_service import TutorRagService
        rag = TutorRagService()

    tone = grade_tone_guidance(getattr(user, "grade", None))
    first_name = _short_first_name(user)
    all_sources: List[dict] = []
    key_to_idx: Dict[str, int] = {}
    cards: List[TeachingCard] = []

    for q in questions or []:
        if q.unclear or not str(q.text or "").strip():
            cards.append(_unclear_card(q))
            continue

        if is_primary:
            item_sources = primary_tutor.retrieve_for_teaching(primary_scope_obj, q.text)
        else:
            item_sources = _retrieve_v1(rag, user, session, q)

        if not item_sources:
            cards.append(_insufficient_card(q))
            continue

        focus_text = _focus_text_for(focus, q.id)
        try:
            if llm_fn is not None:
                raw_reply = llm_fn(
                    user=user,
                    session=session,
                    question=q,
                    sources=item_sources,
                    tone_guidance=tone,
                    first_name=first_name,
                    focus_text=focus_text,
                    history=history,
                    notes=notes,
                )
            elif is_primary:
                raw_reply = primary_tutor.generate_teaching_card_json(
                    primary_scope_obj,
                    question_text=q.text,
                    sources=item_sources,
                    tone_guidance=tone,
                    first_name=first_name,
                    focus_text=focus_text,
                    history=history,
                    notes=notes,
                )
            else:
                from ai.rag.retrieve import answer_teaching_steps
                raw_reply = answer_teaching_steps(
                    q.text,
                    item_sources,
                    subject=session.subject,
                    tone_guidance=tone,
                    first_name=first_name,
                    focus_text=focus_text,
                    history=history,
                    notes=notes,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("teaching_generator: card %s generation failed: %s", q.id, exc)
            cards.append(_insufficient_card(q))
            continue

        parsed = _parse_json_object(raw_reply)
        if not parsed:
            cards.append(_insufficient_card(q))
            continue

        local_to_global = _merge_sources(all_sources, key_to_idx, item_sources)
        raw_steps = parsed.get("steps") or []
        valid_steps: List[TeachingStep] = []
        max_local = len(item_sources)
        for s_idx, step_item in enumerate(raw_steps, start=1):
            if not isinstance(step_item, dict):
                continue
            body = str(step_item.get("body") or "").strip()
            raw_indices = step_item.get("source_indices") or []
            if not isinstance(raw_indices, list):
                raw_indices = []
            mapped_indices: List[int] = []
            for num in raw_indices:
                if isinstance(num, int) and not isinstance(num, bool) and 1 <= num <= max_local:
                    g_idx = local_to_global[num]
                    if g_idx not in mapped_indices:
                        mapped_indices.append(g_idx)
            if not body or not mapped_indices:
                continue
            if not is_primary and rag is not None and hasattr(rag, "attach_figures"):
                body = rag.attach_figures(body, all_sources)
            step_id = str(step_item.get("id") or f"{q.id}-s{s_idx}").strip() or f"{q.id}-s{s_idx}"
            valid_steps.append(
                TeachingStep(id=step_id, body=body, source_indices=mapped_indices)
            )

        final_text = str(parsed.get("final") or "").strip() or None
        if not valid_steps or not final_text:
            guidance = str(parsed.get("guidance") or "").strip() or _DEFAULT_INSUFFICIENT_GUIDANCE
            cards.append(_insufficient_card(q, guidance=guidance))
            continue

        suggestions = _sanitize_suggestions(parsed.get("suggestions"))
        if not suggestions:
            suggestions = list(_DEFAULT_SUGGESTIONS[:2])
        title = str(parsed.get("title") or q.text or f"سؤال {q.number}").strip()[:80]
        cards.append(
            TeachingCard(
                id=q.id,
                number=q.number,
                title=title,
                status="solved",
                steps=valid_steps,
                final=final_text,
                suggestions=suggestions[:3],
            )
        )

    teaching = TeachingV1(
        version=1,
        reading=(reading_text.strip() if isinstance(reading_text, str) and reading_text.strip() else None),
        cards=cards,
    )
    solved_any = has_solved_teaching_card(teaching)
    grounding_status = "grounded" if solved_any else "insufficient"
    next_actions = []
    if solved_any:
        for card in cards:
            if card.status == "solved" and card.suggestions:
                next_actions = [s.model_dump() for s in card.suggestions[:3]]
                break
    return GeneratedTeaching(
        teaching=teaching,
        evidence={"sources": all_sources},
        grounding_status=grounding_status,
        answer_meta={
            "question_type": "step_by_step",
            "depth": "standard",
            "grounding_status": grounding_status,
            "mode": mode,
        },
        next_actions=next_actions,
    )


def generate_teaching(
    *,
    user: User,
    session: TutorSession,
    questions: List[PhotoQuestion],
    focus: Optional[StepRef] = None,
    **kwargs,
) -> TeachingV1:
    """Convenience entry point returning the validated ``TeachingV1`` directly."""
    return generate_teaching_bundle(
        user=user,
        session=session,
        questions=questions,
        focus=focus,
        **kwargs,
    ).teaching
