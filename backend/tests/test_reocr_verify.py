"""Only mechanically provable OCR fixes pass unattended; any word swap waits for a person."""
from ai.cli.reocr_final_exam_questions import unverified_changes


def test_stretched_letters_removed_is_provable():
    assert unverified_changes("حننداقل انننرژی بننرای", "حداقل انرژی برای") == []
    assert unverified_changes("خاانواده باشررند", "خانواده باشند") == []
    assert unverified_changes("شخخص", "شخص") == []


def test_reversed_lam_alef_is_provable():
    assert unverified_changes("شعر باال و سواالت", "شعر بالا و سؤالات") == []
    assert unverified_changes("األفعال", "الأفعال") == []
    assert unverified_changes("سیتوپالسم", "سیتوپلاسم") == []


def test_spacing_zwnj_letter_forms_and_digits_are_provable():
    assert unverified_changes("رابطهاش كمتر ميشود", "رابطه‌اش کمتر می‌شود") == []
    assert unverified_changes("شدهاست ذرة", "شده است ذره") == []
    assert unverified_changes("۱۵/۰ m/s", "15.0 m/s") == []
    assert unverified_changes("قَرَّرَ", "قرر") == []


def test_a_different_letter_is_not_provable():
    assert unverified_changes("رر باار", "هر عبارت") != []
    assert unverified_changes("رردم بی رل", "مردم بی پل") != []


def test_correcting_a_deliberate_misspelling_is_not_provable():
    assert unverified_changes("احتزاز", "اهتزاز") != []


def test_dropping_a_single_real_letter_is_not_provable():
    assert unverified_changes("مشخک", "مشکل") != []
    assert unverified_changes("شخص", "شص") != []
