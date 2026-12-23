#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""U1 backend contract: valid [منبع N] references stay, invalid ones never become links."""
from backend.app.services.tutor_rag_service import TutorRagService


def test_valid_source_references_are_preserved_in_order():
    text = ("نزدیکن [منبع 4]. مثلاً ارتباط دارد [منبع 4] — یعنی... "
            "حدیث [منبع 3]. حالا بگو؟ [منبع 4]")
    out = TutorRagService.ensure_source_references(text, 4)
    assert out.count("[منبع 4]") == 3
    assert out.count("[منبع 3]") == 1
    assert "[منبع 5]" not in out
    assert TutorRagService.has_source_reference(out, 4) is True


def test_invalid_source_number_is_removed_not_turned_into_a_link():
    text = "جمله [منبع 9] و جملهٔ درست [منبع 2]."
    out = TutorRagService.ensure_source_references(text, 4)
    assert "[منبع 9]" not in out
    assert "[منبع 2]" in out
    assert TutorRagService.has_source_reference("[منبع 9]", 4) is False


def test_multiple_sources_are_normalized_to_canonical_form():
    out = TutorRagService.ensure_source_references("متن [منابع ۳ و ۴].", 4)
    assert "[منبع 3، 4]" in out
    out2 = TutorRagService.ensure_source_references("متن (منبع ۲).", 4)
    assert "[منبع 2]" in out2
