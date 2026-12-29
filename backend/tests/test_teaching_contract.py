#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 07: TeachingV1 contract, safe decoding, fallback text, and real-answer parity."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.analytics.activation_report import _is_real_ai_answer
from backend.app.services.analytics.events import is_real_answer


@pytest.fixture
def contract_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)
    with Session() as db:
        db.add(User(id="u-tc", phone="+989120000701", display_name="نیما", grade="دهم", field="ریاضی و فیزیک"))
        db.add(TutorSession(id="s-tc", user_id="u-tc", subject="ریاضی", subject_en="math"))
        db.commit()
    yield Session
    engine.dispose()


def test_teaching_round_trip_and_old_pending(contract_db):
    from backend.app.schemas.teaching import TeachingCard, TeachingStep, TeachingV1
    from backend.app.services.teaching import (
        decode_teaching,
        encode_teaching,
        fallback_text,
        is_partial_teaching,
    )

    Session = contract_db
    teaching_ok = TeachingV1(
        version=1,
        reading="معادلهٔ ۲x + 4 = 10",
        cards=[
            TeachingCard(
                id="q-1",
                number="۱",
                title="حل معادله خطی",
                status="solved",
                steps=[
                    TeachingStep(id="st-1", body="۴ را از دو طرف کم می‌کنیم: 2x = 6 [منبع 1]", source_indices=[1]),
                    TeachingStep(id="st-2", body="دو طرف را بر ۲ تقسیم می‌کنیم: x = 3", source_indices=[1]),
                ],
                final="x = 3",
                suggestions=[
                    {"type": "similar_exercise", "label": "یک تمرین مشابه", "prompt": "یک معادله مشابه بده"},
                ],
            )
        ],
    )
    teaching_blocked = TeachingV1(
        version=1,
        reading="سؤال مبهم",
        cards=[
            TeachingCard(
                id="q-2",
                number="۲",
                title="خارج از کتاب",
                status="insufficient",
                steps=[],
                final=None,
                guidance="این سؤال در کتاب پایه تو پیدا نشد.",
                suggestions=[],
            )
        ],
    )
    teaching_partial = TeachingV1(
        version=1,
        cards=[teaching_ok.cards[0], teaching_blocked.cards[0]],
    )
    assert is_partial_teaching(teaching_partial) is True
    assert is_partial_teaching(teaching_ok) is False

    with Session() as db:
        repo = TutorRepository(db)
        real_row = repo.add_message(
            session_id="s-tc",
            author="ai",
            text=fallback_text(teaching_ok),
            grounding_status="grounded",
            evidence={"sources": [{"book": "ریاضی ۱", "page_start": 12, "content": "حل معادله"}]},
            teaching=encode_teaching(teaching_ok),
        )
        blocked_row = repo.add_message(
            session_id="s-tc",
            author="ai",
            text=fallback_text(teaching_blocked),
            grounding_status="insufficient",
            teaching=encode_teaching(teaching_blocked),
        )
        pending_row = repo.add_message(
            session_id="s-tc",
            author="ai",
            text="از روی عکس این را خواندم",
            image_reading={"kind": "problem", "reading": "x=2", "subject": "ریاضی"},
            image_reading_status="pending",
        )
        legacy_row = repo.add_message(
            session_id="s-tc",
            author="ai",
            text="پاسخ قدیمی بدون کارت",
            grounding_status="grounded",
        )
        future_row = repo.add_message(
            session_id="s-tc",
            author="ai",
            text="نسخه آینده",
            grounding_status="grounded",
            teaching={"version": 99, "cards": []},
        )
        partial_row = repo.add_message(
            session_id="s-tc",
            author="ai",
            text=fallback_text(teaching_partial),
            grounding_status="grounded",
            teaching=encode_teaching(teaching_partial),
        )

        delivered = repo.to_chat_message(real_row)
        reloaded = repo.to_chat_messages([real_row])[0]
        legacy = repo.to_chat_message(legacy_row)
        pending = repo.to_chat_message(pending_row)
        real_photo = repo.to_chat_message(real_row)
        all_blocked = repo.to_chat_message(blocked_row)
        future = repo.to_chat_message(future_row)

        assert future.teaching is None
        assert decode_teaching({"version": 2, "bad": True}) is None
        assert "x = 3" in reloaded.text
        assert "۲x + 4 = 10" in reloaded.text

        # Parity between online is_real_answer and historical _is_real_ai_answer.
        assert _is_real_ai_answer(real_row) is True
        assert _is_real_ai_answer(partial_row) is True
        assert is_real_answer(partial_row) is True
        assert _is_real_ai_answer(blocked_row) is False
        assert _is_real_ai_answer(pending_row) is False
        assert _is_real_ai_answer(
            TutorMessage(
                id="clarify-m",
                session_id="s-tc",
                author="ai",
                text="بگو کدام درس؟",
                grounding_status="clarify",
                created_at=datetime.now(timezone.utc),
            )
        ) is False

    assert reloaded.teaching == delivered.teaching and reloaded.text.strip()
    assert legacy.teaching is None and not is_real_answer(pending)
    assert is_real_answer(real_photo) and not is_real_answer(all_blocked)
